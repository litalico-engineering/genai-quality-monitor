# genai-quality-monitor

> **このブランチ（`chore/scope-to-exception-notes`）について**
> 次の3つのメモの範囲（契約検証 → 取り込み → 変換 → 総合品質スコア化 → DB 格納）だけが動くように、
> それ以外のコード・テスト・ドキュメントを省いている。日次集計・劣化検知・レポート・ベンチマーク回帰・
> 保持期間の削除・mock_smoke は入っていない。設計書（`docs/design/`）は中身を変えずに残しているので、
> 範囲外の章・節や、消したファイルへのリンクが残っている。
>
> - [docs/notes/core-walkthrough/](docs/notes/core-walkthrough/README.md) 契約データ4件で、契約 → 変換 → スコア → DB 格納を通しで確かめる
> - [docs/notes/ingest-exceptions/](docs/notes/ingest-exceptions/README.md) 契約検証と取り込みの例外ケース
> - [docs/notes/scoring-exceptions/](docs/notes/scoring-exceptions/README.md) 変換・スコア化・DB 格納の例外ケース
>
> テスト: `.venv/bin/python -m unittest`

## 開発を始める前に

コミットと PR のルールを確かめる Git フックを有効にします（クローンごとに一度だけ）。

```bash
git config core.hooksPath .githooks
```

ルールの詳細は [docs/contributing/commit-and-pr-rules.md](docs/contributing/commit-and-pr-rules.md) を見てください。
