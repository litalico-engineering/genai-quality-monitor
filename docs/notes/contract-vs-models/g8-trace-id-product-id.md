# G8: `trace_id` の先頭に `product_id` を入れる想定なら、入れられない `product_id` がある（正本への確認事項）

[README の 5章](README.md#5-食い違い確認したいこと) の G8 を、テストで確かめた結果とあわせて詳しく書く。
根拠は正本（スキーマ・examples・README）から読み取れることだけにしている。テストにした主張は
[tests/test_synthetic_events.py](../../../tests/test_synthetic_events.py) の `G8ProductIdInTraceIdTest` で確かめている。

* 読んだ正本: `litalico-engineering/genai-quality-contracts` のコミット `86b21186ce1a84faed3701844129d33591a06653`（[schemas/README.md](../../../schemas/README.md) と同じ）
* 対象: `llm-invocation-v1`（`agent-step-v1`・`review-result-v1` も `$defs/id`・`$defs/traceId` を使っているが、ここではテストしていない）

## 1. 確認したいこと

1. **`trace_id` の先頭のセグメントには `product_id` を入れる想定ですか？** 正本の examples ではいつも同じ値ですが、そう決めた記述は見つかりませんでした（2章）
2. 1 が「はい」なら、`product_id` の制約を `trace_id` の先頭に合わせる（`.`・`_` を禁止し、63文字までにする）予定はありますか？ 今の制約のままだと、`product_id` としては正しいのに `trace_id` に入れられない値があります（3章）
3. 1 が「いいえ」なら、先頭には何を入れますか？ たとえばプロダクトの短い名前を入れる場合は、`product_id` との対応をどこで決めますか？
4. 2つ目のセグメントには何を入れますか？ examples では `model.use_case_type` と一致しません（`record-draft` に対して `summary`、`inquiry-agent` に対して `agent`）。パターン上は省略もできます

## 2. 正本から読み取れること

| 正本のどこ | 書かれていること | 先頭 = `product_id` と読めるか |
|---|---|---|
| README「エージェントの実行と人の確定」 | `llm_invocation` の `identity.trace_id` は「呼び出しごとに一意」 | 書かれていない |
| `llm-invocation-v1` の `$defs/traceId` | `^[a-z0-9][a-z0-9-]{0,62}_(?:[a-z0-9][a-z0-9-]{0,62}_)?[0-9A-HJKMNP-TV-Z]{26}$`（description は無い） | 形だけで、中身の意味は書かれていない |
| `llm-invocation-v1` の `$defs/id`（`product_id`） | `^[a-z0-9][a-z0-9._-]{0,127}$` | — |
| `feedback-v1` の `identity.trace_id` | `{"type": ["string", "null"]}`（形を確かめない） | — |
| examples（`trace_id` を持つ30件） | すべて `product_id` が `product-a`、`trace_id` の先頭も `product-a` | **そう見える。** ただし `product_id` は1種類だけなので、偶然そろっているだけの可能性もある |

`trace_id` の形をまとめると、`{先頭}_{2つ目（省略可）}_{ULID}` になる。

## 3. 先頭を `product_id` とした場合の食い違い

```mermaid
flowchart LR
    P["product_id<br/>^[a-z0-9][a-z0-9._-]{0,127}$<br/>（$defs/id）"]
    T["trace_id の先頭<br/>[a-z0-9][a-z0-9-]{0,62}<br/>（$defs/traceId）"]
    P -- "examples では同じ値" --> T
    P -. "`.` `_` を使える<br/>128文字まで" .-> X(("食い違い"))
    T -. "`.` `_` を使えない<br/>63文字まで" .-> X
```

| | `product_id`（`$defs/id`） | `trace_id` の先頭（`$defs/traceId`） |
|---|---|---|
| `.` `_` | 使える | **使えない** |
| 長さ | 1〜128文字 | **1〜63文字** |

`trace_id` の先頭で `_` を使えないのは、`_` が区切りだからだと思われる（`product_c_chat_<ULID>` は `product` + `c_chat` とも `product_c` + `chat` とも読める）。

### 矛盾が起きる場面

`product_id` を `product_c`（または64文字）にしたプロダクトが、examples と同じ作り方（先頭に `product_id`）で `trace_id` を作り、`llm_invocation` を送る場面。

| 手順 | 値 | 契約の検証 |
|---|---|---|
| ① `product_id` を決める | `product_c` | 通る。`product_id` として正しい |
| ② 2つ目と ULID | `chat`・`01JSYN00000000000000000017` | 通る。`trace_id` の部品として正しい |
| ③ examples と同じように組む | `product_c_chat_01JSYN00000000000000000017` | 違反になる（`identity.trace_id`） |
| （参考）同じ組を `feedback` で送る | 同上 | 通る（形を確かめていないため） |

**同じプロダクトの同じ `trace_id` が、`feedback` では通り、`llm_invocation` では拒否される。** 共通基盤の取り込みが契約に違反したイベントを弾くとすると、そのプロダクトの LLM 呼び出しは取り込まれず、評価にも出てこない（このリポジトリのテストでは、取り込みまでは確かめていない）。

## 4. テストケース

データは [data/mock_input/synthetic/](../../../data/mock_input/synthetic/) にあり、各行の `custom.case` にケース名を書いている。

| テスト | データ（`custom.case`） | `product_id` | `trace_id` | 期待 | 意味 |
|---|---|---|---|---|---|
| `test_a` | `valid.jsonl` `g8-part-a-product-id-alone` | `product_c` | `product-a_chat_…03` | 違反0 | `.`・`_` を含む `product_id` は単体では正しい |
| `test_a` | `valid.jsonl` `g8-part-a-product-id-64-chars-alone` | `p`×64 | `product-a_chat_…06` | 違反0 | 64文字の `product_id` は単体では正しい |
| `test_b` | `valid.jsonl` `g8-part-b-trace-id-alone` | `product-a` | `product-a_chat_…04` | 違反0 | 2つ目・ULID の部分は正しい |
| `test_c` | `valid.jsonl` `g8-part-c-feedback-same-pair` | `product_c` | `product_c_chat_…05` | 違反0 | `feedback` では同じ組が通る |
| `test_d` | `invalid.jsonl` `g8-product-id-with-underscore-in-trace-id` | `product_c` | `product_c_chat_…17` | `identity.trace_id` | 先頭に入れると違反になる（文字） |
| `test_d` | `invalid.jsonl` `g8-product-id-64-chars-in-trace-id` | `p`×64 | `p…p_chat_…18` | `identity.trace_id` | 先頭に入れると違反になる（長さ） |
| `test_e1` | `test_d` の1行目 | | | 違反0（**expectedFailure**） | 先頭が `product_id` なら通るはず |
| `test_e2` | `test_d` の2行目 | | | 違反0（**expectedFailure**） | 同上（長さ） |

`test_a` の1行目は `product_c` の行に `product-a` の `trace_id` が付いていても通ることも示している。契約は `product_id` と `trace_id` が対応しているかを確かめていない。

### コード

```python
class G8ProductIdInTraceIdTest(unittest.TestCase):
    UNDERSCORE = "g8-product-id-with-underscore-in-trace-id"
    LONG = "g8-product-id-64-chars-in-trace-id"

    def test_a_product_id_is_valid_alone(self) -> None:
        # product_id と trace_id の対応はスキーマが見ていないので、別プロダクトの trace_id でも通る
        for case in ("g8-part-a-product-id-alone", "g8-part-a-product-id-64-chars-alone"):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.valid[case]), [])

    def test_b_second_segment_and_ulid_part_is_valid_alone(self) -> None:
        self.assertEqual(self._paths(self.valid["g8-part-b-trace-id-alone"]), [])

    def test_c_feedback_accepts_the_same_pair(self) -> None:
        # feedback の trace_id には形のチェックが無い
        self.assertEqual(self._paths(self.valid["g8-part-c-feedback-same-pair"]), [])

    def test_d_product_id_as_trace_id_head_is_rejected_today(self) -> None:
        for case in (self.UNDERSCORE, self.LONG):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.invalid[case]), ["identity.trace_id"])

    @unittest.expectedFailure
    def test_e1_underscore_product_id_should_fit_trace_id_head(self) -> None:
        self.assertEqual(self._paths(self.invalid[self.UNDERSCORE]), [])

    @unittest.expectedFailure
    def test_e2_64_chars_product_id_should_fit_trace_id_head(self) -> None:
        self.assertEqual(self._paths(self.invalid[self.LONG]), [])
```

`_paths` は契約スキーマの検証器（`ContractValidator`）が返した違反の path の一覧。違反が無ければ `[]` になる。

`test_e1`・`test_e2` は「先頭が `product_id` なら（examples がそう見えるとおりなら）通るはず」という期待を書いたもので、今の契約では落ちるため `expectedFailure` を付けている。正本の回答に合わせて扱いを変える。

* 先頭が `product_id` で、契約の制約を直す場合: 直った時点で「予期しない成功（unexpected success）」として報告される。そのときに印を外し、`test_d` を見直す
* 先頭が `product_id` ではない場合: `test_e1`・`test_e2` は前提が無くなるので消す

文字と長さは別々に直る可能性があるので、テストを分けている。

### 結果（2026-12-11）

```text
$ .venv/bin/python -m unittest tests.test_synthetic_events.G8ProductIdInTraceIdTest -v
test_a_product_id_is_valid_alone ... ok
test_b_second_segment_and_ulid_part_is_valid_alone ... ok
test_c_feedback_accepts_the_same_pair ... ok
test_d_product_id_as_trace_id_head_is_rejected_today ... ok
test_e1_underscore_product_id_should_fit_trace_id_head ... expected failure
test_e2_64_chars_product_id_should_fit_trace_id_head ... expected failure

Ran 6 tests in 0.018s
OK (expected failures=2)
```

検証の CLI で同じ行を見ると、違反の内容が分かる。

```text
$ .venv/bin/python -m genai_quality_monitor.cli.validate_events data/mock_input/synthetic/invalid.jsonl
…
invalid.jsonl:8  identity.trace_id  'product_c_chat_01JSYN00000000000000000017' does not match '^[a-z0-9][a-z0-9-]{0,62}_(?:[a-z0-9][a-z0-9-]{0,62}_)?[0-9A-HJKMNP-TV-Z]{26}$'
invalid.jsonl:9  identity.trace_id  'pppp…pppp_chat_01JSYN00000000000000000018' does not match '（同じパターン）'
```

## 5. 再現手順

```bash
# 契約スキーマは schemas/ に SHA 固定で置いてある
.venv/bin/python -m unittest tests.test_synthetic_events.G8ProductIdInTraceIdTest -v
.venv/bin/python -m genai_quality_monitor.cli.validate_events data/mock_input/synthetic/invalid.jsonl
```

## 6. こちらへの影響

* 今のところ動作には影響しない。こちらの設計は `trace_id` から `product_id` を取り出さず、両方を別々に受け取っている
* モック・テストでは `product_c` を使っている箇所がある。正本の回答によっては、`trace_id` を作るときの値をそろえる必要がある
