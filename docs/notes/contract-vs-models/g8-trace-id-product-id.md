# G8: `trace_id` に `product_id` をそのまま入れられない場合がある（正本への確認事項）

[README の 5章](README.md#5-食い違い確認したいこと) の G8 を、テストで確かめた結果とあわせて詳しく書く。
ここに書いた主張は、すべて [tests/test_synthetic_events.py](../../../tests/test_synthetic_events.py) の `G8ProductIdInTraceIdTest` で確かめている。

* 読んだ正本: `litalico-engineering/genai-quality-contracts` のコミット `86b21186ce1a84faed3701844129d33591a06653`（[schemas/README.md](../../../schemas/README.md) と同じ）
* 対象: `llm-invocation-v1`（`agent-step-v1`・`review-result-v1` も `$defs/id` を参照しているが、ここではテストしていない）

## 1. 確認したいこと

**`trace_id` の先頭には何を入れる想定ですか？**

1. `product_id` そのもの（要件どおり `{product_id}_{use_case}_{ULID}`）
   → `product_id` の制約を `trace_id` の先頭に合わせる（`.`・`_` を禁止して63文字まで）必要がありそうです
2. `product_id` とは別の短い名前（スラッグ）
   → その名前と `product_id` の対応をどこで決めるのかを教えてください

あわせて、`product_id` に `.`・`_` を含むプロダクトや、64文字以上のプロダクトが実際にあるか（作る予定があるか）も知りたいです。

## 2. どこが食い違っているか

要件（[mock_prep_requirements.md](../../requirements/mock_prep_requirements.md) 前準備）では `trace_id` を `{product_id}_{use_case}_{ULID}` としている。一方、契約では2つの項目の制約が次のように違う。

```mermaid
flowchart LR
    P["product_id<br/>^[a-z0-9][a-z0-9._-]{0,127}$<br/>（$defs/id）"]
    T["trace_id の先頭<br/>[a-z0-9][a-z0-9-]{0,62}<br/>（$defs/traceId）"]
    P -- "要件: そのまま埋め込む" --> T
    P -. "`.` `_` を使える<br/>128文字まで" .-> X(("食い違い"))
    T -. "`.` `_` を使えない<br/>63文字まで" .-> X
```

| | `product_id`（`$defs/id`） | `trace_id` の先頭（`$defs/traceId`） |
|---|---|---|
| `.` `_` | 使える | **使えない** |
| 長さ | 1〜128文字 | **1〜63文字** |

`trace_id` で `_` を使えないのは、`_` が区切りだからだと思われる（`product_c_chat_<ULID>` は `product` + `c_chat` とも `product_c` + `chat` とも読める）。

`feedback-v1` の `identity.trace_id` は `{"type": ["string", "null"]}` だけで、形を確かめていない。そのため、この食い違いは `llm-invocation-v1` でだけ表に出る。

## 3. 矛盾が起きる場面

`product_id` を `product_c`（または64文字）にしたプロダクトが、要件どおりに `trace_id` を作って `llm_invocation` を送る場面。

| 手順 | 値 | 契約の検証 |
|---|---|---|
| ① `product_id` を決める | `product_c` | ✅ `product_id` として正しい |
| ② use_case と ULID | `chat`・`01JSYN00000000000000000017` | ✅ `trace_id` の部品として正しい |
| ③ 要件どおりに組む | `product_c_chat_01JSYN00000000000000000017` | ❌ `identity.trace_id` が違反 |
| （参考）同じ組を `feedback` で送る | 同上 | ✅ 通る（形を確かめていないため） |

**同じプロダクトの同じ `trace_id` が、`feedback` では通り、`llm_invocation` では拒否される。** 結果として、そのプロダクトの LLM 呼び出しは取り込まれず、評価にも出てこない。

## 4. テストケース

データは [data/mock_input/synthetic/](../../../data/mock_input/synthetic/) にあり、各行の `custom.case` にケース名を書いている。

| テスト | データ（`custom.case`） | `product_id` | `trace_id` | 期待 | 意味 |
|---|---|---|---|---|---|
| `test_a` | `valid.jsonl` `g8-part-a-product-id-alone` | `product_c` | `product-a_chat_…03` | 違反0 | `.`・`_` を含む `product_id` は単体では正しい |
| `test_a` | `valid.jsonl` `g8-part-a-product-id-64-chars-alone` | `p`×64 | `product-a_chat_…06` | 違反0 | 64文字の `product_id` は単体では正しい |
| `test_b` | `valid.jsonl` `g8-part-b-trace-id-alone` | `product-a` | `product-a_chat_…04` | 違反0 | `chat`・ULID の部分は正しい |
| `test_c` | `valid.jsonl` `g8-part-c-feedback-same-pair` | `product_c` | `product_c_chat_…05` | 違反0 | `feedback` では同じ組が通る |
| `test_d` | `invalid.jsonl` `g8-product-id-with-underscore-in-trace-id` | `product_c` | `product_c_chat_…17` | `identity.trace_id` | 組むと違反になる（文字） |
| `test_d` | `invalid.jsonl` `g8-product-id-64-chars-in-trace-id` | `p`×64 | `p…p_chat_…18` | `identity.trace_id` | 組むと違反になる（長さ） |
| `test_e1` | `test_d` の1行目 | | | 違反0（**expectedFailure**） | 要件どおりなら通るはず |
| `test_e2` | `test_d` の2行目 | | | 違反0（**expectedFailure**） | 同上（長さ） |

`test_a` の1行目は、`product_c` の行に `product-a` の `trace_id` が付いていても通ることも示している。契約は `product_id` と `trace_id` が対応しているかを確かめていない。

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

    def test_b_use_case_and_ulid_part_is_valid_alone(self) -> None:
        self.assertEqual(self._paths(self.valid["g8-part-b-trace-id-alone"]), [])

    def test_c_feedback_accepts_the_same_pair(self) -> None:
        # feedback の trace_id には形のチェックが無い
        self.assertEqual(self._paths(self.valid["g8-part-c-feedback-same-pair"]), [])

    def test_d_combined_llm_trace_id_is_rejected_today(self) -> None:
        for case in (self.UNDERSCORE, self.LONG):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.invalid[case]), ["identity.trace_id"])

    @unittest.expectedFailure
    def test_e1_underscore_product_id_should_fit_trace_id_per_requirement(self) -> None:
        self.assertEqual(self._paths(self.invalid[self.UNDERSCORE]), [])

    @unittest.expectedFailure
    def test_e2_64_chars_product_id_should_fit_trace_id_per_requirement(self) -> None:
        self.assertEqual(self._paths(self.invalid[self.LONG]), [])
```

`_paths` は、契約スキーマの検証器（`ContractValidator`）が返した違反の path の一覧。違反が無ければ `[]` になる。

`test_e1`・`test_e2` は「要件どおりなら通るはず」という期待を書いたもので、今の契約では落ちるため `expectedFailure` を付けている。正本が直れば「予期しない成功（unexpected success）」として報告されるので、そのときに印を外し、`test_d` を見直す。文字と長さは別々に直る可能性があるので、テストを分けている。

### 結果（2026-12-11）

```text
$ .venv/bin/python -m unittest tests.test_synthetic_events.G8ProductIdInTraceIdTest -v
test_a_product_id_is_valid_alone ... ok
test_b_use_case_and_ulid_part_is_valid_alone ... ok
test_c_feedback_accepts_the_same_pair ... ok
test_d_combined_llm_trace_id_is_rejected_today ... ok
test_e1_underscore_product_id_should_fit_trace_id_per_requirement ... expected failure
test_e2_64_chars_product_id_should_fit_trace_id_per_requirement ... expected failure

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
