# 通しテストで止まる箇所

生 JSONL からレポートまでを1本でつないで流したときに、止まる箇所・つながっていない箇所の一覧。テストは [tests/test_end_to_end.py](../../tests/test_end_to_end.py) にある。止まる箇所は `expectedFailure` を付けたケースで示している。直ると unexpected success になって気づけるので、そのときに `expectedFailure` を外し、この一覧も更新する。

確かめた日: 2026-12-11（ブランチ `test/e2e-pipeline-stop-points`）。SP-1〜SP-5 は同じ日に解決済み（SP-5 はブランチ `feat/benchmark-judge-change-two-configs`）。⑤⑥を本番コードに移したのも同じ日（ブランチ `feat/daily-usecase`）

---

## 1. 通しの流れ

```
 生 JSONL
   │
   ▼
 ① 契約検証 ──────── stage_valid_lines（違反した行はここで落とす）     ← SP-1（解決済み）
   │
   ▼
 ② 取り込み ──────── LocalFileEventSource → run_ingest（重複を除く）
   │
   ▼
 ③ スコア算出 ────── run_ingest の中で score_one（Config は validate_scoring_config）   ← SP-2・SP-3（解決済み）
   │
   ├────────────────▶ ④ ベンチマーク ── run_judge_change（FixtureJudgeClient → score_one → compare_with_baseline）  ← SP-4・SP-5（解決済み）
   ▼
 ⑤ 集計・検知 ────── run_daily の中で aggregate_daily → detect（プロダクトごと）
   │
   ▼
 ⑥ レポート・通知 ── build_thumbs_down_rows → build_daily_report → MarkdownCsvReportWriter → ConsoleNotifier（書き出しの後: D-35）
```

①〜⑥は本番コードにある。①は `adapters/contract_validator.py` の `stage_valid_lines`、②③は `usecases/ingest.py` の `run_ingest`、④は `usecases/benchmark.py` の `run_judge_change`、⑤⑥は `usecases/daily.py` の `run_daily`（回帰結果は `BenchmarkRepository.list_run_results_between` で直近90日を読む: F6）。通しテストの `_Pipeline` は①〜⑥を、CLI の `mock_smoke` は①〜④を呼ぶ（`mock_smoke` の通知・レポートはまだ簡易判定）。`mock_smoke` は `--scoring-config`（既定 `config/mock/scoring.yaml`）で従来の Config を、`--new-scoring-config`（既定 `config/mock/scoring_judge_five_level.yaml`）で新しい Judge 用の最新の Config を受け取る（D-95）。`AlertRepository`（F9）がまだ無いので、⑥のアラート履歴はこの実行で出たアラートだけにしている（D-96 の暫定。5章）。

---

## 2. 入力ごとの結果

| 入力 | ① 契約検証 | ② 取り込み | ③ スコア算出 | ④ ベンチマーク | ⑤⑥ 検知・レポート |
|---|---|---|---|---|---|
| `data/mock_input/sample` | 違反 0 | 対話ログ 2・フィードバック 1・Judge 2 | 2件（エラー 0） | 2件（エラー 0・スキップ 0） | 届く。④ 突発事故が発火 |
| `data/mock_input/synthetic` | 違反 16（`invalid.jsonl` の全行） | 対話ログ 5・フィードバック 3・Judge 2・重複 2 | 2件（エラー 0） | 2件（エラー 0・スキップ 0） | 届く。① 最低許容ライン割れが発火 |

---

## 3. 止まる箇所

