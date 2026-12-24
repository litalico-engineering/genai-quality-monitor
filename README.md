# genai-quality-monitor

生成AIの回答の品質劣化を検知する仕組み。**いま、設計から作り直している。**

- 作り直しの土台：[docs/notes/design-intent-review/](docs/notes/design-intent-review/README.md)（これまでの設計を、基盤の設計意図と1件ずつ突き合わせたメモ）
- 基盤の契約スキーマ（正本の写し）：[schemas/](schemas/README.md)

これまでの設計書・コード・テスト（ADR 0001、design-notes の D-01〜D-98、03・04 章など）は消した。
見たいときは、消す前のコミット `05838f4`（main）から取り出す。

```bash
git show 05838f4:docs/design/design-notes.md
```

## 架空データで動かす

契約検証 → 取り込み → 固定 Judge のスコア化 → SQLite への保存を、通して動かします。

```bash
.venv/bin/python -m genai_quality_monitor.cli.run
sqlite3 -header -column out/mock.db "SELECT trace_id, date_jst, adjusted_score, flat_score, hard_gate_triggered FROM evaluations"
```

## 開発を始める前に

コミットと PR のルールを確かめる Git フックを有効にします（クローンごとに一度だけ）。

```bash
git config core.hooksPath .githooks
```

ルールの詳細は [docs/contributing/commit-and-pr-rules.md](docs/contributing/commit-and-pr-rules.md) を見てください。
