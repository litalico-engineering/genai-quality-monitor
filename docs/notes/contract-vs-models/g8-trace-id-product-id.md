# G8: `product_id` と `trace_id` の各部分の制約の食い違い（解決済み）

[README の 5章](README.md#5-食い違い確認したいこと) の G8 の経緯と、解決後のテストを書く。
テストにした主張は [tests/test_synthetic_events.py](../../../tests/test_synthetic_events.py) の `G8ProductIdInTraceIdTest` で確かめている。

## 1. 結論

正本の回答（2026-12-11）で、制約の違いは意図したものではなく、厳しい方にそろえたと分かった。正本のコミット `c15db4cacb479df77b8ad1805f813e926f8849ab` で直っていて、このリポジトリの `schemas/` もこの版に上げた。

* `product_id` は `^[a-z0-9][a-z0-9-]{0,62}$` になった。`trace_id` の各部分と同じ制約で、`.`・`_` は使えず、63文字まで。`feedback-v1` の `product_id` も同じ定義（`llm-invocation-v1` の `$defs/id`）を参照する
* `trace_id` は、SDK が `{product_id}_{feature_id}_{ULID}` で組み立てる。feature_id は機能単位の識別子（例: `inquiry-agent`・`chat`）で、指定しないときは `{product_id}_{ULID}` になる
* 「1つ目の部分 = `product_id`」は SDK が組み立てるときの決まりで、スキーマも取り込み側も一致を確かめない
* `product_id` が要るときは、`trace_id` から切り出さずに `identity.product_id` を使う。`trace_id` は中身を解釈せず、一意なキーとして扱う

## 2. 経緯

固定していた正本（`86b21186ce1a84faed3701844129d33591a06653`）では、2つの項目の制約が次のように違っていた。

| | `product_id`（`$defs/id`） | `trace_id` の1つ目の部分（`$defs/traceId`） |
|---|---|---|
| `.` `_` | 使える | 使えない |
| 長さ | 1〜128文字 | 1〜63文字 |

その版の正本には「1つ目の部分 = `product_id`」と決めた記述は無く、examples（30件）でいつも同じ値になっているだけだった。そのため、`product_c` のように `product_id` として正しい値で `trace_id` を組むと `identity.trace_id` の違反になることをテストで示し、次の4点を正本の担当者に確かめた。

1. `trace_id` の1つ目の部分には `product_id` を入れる想定か
2. そうなら、`product_id` の制約を `trace_id` に合わせる予定はあるか
3. そうでないなら、1つ目の部分に何を入れるか
4. 2つ目の部分に何を入れるか（examples では `model.use_case_type` と一致しない）

回答は 1章のとおり。2つ目の部分は `use_case_type` ではなく feature_id だった。

## 3. テストケース

データは [data/mock_input/synthetic/](../../../data/mock_input/synthetic/) にあり、各行の `custom.case` にケース名を書いている。

| テスト | データ（`custom.case`） | `product_id` | `trace_id` | 期待 | 意味 |
|---|---|---|---|---|---|
| `test_a` | `invalid.jsonl` `g8-product-id-underscore` | `product_c` | `product-a_chat_…17` | `identity.product_id` | `_` を含む `product_id` は違反 |
| `test_a` | `invalid.jsonl` `g8-product-id-period` | `product.a` | `product-a_chat_…26` | `identity.product_id` | `.` を含む `product_id` は違反 |
| `test_a` | `invalid.jsonl` `g8-product-id-64-chars` | `p`×64 | `product-a_chat_…18` | `identity.product_id` | 64文字の `product_id` は違反 |
| `test_a` | `invalid.jsonl` `g8-feedback-product-id-underscore` | `product_c` | `product-a_chat_…19` | `identity.product_id` | `feedback` も同じ制約 |
| `test_b` | `invalid.jsonl` `g8-trace-id-head-underscore` | `product-a` | `product_c_chat_…20` | `identity.trace_id` | `trace_id` の1つ目の部分も同じ値を弾く |
| `test_b` | `invalid.jsonl` `g8-trace-id-head-64-chars` | `product-a` | `p…p_chat_…22` | `identity.trace_id` | 同上（長さ） |
| `test_c` | `valid.jsonl` `g8-product-id-63-chars` | `p`×63 | `p…p_chat_…07` | 違反0 | 63文字ちょうどの `product_id` で組んだ `trace_id` は通る |
| `test_c` | `valid.jsonl` `g8-trace-id-without-feature-id` | `product-a` | `product-a_…08` | 違反0 | feature_id を省いた `{product_id}_{ULID}` は通る |

`test_a` の行の `trace_id` は、どれも `product-a` で始まっている。`product_id` と `trace_id` の1つ目の部分が一致しているかは確かめない（1章）ので、`product_id` の違反だけが出る。

英大文字・空文字の `product_id` と、ULID に英小文字や I・L・O・U が入った `trace_id` も `invalid.jsonl` に入れている（`SyntheticEventsTest` で確かめる）。

### コード

```python
class G8ProductIdInTraceIdTest(unittest.TestCase):
    def test_a_product_id_rejects_what_trace_id_parts_reject(self) -> None:
        # 以前は product_id として通っていた値。feedback の product_id も同じ制約
        for case in (
            "g8-product-id-underscore",
            "g8-product-id-period",
            "g8-product-id-64-chars",
            "g8-feedback-product-id-underscore",
        ):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.invalid[case]), ["identity.product_id"])

    def test_b_trace_id_head_rejects_the_same_values(self) -> None:
        for case in ("g8-trace-id-head-underscore", "g8-trace-id-head-64-chars"):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.invalid[case]), ["identity.trace_id"])

    def test_c_sdk_built_trace_id_passes_at_the_boundaries(self) -> None:
        # 63文字ちょうどの product_id で組んだ trace_id と、feature_id を省いた {product_id}_{ULID}
        for case in ("g8-product-id-63-chars", "g8-trace-id-without-feature-id"):
            with self.subTest(case=case):
                self.assertEqual(self._paths(self.valid[case]), [])
```

`_paths` は契約スキーマの検証器（`ContractValidator`）が返した違反の path の一覧。違反が無ければ `[]` になる。

### 結果（2026-12-11、正本 `c15db4c`）

```text
$ .venv/bin/python -m unittest tests.test_synthetic_events.G8ProductIdInTraceIdTest -v
test_a_product_id_rejects_what_trace_id_parts_reject ... ok
test_b_trace_id_head_rejects_the_same_values ... ok
test_c_sdk_built_trace_id_passes_at_the_boundaries ... ok

Ran 3 tests in 0.020s
OK
```

検証の CLI で同じ行を見ると、違反の内容が分かる。

```text
$ .venv/bin/python -m genai_quality_monitor.cli.validate_events data/mock_input/synthetic/invalid.jsonl
…
invalid.jsonl:11  identity.product_id  'product_c' does not match '^[a-z0-9][a-z0-9-]{0,62}$'
invalid.jsonl:12  identity.product_id  'pppp…pppp'（64文字） does not match '^[a-z0-9][a-z0-9-]{0,62}$'
invalid.jsonl:13  identity.product_id  'product.a' does not match '^[a-z0-9][a-z0-9-]{0,62}$'
invalid.jsonl:14  identity.product_id  'product_c' does not match '^[a-z0-9][a-z0-9-]{0,62}$'
invalid.jsonl:15  identity.trace_id    'product_c_chat_01JSYN00000000000000000020' does not match '^[a-z0-9][a-z0-9-]{0,62}_(?:[a-z0-9][a-z0-9-]{0,62}_)?[0-9A-HJKMNP-TV-Z]{26}$'
invalid.jsonl:16  identity.trace_id    'pppp…pppp_chat_01JSYN00000000000000000022' does not match '（同じパターン）'
```

## 4. 再現手順

```bash
# 契約スキーマは schemas/ に SHA 固定で置いてある（schemas/README.md）
.venv/bin/python -m unittest tests.test_synthetic_events.G8ProductIdInTraceIdTest -v
.venv/bin/python -m genai_quality_monitor.cli.validate_events data/mock_input/synthetic/invalid.jsonl
```

## 5. こちらへの影響

* こちらの設計は、もともと `trace_id` から `product_id` を取り出さず、両方を別々に受け取っている。正本の回答と合っているので、設計は変えない
* 契約スキーマで検証しないテスト（設定・レポート・採点など）には、`product_c` を `product_id` に使っているものが残っている。契約上は違反の値なので、`product-c` などに置き換えるかは別に決める
