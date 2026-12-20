#!/usr/bin/env python3
"""個人用 DNS フィルタ（iOS 版 AdGuard Pro 向け）を生成する。

入力:
  config.json         出力先とベースフィルタの定義
  src/allowlist.txt   許可するドメイン（1 行に 1 つ）
  src/blocklist.txt   追加でブロックするドメイン（1 行に 1 つ）

出力:
  dist/personal-dns.txt
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent

MAX_BASE_BYTES = 5 * 1024 * 1024
MIN_BASE_RULES = 1000
FETCH_ATTEMPTS = 3
FETCH_TIMEOUT_SECONDS = 30

_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_BASE_RULE_RE = re.compile(r"\|\|([^\s$^/]+)\^")


class BuildError(Exception):
    """設定や入力リストの不整合を表す。"""


def normalize_domain(raw: str, *, source: str, lineno: int) -> str | None:
    """ドメイン 1 行を正規化する。空行とコメントは None を返す。"""
    text = raw.strip()
    if not text or text.startswith(("#", "!")):
        return None

    if any(ch.isspace() for ch in text):
        raise BuildError(f"{source}:{lineno}: 空白や行末コメントは書けません: {raw!r}")
    if any(token in text for token in ("://", "/", ":", "*")):
        raise BuildError(
            f"{source}:{lineno}: ドメイン名だけを書いてください"
            f"（スキーム・パス・ワイルドカード不可）: {raw!r}"
        )

    domain = text.rstrip(".").lower()
    try:
        domain = domain.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise BuildError(f"{source}:{lineno}: ドメイン名として解釈できません: {raw!r}") from exc

    if len(domain) > 253 or "." not in domain:
        raise BuildError(f"{source}:{lineno}: ドメイン名の形式が不正です: {raw!r}")
    for label in domain.split("."):
        if not _LABEL_RE.fullmatch(label):
            raise BuildError(f"{source}:{lineno}: ドメイン名の形式が不正です: {raw!r}")

    return domain


def load_domains(path: Path) -> list[str]:
    """ドメイン一覧ファイルを読み込む。重複は警告して無視する。"""
    if not path.exists():
        raise BuildError(f"入力ファイルが見つかりません: {path}")

    domains: list[str] = []
    seen: dict[str, int] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        domain = normalize_domain(raw, source=str(path), lineno=lineno)
        if domain is None:
            continue
        if domain in seen:
            print(
                f"警告: {path}:{lineno}: 重複したドメインを無視します: {domain} "
                f"(初出: {seen[domain]} 行目)",
                file=sys.stderr,
            )
            continue
        seen[domain] = lineno
        domains.append(domain)
    return domains


def is_under(domain: str, parent: str) -> bool:
    """domain が parent 自身またはそのサブドメインなら True。"""
    return domain == parent or domain.endswith("." + parent)


def check_conflicts(allow: list[str], block: list[str]) -> None:
    """許可リストとブロックリストの矛盾を検査する。"""
    allow_set = set(allow)
    for domain in block:
        if domain in allow_set:
            raise BuildError(
                f"同じドメインが allowlist.txt と blocklist.txt の両方にあります: {domain}"
            )
        covered_by = next((parent for parent in allow if is_under(domain, parent)), None)
        if covered_by:
            raise BuildError(
                f"blocklist.txt の {domain} は allowlist.txt の {covered_by} 配下のため"
                "ブロックできません（@@ 例外ルールが優先されます。"
                "許可リストをより狭いドメインに分けてください）"
            )


def fetch_base(url: str) -> str:
    """上流のベースフィルタを取得する。"""
    last_error: Exception | None = None
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "personal-dns-filter/1.0"})
            with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
                data = response.read(MAX_BASE_BYTES + 1)
            if len(data) > MAX_BASE_BYTES:
                raise BuildError(f"上流リストが大きすぎます（{MAX_BASE_BYTES} バイト超）: {url}")
            return data.decode("utf-8-sig")
        except BuildError:
            raise
        except Exception as exc:  # noqa: BLE001 - ネットワーク系の失敗は再試行する
            last_error = exc
            print(
                f"上流リストの取得に失敗しました（{attempt}/{FETCH_ATTEMPTS}）: {exc}",
                file=sys.stderr,
            )
            if attempt < FETCH_ATTEMPTS:
                time.sleep(2 * attempt)
    raise BuildError(f"上流リストを取得できません: {url}: {last_error}")


def parse_base_list(text: str, *, name: str) -> tuple[list[str], str | None]:
    """AdGuard の ||domain^ 形式だけを取り込む。"""
    rules: list[str] = []
    seen: set[str] = set()
    last_modified: str | None = None

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if line.startswith("! Last modified:"):
            last_modified = line.split(":", 1)[1].strip()
            continue
        if not line or line.startswith(("!", "#", "[")):
            continue
        match = _BASE_RULE_RE.fullmatch(line)
        if not match:
            raise BuildError(f"上流リスト {name}:{lineno}: 未対応の行です: {line[:120]!r}")
        domain = match.group(1).lower()
        if len(domain) > 253 or "." not in domain or any(
            not _LABEL_RE.fullmatch(label) for label in domain.split(".")
        ):
            raise BuildError(f"上流リスト {name}:{lineno}: 不正なドメインです: {line[:120]!r}")
        if domain not in seen:
            seen.add(domain)
            rules.append(domain)

    if len(rules) < MIN_BASE_RULES:
        raise BuildError(
            f"上流リスト {name} のルール数が少なすぎます"
            f"（{len(rules)} 件、最低 {MIN_BASE_RULES} 件）"
        )
    return rules, last_modified


def render_filter(
    config: dict[str, Any],
    allow: list[str],
    block: list[str],
    base_rules: list[str],
    base_last_modified: str | None,
) -> str:
    """AdGuard DNS フィルタのテキストを生成する。"""
    base = config.get("base")
    lines = [
        f"! Title: {config['title']}",
        "! Description: 個人用 DNS フィルタ（iOS AdGuard Pro 向け / LINE・Yahoo! 系を許可）",
        f"! Homepage: {config['homepage']}",
        "! Expires: 1 day",
        "! License: GPL-3.0 <https://www.gnu.org/licenses/gpl-3.0.html>",
    ]
    if base:
        lines.extend(
            [
                f"! Base: {base['name']} <{base['homepage']}>",
                f"! Base license: {base['license']} <{base['license_url']}>",
            ]
        )
        if base_last_modified:
            lines.append(f"! Base last modified: {base_last_modified}")

    lines.extend(
        [
            "!",
            "! ===== Allowlist (exceptions, higher priority than block rules) =====",
            *(f"@@||{domain}^" for domain in allow),
        ]
    )
    if block:
        lines.extend(
            [
                "!",
                "! ===== Custom blocklist =====",
                *(f"||{domain}^" for domain in block),
            ]
        )
    if base and base_rules:
        lines.extend(
            [
                "!",
                f"! ===== Base rules: {base['name']} =====",
                *(f"||{domain}^" for domain in base_rules),
            ]
        )
    return "\n".join(lines) + "\n"


def build(
    root: Path = ROOT,
    *,
    fetch: Callable[[str], str] = fetch_base,
) -> tuple[Path, str, dict[str, int]]:
    """設定と入力リストからフィルタを組み立てる。"""
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    allow = load_domains(root / "src" / "allowlist.txt")
    block = load_domains(root / "src" / "blocklist.txt")
    check_conflicts(allow, block)

    base = config.get("base")
    base_rules: list[str] = []
    base_last_modified: str | None = None
    if base:
        text = fetch(base["url"])
        base_rules, base_last_modified = parse_base_list(text, name=base["name"])

    output = render_filter(config, allow, block, base_rules, base_last_modified)
    output_path = root / config["output"]
    stats = {"allow": len(allow), "block": len(block), "base": len(base_rules)}
    return output_path, output, stats


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="個人用 DNS フィルタを生成します")
    parser.add_argument(
        "--check",
        action="store_true",
        help="ファイルを更新せず、現在の出力と一致するか確認する",
    )
    args = parser.parse_args(argv)

    try:
        output_path, output, stats = build()
    except (BuildError, KeyError, TypeError, json.JSONDecodeError, OSError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1

    if args.check:
        current = output_path.read_text(encoding="utf-8") if output_path.exists() else None
        if current != output:
            print(f"差分があります: {output_path}", file=sys.stderr)
            return 1
        print(f"最新です: {output_path}")
        return 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    tmp_path.write_text(output, encoding="utf-8", newline="\n")
    tmp_path.replace(output_path)
    print(
        f"生成しました: {output_path} "
        f"(allow={stats['allow']}, block={stats['block']}, base={stats['base']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
