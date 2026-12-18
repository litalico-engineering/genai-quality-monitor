# schemas

基盤（genai-quality-contracts）のイベントの契約スキーマを、手を加えずに写したもの。

| ファイル | 正本か | 用途 |
|---|---|---|
| `event-v1.schema.json` | 正本 | エンベロープ（下の 4 つの `oneOf`） |
| `llm-invocation-v1.schema.json` | 正本 | 対話ログ |
| `feedback-v1.schema.json` | 正本 | 人間評価 |
| `agent-step-v1.schema.json` | 正本 | エージェントの1ステップ |
| `review-result-v1.schema.json` | 正本 | 人が出力を確定・編集した記録 |
| `pipeline-v1.schema.json` | 正本 | 仮名化パイプラインが、どの設定で何をマスクし何を落としたかの記録。4 つのイベントの `pipeline` から `$ref` される |
| `examples/valid/*.json`（15 件） | 正本 | 正本の CI が「通る」と保証している例 |
| `examples/invalid/*.json`（32 件） | 正本 | 正本の CI が「弾かれる」と保証している例 |

## 取得元

- リポジトリ: `litalico-engineering/genai-quality-contracts`
- コミット: `c15db4cacb479df77b8ad1805f813e926f8849ab`（2026-12-11。`product_id` を `trace_id` の各部分と同じ制約にそろえた版: G8）
- 取得したもの: `schemas/` の 6 ファイルと `examples/` の 47 ファイル（どちらも手を加えていない）

正本の新しいコミットに合わせるときは、上の SHA を書き換え、同じ SHA からスキーマと例をまとめて取り直す。例は正本で増えたり消えたりするので、`schemas/examples/` を空にしてから取り直し、上の表の件数（15・32）も合わせる。スキーマが増えたときは、下の `for n in` の一覧にも足す。

```sh
SHA=<新しいコミット>
REPO=litalico-engineering/genai-quality-contracts
for n in agent-step-v1 event-v1 feedback-v1 llm-invocation-v1 pipeline-v1 review-result-v1; do
  gh api "repos/$REPO/contents/schemas/$n.schema.json?ref=$SHA" \
    -H "Accept: application/vnd.github.raw" > "schemas/$n.schema.json"
done
for p in $(gh api "repos/$REPO/git/trees/$SHA?recursive=1" \
    --jq '.tree[] | select(.type=="blob" and (.path|startswith("examples/"))) | .path'); do
  gh api "repos/$REPO/contents/$p?ref=$SHA" \
    -H "Accept: application/vnd.github.raw" > "schemas/$p"
done
```

## 検証のしかた

スキーマ同士は `$id`（URN）で参照し合うので、1 ファイルだけでは検証できない。`schemas/` の 6 ファイルをまとめて登録してから検証する。
