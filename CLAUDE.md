# CLAUDE.md

## コミットと PR

コミット・push・PR の作成の前に、必ず [docs/contributing/commit-and-pr-rules.md](docs/contributing/commit-and-pr-rules.md) を読んで従うこと。要点は次のとおり。

- 1コミット ＝ 1つの理由。挙動を変えない変更（リファクタ・移動）と、挙動を変える変更は別のコミットにする。
- コミットメッセージは Conventional Commits（`<type>(<scope>): <要約>`）。本文には「なぜ」を書く。レビューの指摘に対応するときは番号（P1 など）を入れる。
- 1 PR ＝ 1つの「できること」。差分 400 行を超えそうなら分けることを提案する。
- PR の説明は `.github/pull_request_template.md` の欄を埋める。
- main には直接 push しない。レビュー対応では PR を閉じず、同じブランチにコミットを積む。
- フックを `--no-verify` で飛ばさない。フックに止められたら、メッセージや変更のほうを直す。