| # | 段 | 起きること | 原因 | テスト |
|---|---|---|---|---|
| SP-1（解決済み） | ① 契約検証 | 直す前は、`mock_smoke` に `invalid.jsonl` を渡すと、契約に違反した対話ログ8件の本文がそのまま保存される | `LocalFileEventSource` は「スキーマ検証は取り込み側の責務」として検証しない。取り込み側（CLI）にも検証が無い。`validate_events` は別の CLI で、取り込みとつながっていない | `test_sp1_cli_drops_contract_violations` |
| SP-2（解決済み） | ③ スコア算出 | 直す前は、`mock_smoke` の評価は `config_version = "placeholder"` で、Config の版（`e2e-v1`）にならない | `mock_smoke` は三値をそのまま点数にする仮の表（`_PLACEHOLDER_SCORE`）で採点する。Core の `score_one`・`aggregate_daily`・`detect`・`build_daily_report` などを CLI から1つも呼んでいない | `test_sp2_cli_scores_with_core_config` |
| SP-3（解決済み） | ③ スコア算出 | 直す前は、synthetic では評価が0件になり、そこで止まる | synthetic には `llm_invocation` と `feedback` しか無く、`judge_result` が無かった。`benchmark_judge_results.jsonl` も無かった（`mock_smoke` はここで `FileNotFoundError` になっていた）。`valid.jsonl` に ternary の `judge_result` を2行、five_level の `benchmark_judge_results.jsonl` を足した | `test_sp3_synthetic_reaches_report` |
| SP-4（解決済み） | ④ ベンチマーク | 直す前は、テストセット2件のうち `…C6C` が「生評価が fixture にありません」で飛ばされる | sample の `benchmark_judge_results.jsonl` に `…C6B` の1件分しか無かった。`…C6C` の分を足した。テストは「Judge 不可で飛ばされた件が無い」ことだけを見る（算出エラーは SP-5 で見る） | `test_sp4_every_pool_entry_is_rejudged` |
| SP-5（解決済み） | ④ ベンチマーク | 直す前は、残りの `…C6B` も算出エラーになり、回帰結果が0件になる | fixture の新しい Judge は `five_level` だが、採点の Config は `ternary` の1つだけだった（D-42 は新旧を1つの Config で採点する）。`mock_smoke` は自前の五段階の表で避けていたため、表に出ていなかった。judge_change が従来の Config と最新の Config を受け取るようにし（[D-95](../design/design-notes.md)）、新しい生評価を最新の Config（`five_level`）で採点する | `test_sp5_benchmark_runs_at_least_once` |

関連していた課題 [G8](../notes/contract-vs-models/g8-trace-id-product-id.md)（`product_id` と `trace_id` のパターンの食い違い）は、正本の更新で解決済み。

---

## 4. 直す順の案

| 順 | 直すこと | 解ける箇所 |
|---|---|---|
| 1（済） | 通しテストの `_Pipeline` の①〜③を本番コードに移し、`mock_smoke` から呼ぶ | SP-1・SP-2 |
| 2（済） | ベンチマークで、新しい Judge の出力形式に合う Config を渡せるようにする（D-95） | SP-5 |
| 3（済） | sample の `benchmark_judge_results.jsonl` に `…C6C` の分を足す | SP-4 |
| 4（済） | synthetic に `judge_result` と `benchmark_judge_results.jsonl` を足す | SP-3 |

---

## 5. 設計とのずれ（残っている課題）

| 項目 | 設計 | いまの実装 | 直し方の案 |
|---|---|---|---|
| 本文を入れる時点 | 本文は取り込みの**前**に `ContentStore` に入っている。モックでは準備処理が入れる（[D-27](../design/design-notes.md)・[3-13-3](../design/03-core-functions.md)） | 取り込みの途中で、`llm_invocation` を読むたびに `on_invocation` で入れている | 準備処理を `run_ingest` の前に出し、`run_ingest` は `llm_invocation` を扱わない |
| 回答日時・回答側モデルの取り方 | `ContentStore.get` から取る。無ければ評価日時で代え、`missing_content` を数える（F2・D-27） | 同じ実行で読んだ `llm_invocation` の辞書から取る。`missing_content` を数えていない | `run_ingest` が `ContentStore` を受け取り、`get` で取る |
| アラート履歴 | アラートを実行ごとに保存し、レポートには直近14日の履歴（日ごとに最新の実行の分）を出す（F9・D-36・D-44） | — （`run_daily` が保存せず、この実行で出たアラートだけをレポートに渡す: D-96） | `AlertRepository` を作り、`run_daily` から `append_run`・`list_by_date_range` を呼ぶ（別の PR） |

上の2つ（本文・回答日時）は、通しテストの `_Pipeline` にあった形をそのまま `run_ingest` に移したもの。挙動が変わるので、別のコミットで直す。アラート履歴は、`run_daily` を F9 より先に入れたための暫定（D-96）。
