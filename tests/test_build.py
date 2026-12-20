import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import build  # noqa: E402


class NormalizeDomainTests(unittest.TestCase):
    def normalize(self, text: str) -> str | None:
        return build.normalize_domain(text, source="test", lineno=1)

    def test_normalizes_case_and_trailing_dot(self):
        self.assertEqual(self.normalize(" Example.COM. "), "example.com")

    def test_ignores_comments_and_blank_lines(self):
        self.assertIsNone(self.normalize(""))
        self.assertIsNone(self.normalize("  # comment"))
        self.assertIsNone(self.normalize("! comment"))

    def test_converts_idn_to_punycode(self):
        self.assertEqual(self.normalize("例え.jp"), "xn--r8jz45g.jp")

    def test_rejects_invalid_inputs(self):
        for text in (
            "*.example.com",
            "https://example.com",
            "example.com/path",
            "example.com # inline comment",
            "localhost",
            "-bad.example.com",
            "exa_mple.com",
        ):
            with self.subTest(text=text), self.assertRaises(build.BuildError):
                self.normalize(text)


class ConflictTests(unittest.TestCase):
    def test_rejects_exact_duplicate(self):
        with self.assertRaises(build.BuildError):
            build.check_conflicts(["example.com"], ["example.com"])

    def test_rejects_block_under_allowed_parent(self):
        with self.assertRaises(build.BuildError):
            build.check_conflicts(["yimg.jp"], ["yads.c.yimg.jp"])

    def test_allows_allow_under_blocked_parent(self):
        build.check_conflicts(["ads.example.com"], ["example.com"])


class ParseBaseListTests(unittest.TestCase):
    @mock.patch.object(build, "MIN_BASE_RULES", 2)
    def test_parses_rules_and_metadata(self):
        text = "\n".join(
            [
                "[Adblock Plus]",
                "! Title: oisd small",
                "! Last modified: 2026-12-20T06:08:17+0000",
                "",
                "||ads.example^",
                "||tracker.example^",
                "! comment",
                "||ads.example^",
            ]
        )
        rules, last_modified = build.parse_base_list(text, name="OISD Small")
        self.assertEqual(rules, ["ads.example", "tracker.example"])
        self.assertEqual(last_modified, "2026-12-20T06:08:17+0000")

    @mock.patch.object(build, "MIN_BASE_RULES", 1)
    def test_rejects_unsupported_rule(self):
        for line in ("@@||example.com^", "||example.com^$important", "0.0.0.0 example.com"):
            with self.subTest(line=line), self.assertRaises(build.BuildError):
                build.parse_base_list(line + "\n", name="test")

    @mock.patch.object(build, "MIN_BASE_RULES", 2)
    def test_rejects_too_few_rules(self):
        with self.assertRaises(build.BuildError):
            build.parse_base_list("||only.example^\n", name="test")


class BuildTests(unittest.TestCase):
    def make_project(self, root: Path, *, base: dict | None) -> None:
        (root / "src").mkdir()
        (root / "src" / "allowlist.txt").write_text(
            "# LINE\nline.me\n", encoding="utf-8"
        )
        (root / "src" / "blocklist.txt").write_text(
            "# custom\ntracker.example\n", encoding="utf-8"
        )
        config = {
            "title": "test filter",
            "homepage": "https://example.com/filter",
            "output": "dist/personal-dns.txt",
            "base": base,
        }
        (root / "config.json").write_text(json.dumps(config), encoding="utf-8")

    def test_build_with_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = {
                "name": "OISD Small",
                "url": "https://small.oisd.nl/",
                "homepage": "https://oisd.nl",
                "license": "GPL-3.0",
                "license_url": "https://example.com/LICENSE",
            }
            self.make_project(root, base=base)
            base_text = "\n".join(
                [
                    "[Adblock Plus]",
                    "! Last modified: 2026-12-20T06:08:17+0000",
                    "||ad1.example^",
                    "||ad2.example^",
                    "||ad3.example^",
                ]
            )
            with mock.patch.object(build, "MIN_BASE_RULES", 3):
                output_path, output, stats = build.build(
                    root=root, fetch=lambda url: base_text
                )
            self.assertEqual(output_path, root / "dist" / "personal-dns.txt")
            self.assertEqual(stats, {"allow": 1, "block": 1, "base": 3})
            lines = output.splitlines()
            self.assertIn("@@||line.me^", lines)
            self.assertIn("||tracker.example^", lines)
            self.assertIn("||ad1.example^", lines)
            self.assertLess(lines.index("@@||line.me^"), lines.index("||ad1.example^"))
            self.assertIn("! Base last modified: 2026-12-20T06:08:17+0000", lines)
            self.assertTrue(output.endswith("\n"))

    def test_build_without_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_project(root, base=None)
            _output_path, output, stats = build.build(
                root=root, fetch=lambda url: self.fail("fetch must not be called")
            )
            self.assertEqual(stats, {"allow": 1, "block": 1, "base": 0})
            lines = output.splitlines()
            self.assertIn("@@||line.me^", lines)
            self.assertIn("||tracker.example^", lines)
            self.assertNotIn("! Base:", "\n".join(lines))

    def test_build_output_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_project(root, base=None)
            _, first, _ = build.build(root=root)
            _, second, _ = build.build(root=root)
            self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
