# schemas

イベントの契約スキーマ。取り込みの前に、生イベントをこれで検証する（要件 前準備②・設計 F1）。

| ファイル | 正本か | 用途 |
|---|---|---|
| `event-v1.schema.json` | 正本 | エンベロープ（下の 4 つの `oneOf`） |
| `llm-invocation-v1.schema.json` | 正本 | 対話ログ |
| `feedback-v1.schema.json` | 正本 | 人間評価 |
| `agent-step-v1.schema.json` | 正本 | モックでは使わない。`event-v1` の `$ref` を解決するために置く |
| `review-result-v1.schema.json` | 正本 | 同上 |
| `local/judge-result-v0.schema.json` | **正本ではない** | Judge 生評価のモック用の暫定スキーマ（[比較メモ](../docs/notes/contract-vs-models/README.md) 1-1・G3） |
| `examples/valid/*.json`（11 件） | 正本 | 正本の CI が「通る」と保証している例。こちらの検証器も違反 0 件になることをテストで確かめる |
| `examples/invalid/*.json`（20 件） | 正本 | 正本の CI が「弾かれる」と保証している例。こちらの検証器も違反を出すことをテストで確かめる（feedback の例は正本に無い） |

## 取得元

- リポジトリ: `litalico-engineering/genai-quality-contracts`
- コミット: `86b21186ce1a84faed3701844129d33591a06653`
- 取得したもの: `schemas/` の 5 ファイルと `examples/` の 31 ファイル（どちらも手を加えていない）

正本の新しいコミットに合わせるときは、上の SHA を書き換え、同じ SHA からスキーマと例をまとめて取り直す。例は正本で増えたり消えたりするので、`schemas/examples/` を空にしてから取り直し、テストの件数（11・20）も合わせる。

```sh
SHA=<新しいコミット>
REPO=litalico-engineering/genai-quality-contracts
for n in agent-step-v1 event-v1 feedback-v1 llm-invocation-v1 review-result-v1; do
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

スキーマ同士は `$id`（URN）で参照し合うので、1 ファイルだけでは検証できない。
[`adapters/contract_validator.py`](../src/genai_quality_monitor/adapters/contract_validator.py) が
`schemas/` と `schemas/local/` をまとめて `referencing.Registry` に登録し、`event_type` ごとに検証先を選ぶ。

JSONL の違反は次のコマンドで書き出す。

```sh
uv run python -m genai_quality_monitor.cli.validate_events data/mock_input/sample
```
