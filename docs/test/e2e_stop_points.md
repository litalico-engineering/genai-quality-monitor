# 通しテストで止まる箇所

生 JSONL からレポートまでを1本でつないで流したときに、止まる箇所・つながっていない箇所の一覧。テストは [tests/test_end_to_end.py](../../tests/test_end_to_end.py) にある。止まる箇所は `expectedFailure` を付けたケースで示している。直ると unexpected success になって気づけるので、そのときに `expectedFailure` を外し、この一覧も更新する。

確かめた日: 2026-12-11（ブランチ `test/e2e-pipeline-stop-points`、`873c6ab` の上）

---

## 1. 通しの流れ

```
 生 JSONL
   │
   ▼
 ① 契約検証 ──────── ContractValidator（違反した行はここで落とす）     ← SP-1
   │
   ▼
 ② 取り込み ──────── LocalFileEventSource + IngestLedger（重複を除く）
   │
   ▼
 ③ スコア算出 ────── score_one（Config は validate_scoring_config）   ← SP-2・SP-3
   │
   ├────────────────▶ ④ ベンチマーク ── FixtureJudgeClient → score_one → compare_with_baseline  ← SP-4・SP-5
   ▼
 ⑤ 集計・検知 ────── aggregate_daily → detect → ConsoleNotifier
   │
   ▼
 ⑥ レポート ──────── build_thumbs_down_rows → build_daily_report → MarkdownCsvReportWriter
```

この順のつなぎ方（`_Pipeline`）は、本番コードにまだ無い。いまは通しテストの中に置いている。いまある CLI の `mock_smoke` は、①を通らず、③で Core を使わない（SP-1・SP-2）。

---

## 2. 入力ごとの結果

| 入力 | ① 契約検証 | ② 取り込み | ③ スコア算出 | ④ ベンチマーク | ⑤⑥ 検知・レポート |
|---|---|---|---|---|---|
| `data/mock_input/sample` | 違反 0 | 対話ログ 2・フィードバック 1・Judge 2 | 2件（エラー 0） | **0件**（SP-4・SP-5） | 届く。④ 突発事故が発火 |
| `data/mock_input/synthetic` | 違反 9（`invalid.jsonl` の全行） | 対話ログ 6・フィードバック 4・重複 2 | **0件で止まる**（SP-3） | — | — |

---

## 3. 止まる箇所

| # | 段 | 起きること | 原因 | テスト |
|---|---|---|---|---|
| SP-1 | ① 契約検証 | `mock_smoke` に `invalid.jsonl` を渡すと、契約に違反した対話ログ8件の本文がそのまま保存される | `LocalFileEventSource` は「スキーマ検証は取り込み側の責務」として検証しない。取り込み側（CLI）にも検証が無い。`validate_events` は別の CLI で、取り込みとつながっていない | `test_sp1_cli_drops_contract_violations` |
| SP-2 | ③ スコア算出 | `mock_smoke` の評価は `config_version = "placeholder"` で、Config の版（`e2e-v1`）にならない | `mock_smoke` は三値をそのまま点数にする仮の表（`_PLACEHOLDER_SCORE`）で採点する。Core の `score_one`・`aggregate_daily`・`detect`・`build_daily_report` などを CLI から1つも呼んでいない | `test_sp2_cli_scores_with_core_config` |
| SP-3 | ③ スコア算出 | synthetic では評価が0件になり、そこで止まる | synthetic には `llm_invocation` と `feedback` しか無く、`judge_result` が無い。`benchmark_judge_results.jsonl` も無い（`mock_smoke` はここで `FileNotFoundError` になる） | `test_sp3_synthetic_reaches_report` |
| SP-4 | ④ ベンチマーク | テストセット2件のうち `…C6C` が「生評価が fixture にありません」で飛ばされる | sample の `benchmark_judge_results.jsonl` に `…C6B` の1件分しか無い | `test_sp4_every_pool_entry_is_rejudged` |
| SP-5 | ④ ベンチマーク | 残りの `…C6B` も算出エラーになり、回帰結果が0件になる | fixture の新しい Judge は `five_level` だが、採点の Config は `ternary` の1つだけ。新しい Judge 用の Config を選ぶ手段が無いので、`score_one` が出力形式の不一致としてエラーにする。`mock_smoke` は自前の五段階の表で避けていたため、表に出ていなかった | `test_sp5_benchmark_runs_at_least_once` |

関連する既知の課題として、[G8](../notes/contract-vs-models/g8-trace-id-product-id.md) がある。`product_id` に `_` を含む場合と64文字ある場合に、`trace_id` のパターンに合わない。テストは `tests/test_synthetic_events.py` の `expectedFailure` 2件。

---

## 4. 直す順の案

| 順 | 直すこと | 解ける箇所 |
|---|---|---|
| 1 | 通しテストの `_Pipeline` を本番の main（CLI）に移し、`mock_smoke` を置き換える | SP-1・SP-2 |
| 2 | ベンチマークで、新しい Judge の出力形式に合う Config を渡せるようにする（設計の決定が要る） | SP-5 |
| 3 | sample の `benchmark_judge_results.jsonl` に `…C6C` の分を足す | SP-4 |
| 4 | synthetic に `judge_result` と `benchmark_judge_results.jsonl` を足す（G8 の決着後） | SP-3 |
