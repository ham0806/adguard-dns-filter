# adguard-dns-filter

iOS 版 AdGuard Pro 向けの個人用 DNS フィルタです。  
**OISD Small（広告ブロック）＋最小限の許可ルール＋自分用の追加ルール**を 1 本のフィルタにまとめ、GitHub Actions で毎日自動更新します。LINE / Yahoo! 系の主要サービスを壊さないよう配慮しつつ、LINE TODAY の広告や Yahoo! 広告などの広告・計測サブドメインは OISD Small にブロックさせます。

- 購読 URL（公開後）:
  - `https://raw.githubusercontent.com/ham0806/adguard-dns-filter/main/dist/personal-dns.txt`
  - ミラー: `https://cdn.jsdelivr.net/gh/ham0806/adguard-dns-filter@main/dist/personal-dns.txt`
- ルール数: 約 6.9 万件（OISD Small 約 68,800 件 + 許可ルール 7 件）  
  iOS のローカル VPN 拡張は合計 50 万ルール前後で不安定になると言われているため、この規模なら余裕があります。

## 構成

| ファイル | 役割 |
| --- | --- |
| `src/allowlist.txt` | ブロック対象から除外するドメイン（1 行に 1 つ）。サブドメインもすべて許可される |
| `src/blocklist.txt` | 追加でブロックするドメイン（1 行に 1 つ） |
| `config.json` | ベースフィルタ（OISD Small）や出力先の設定 |
| `build.py` | 上記を結合して `dist/personal-dns.txt` を生成 |
| `dist/personal-dns.txt` | AdGuard Pro に登録する生成済みフィルタ（GitHub Actions が更新） |

## iOS AdGuard Pro の設定

1. `設定` → `一般` → **高度な設定モード** をオン
2. `DNS通信を保護` をオン
3. `DNSの実装` を **AdGuard** にする
4. `DNSサーバー` は **フィルタリングなし** のものを選ぶ（例: `AdGuard DNS（フィルタリングなし）`、`Cloudflare`、`システムデフォルト`）
5. `DNSフィルタリング` → `DNSフィルタ` → `フィルタを追加` で、上の購読 URL を貼り付ける
6. **有効にする DNS フィルタはこの 1 本だけにする**  
   `AdGuard DNS filter` や `OISD Small` の直接購読、`280blocker` などはオフにする（重複・誤爆・メモリ消費の原因）
7. アプリ側の `許可リスト` に LINE / Yahoo! 系を追加している場合は、このフィルタに含まれているので削除してもよい

> **補足:** このフィルタは DNS レベル専用です。Safari 内の広告は AdGuard の **Safari 保護** 側で消すと、アプリの通信を壊さずに済みます。

### Safari で Google 広告（`#google_vignette` 等）がブロックされない場合

`pagead2.googlesyndication.com` や `googleads.g.doubleclick.net` は本フィルタに含まれていますが、iOS では通信がローカル VPN DNS を迂回すると広告がそのまま表示されます。以下を確認してください。

1. **iCloud プライベートリレー / Safari「IP アドレスを非公開にする」**: 有効だと Safari の名前解決が Apple のリレー経由になり、AdGuard Pro のローカル VPN DNS フィルタをバイパスします。DNS フィルタだけで Safari の広告を止めたい場合はオフにしてください。
2. **プライベートリレーを維持したい場合**: AdGuard Pro の **Safari 保護**（コンテンツブロッカー）を有効にし、iOS「設定 → アプリ → Safari → 機能拡張」で AdGuard をすべてオンにした上で、AdGuard ベースフィルタ・日本語フィルタ等を有効にしてください（Safari 保護はプライベートリレーと併用でき、`#google_vignette` や広告枠の非表示にも対応します）。
3. **DNS の実装とフィルタ更新**: AdGuard Pro の `DNSの実装` が `ネイティブ` だとカスタム DNS フィルタは適用されません（`AdGuard` を選択）。また `DNS保護 → DNSフィルタ` で本フィルタがオンかつ最新に更新されていること、AdGuard の `DNSリクエスト` ログに `pagead2.googlesyndication.com` が「ブロック済み」として出ているかも確認してください。

## カスタマイズ

### 許可ドメインを追加する

`src/allowlist.txt` に 1 行 1 ドメインで追加します。

```text
example.jp
```

- `example.jp` とそのサブドメイン（`a.example.jp` など）がすべて許可されます
- 行頭 `#` または `!` はコメントです
- スキーム（`https://`）・パス・ワイルドカード（`*.`）は書けません

### ブロックドメインを追加する

`src/blocklist.txt` に 1 行 1 ドメインで追加します。

- `allowlist.txt` の親ドメイン配下のドメインは指定できません（`@@` 例外ルールが優先されるため、ビルド時にエラーになります）
- 例: `yimg.jp` を許可している状態で `yads.c.yimg.jp` をブロックしたい場合は、`yimg.jp` の許可をやめて必要なサブドメインだけを個別に許可するか、ベースフィルタ側の該当ルールをあきらめる必要があります

### OISD Small を使わず、完全に手作りの最小リストにする

`config.json` の `"base"` を `null` にします。

```json
{
  "title": "ham0806 personal DNS filter",
  "homepage": "https://github.com/ham0806/adguard-dns-filter",
  "output": "dist/personal-dns.txt",
  "base": null
}
```

これで `src/blocklist.txt` に書いたドメインだけをブロックし、`src/allowlist.txt` を例外として持つ最小構成になります。  
`src/blocklist.txt` が空の場合は、実質「許可リストだけのフィルタ」になります。

### 変更を反映する

- `main` ブランチへ push すると GitHub Actions がテスト・再生成・コミットを行います
- 手元で生成する場合:

  ```bash
  python build.py
  python -m unittest discover -s tests -v
  ```

- 生成ファイルを更新せず差分だけ確認する場合: `python build.py --check`

## 運用メモ

- 更新頻度: 毎日 05:00 JST 頃（cron `0 20 * * *`）に OISD Small を取得して再生成。差分がなければコミットしません
- GitHub Actions の schedule は 60 日間リポジトリに活動がないと自動停止します。停止しても生成済みの `dist/personal-dns.txt` はそのまま使えます。再開は Actions タブから `Run workflow`
- このリポジトリは **public** である必要があります（private リポジトリの raw URL は AdGuard Pro から認証なしで取得できないため）
- リポジトリ名やアカウント名を変えた場合は、`config.json` の `homepage` と README の URL を更新してください
- 上流リストの取得に失敗した場合（OISD 側の障害・形式変更など）はワークフローが失敗し、直前の `dist/personal-dns.txt` がそのまま残ります
- OISD Small は LINE TODAY の広告配信 `a.line.me` や `yads.yjtag.yahoo.co.jp` などの広告・計測サブドメインをブロック対象に含みます。現在の `allowlist.txt` は OISD にブロックルールがないドメインだけを残しているため、これらの広告・計測ルールは打ち消しません
- LINE / Yahoo! の主要機能に問題が出た場合は、ブロックされたドメインを DNS ログで確認し、`src/allowlist.txt` に追加してください（親ドメインを追加すると配下の広告・計測ルールも許可されるので、可能なら必要なサブドメインだけを追加する）

## ライセンス

このリポジトリは [GPL-3.0](LICENSE) です。  
`dist/personal-dns.txt` には **OISD Small**（[oisd.nl](https://oisd.nl)、メンテナ: Stephan van Ruth、[GPL-3.0](https://github.com/sjhgvr/oisd/blob/main/LICENSE)）のルールを取り込んでいます。
