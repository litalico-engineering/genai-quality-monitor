# メモ: コアの入口15本と日次の流れの役割一覧

**基準**: main の c35ea7d（PR #31 まで）。2026-12-15 時点。
**設計の正**: [03-core-functions.md](../../design/03-core-functions.md)（3-1 関数の地図、3-13 ユースケースからの呼び出し）と [design-notes.md 5-1](../../design/design-notes.md)。このメモは、それらを一枚で見渡すための一覧で、ここに決定は書かない。

「コア15本」は、[03 の 3-13-1 の表](../../design/03-core-functions.md)（ユースケースと cli から直接呼ぶコアの関数）に載っている **15個の入口の関数** を指す。15本はすべて実装済みで、コードの関数名も 03 と一致している。

---

## 1. 名前の3つの層

コアの関数は、ドキュメントによって呼び方と粒度が違う。

| 層 | どこに書いてあるか | 例 |
|---|---|---|
| 役割名 | [ADR 0001:151-155](../../adr/0001-quality-monitor-architecture.md) | 正規化 / 算出対象の制御 / 重み付け / ハードゲート / 減点合算 / 冪等性キー / 移動平均 / 4つの異常検知 / 差分 / レポート組立 |
| 日本語の関数名 | design-notes 5-1、03 の 3-1「一言で」 | 正規化 / 算出対象の決定 / 重みの決定 / 1件スコア化関数 / 日次単位集計関数 / 劣化検知関数 … |
| コードの関数名 | `src/genai_quality_monitor/core/*.py` | `normalize` / `decide_eligibility` / `score_one` / `aggregate_daily` / `detect` … |

ADR の10項目と15本の対応（オレンジ＝15本の入口、グレー＝入口から呼ぶ下位の関数）:

```mermaid
flowchart LR
    subgraph ADR["ADR の役割名"]
        a1["正規化"]
        a2["算出対象の制御"]
        a3["重み付け"]
        a4["ハードゲート"]
        a5["減点合算"]
        a6["冪等性キー"]
        a7["移動平均"]
        a8["4つの異常検知"]
        a9["差分"]
        a10["レポート組立"]
    end

    subgraph CORE["15本の入口（日本語名 / コード）"]
        e5["1件スコア化関数<br/>score_one"]
        e15["冪等性キー<br/>compute_idempotency_key"]
        e7["日次単位集計関数<br/>aggregate_daily"]
        e8["劣化検知関数<br/>detect"]
        e12["1件の差分<br/>compare_with_baseline"]
        e10["レポート生成関数<br/>build_daily_report"]
    end

    subgraph SUB["下位の関数"]
        s1["正規化 normalize"]
        s2["算出対象の決定 decide_eligibility"]
        s3["重みの決定 decide_weights"]
        s0["総合品質スコア化関数 compute_total_score"]
        s4["ハードゲート判定関数 is_hard_gate"]
        s5["減点合算計算関数 penalty_score"]
        s7["移動平均 window_stats"]
        s8["基準①〜④ check_* ×4"]
    end

    a1 -.- s1
    a2 -.- s2
    a3 -.- s3
    a4 -.- s4
    a5 -.- s5
    a6 -.- e15
    a7 -.- s7
    a8 -.- s8
    a9 -.- e12
    a10 -.- e10

    e5 --> s1 & s2 & s3 & s0
    s0 --> s4 & s5
    e7 --> s7
    e8 --> s8

    classDef entry fill:#ffedd5,stroke:#ea580c,color:#1f2937
    classDef sub fill:#f3f4f6,stroke:#9ca3af,color:#1f2937
    class e5,e15,e7,e8,e12,e10 entry
    class s1,s2,s3,s0,s4,s5,s7,s8 sub
```

- ADR の①〜⑤（正規化〜減点合算）は、入口ではなく `score_one` の中の下位の関数にあたる。
- ADR の役割名と日本語の関数名は、少し言い方が違う（「算出対象の**制御**」と「算出対象の**決定**」、「重み**付け**」と「重みの**決定**」）。中身は同じ。
- 15本のうち、ADR の10項目に当たらないもの（Config の検証、JST の基準日、プロダクトの洗い出し、キャリブレーション、回帰の起点、削除の基準日など）は、ADR の後に設計で足された。

---

## 2. 15本の一覧

名前は design-notes 5-1 と 03 の 3-1「一言で」に合わせた。

| # | ドキュメント上の名前 | コードの名前 | 役割 | 入力 → 出力 | 呼ぶ側 | ADR の項目 | テスト |
|---|---|---|---|---|---|---|---|
| 1 | Config 検証関数（変換ステップ Config） | `validate_scoring_config`<br/>config_validation.py:253 | YAML の中身を検証して型にする。不正なら `ConfigError` | `Mapping` → `ScoringConfig` | cli | — | test_config_validation |
| 2 | Config 検証関数（異常検知 Config） | `validate_detection_config`<br/>config_validation.py:343 | 同上 | `Mapping` → `DetectionConfig` | cli | — | test_config_validation |
| 3 | JST の基準日 | `target_date_jst`<br/>timeutil.py:95 | UTC の日時から基準日（JST の日付）を出す | `datetime` → `date` | cli、ingest | — | test_key_and_date |
| 4 | プロダクト用の Config を合わせる | `resolve_product_config`<br/>conversion.py:12 | 既定値に、そのプロダクトの上書きを QC 単位で重ねる | `ScoringConfig`, `product_id` → `ProductScoringConfig` | ingest、benchmark | — | test_conversion |
| 5 | 1件スコア化関数 | `score_one`<br/>scoring.py:75 | 変換ステップ → 総合品質スコア化を順に呼ぶ。失敗は `ScoringError` を返す | `RawJudgeResult`, `ProductScoringConfig` → `ScoreOutcome` | ingest、benchmark | 正規化〜減点合算（中で） | test_score_one、test_scoring |
| 6 | プロダクトの洗い出し | `discover_products`<br/>aggregation.py:15 | データに含まれる `product_id` を重複なく昇順で返す | 評価＋人間評価の列 → `tuple[str]` | **daily** | — | test_aggregation |
| 7 | 日次単位集計関数 | `aggregate_daily`<br/>aggregation.py:65 | [A]〜[D] の窓と、直近 2×window_days 日の日別集計を作る | 評価＋人間評価の列, `product_id`, 基準日, `window_days` → `DailyAggregate` | **daily** | 移動平均（中で） | test_aggregation |
| 8 | 劣化検知関数 | `detect`<br/>detection.py:97 | 基準①〜④を必ず全部呼び、発火したものだけ `Alert` にする | `DailyAggregate`, `DetectionConfig` → `DetectionResult` | **daily** | 4つの異常検知（中で） | test_detection |
| 9 | キャリブレーション（人が悪いとした評価の一覧） | `build_thumbs_down_rows`<br/>calibration.py:12 | 期間内で thumbs_down が付いた評価を一覧にする。判定はしない | 評価＋人間評価の列, 開始日, 終了日 → `tuple[ThumbsDownRow]` | **daily** | — | test_calibration |
| 10 | レポート生成関数 | `build_daily_report`<br/>report.py:56 | 1プロダクト・1日分のレポートの中身を組み立てる | `DailyReportInput` → `Report` | **daily** | レポート組立 | test_report |
| 11 | 回帰の起点 | `pool_since`<br/>retention.py:40 | 回帰に使うテストセットを選ぶ起点日を出す | 基準日, `DetectionConfig` → `date` | benchmark | — | test_retention |
| 12 | ベンチマーク検証関数（1件の差分） | `compare_with_baseline`<br/>benchmark.py:24 | テストセットの1件の基準スコアと新スコアを並べる | `BenchmarkPoolEntry`, `ScoredJudgement`, `RunContext` → `BenchmarkRunResult` | benchmark | 差分 | test_benchmark |
| 13 | 1回の実行分のまとめ | `summarize_runs`<br/>benchmark.py:90 | 回帰結果を run_id × product_id ごとにまとめる | 回帰結果の列, 閾値 → `tuple[BenchmarkSummary]` | benchmark（daily では `build_daily_report` の中で呼ぶ） | — | test_benchmark |
| 14 | 削除の基準日 | `purge_cutoffs`<br/>retention.py:14 | 保持期間を過ぎたデータを消す基準日を出す | 今日, `DetectionConfig` → `PurgeCutoffs` | purge（usecase は未実装。いまは cli の mock_smoke が呼ぶ） | — | test_retention |
| 15 | 冪等性キー | `compute_idempotency_key`<br/>idempotency.py:57 | 重複排除用のキーを作る | イベントの種類, payload → `str` | `EventSource` のアダプタ | 冪等性キー | test_idempotency |

15本の表に無いが、実装されているコアの関数（どれも入口から呼ばれる下位の関数か、移す予定のもの）:

| 関数 | 位置づけ |
|---|---|
| `normalize` / `decide_eligibility` / `decide_weights` / `compute_total_score` / `is_hard_gate` / `penalty_score` | `score_one` の中（3-1 の地図にはある） |
| `daily_stats` / `window_stats` | `aggregate_daily` の中（3-1 の地図にはある） |
| `check_*` ×4 / `is_degraded` | `detect` / `summarize_runs` の中（3-1 の地図にはある） |
| `ensure_single_product` / `select_feedbacks` | `aggregate_daily`・`build_thumbs_down_rows` の中。**3-1 の地図に無い** |
| `parse_utc` / `normalize_utc_iso` / `to_utc_iso` | 日時の読み書き。**3-1 の地図に無い** |
| rounding の関数（`round_for_compare` ほか） | 比べる前の丸め。3-12 の表にはある |
| `parse_judge_result` | 生評価を読む。ingest が呼ぶ。**アダプタへ移す予定**（02 章） |

---

## 3. ユースケースの実装状況

ユースケース層（`src/genai_quality_monitor/usecases/`）は、2026-12-11 に3つまとめて入った。それまでは `cli/mock_smoke.py` に手順を直書きしていた。

| ユースケース | 関数 | 入った PR | 呼ぶコア（15本） | 状況 |
|---|---|---|---|---|
| ingest | `run_ingest` | #27 | 3, 4, 5 | 実装済み |
| benchmark | `run_judge_change` | #29（D-95） | 4, 5, 11, 12 | judge_change は実装済み |
| daily | `run_daily` | #30（D-96） | 6, 7, 8, 9, 10（10 の中で 13） | 実装済み。アラート履歴は暫定（下記） |
| purge | — | — | 14 | **未実装**。cli の mock_smoke が `purge_cutoffs` を直接呼んでいる |

まだ無いもの:
- **`AlertRepository`（F9）**: ポート、`alerts`・`alert_runs` の表、purge が無い。閉じた PR #4 で一度作ったが、main には入っていない。このため daily はアラートを保存せず、レポートのアラート履歴はこの実行で出た分だけになる（D-96 の暫定）。

---

## 4. 日次の流れ（`run_daily`）

[usecases/daily.py](../../../src/genai_quality_monitor/usecases/daily.py) の順。オレンジ＝コア（純粋関数）、青＝ポート（I/O）。

```mermaid
sequenceDiagram
    autonumber
    participant M as run_daily
    participant FR as FeedbackRepository
    participant C as コア
    participant BR as BenchmarkRepository
    participant RW as ReportWriter
    participant N as Notifier

    Note over M: start = 基準日 − (2×window_days − 1)<br/>runs_from = 基準日 − (benchmark_report_days − 1)
    M->>FR: list_evaluations_with_feedback(start, 基準日)
    M->>C: ⑥ プロダクトの洗い出し discover_products
    loop プロダクトごと（失敗しても次へ: D-14）
        M->>C: ⑦ 日次単位集計関数 aggregate_daily
        M->>C: ⑧ 劣化検知関数 detect
        Note over M: アラート履歴 = 今回の分だけ（F9 まで: D-96）
        M->>BR: list_run_results_between(runs_from, 基準日, product_id)
        M->>C: ⑨ キャリブレーション build_thumbs_down_rows
        M->>C: ⑩ レポート生成関数 build_daily_report（中で ⑬ summarize_runs）
        M->>RW: write(report)（先に書き出す: D-35）
        opt アラートがあるとき
            M->>N: notify(alerts)
        end
    end
```

| 手順 | daily.py | 種類 | 呼ぶもの |
|---|---|---|---|
| 1 | 44-45 | 計算 | 読む期間（14日分）と回帰を読む期間（90日分）を決める |
| 2 | 46 | ポート | `FeedbackRepository.list_evaluations_with_feedback` |
| 3 | 47 | コア ⑥ | `discover_products` |
| 4 | 50 | — | そのプロダクトの分に絞る |
| 5 | 51 | コア ⑦ | `aggregate_daily` |
| 6 | 52 | コア ⑧ | `detect` |
| 7 | 55 | 暫定 | アラート履歴 = 今回の分（D-96） |
| 8 | 56 | ポート | `BenchmarkRepository.list_run_results_between`（F6） |
| 9 | 60 | コア ⑨ | `build_thumbs_down_rows` |
| 10 | 57-62 | コア ⑩ | `build_daily_report` |
| 11 | 63 | ポート | `ReportWriter.write` |
| 12 | 64-65 | ポート | `Notifier.notify`（アラートがあるときだけ） |
| 13 | 66-67 | — | 例外は `failed` に残して次のプロダクトへ |

ADR の①〜⑤（正規化〜減点合算）と冪等性キーは、日次では動かない。評価を取り込むとき（ingest）に動き、日次は保存済みのスコアを読む。

---

## 5. ドキュメントとコードのズレ（要確認）

| # | 内容 | 場所 |
|---|---|---|
| 1 | ADR は「ユースケース層は未実装（mock_smoke に直書き）」のまま。実際は3つ実装済み | [ADR 0001:217](../../adr/0001-quality-monitor-architecture.md) |
| 2 | 02 章の daily のシーケンス図が旧名 `list_run_results` のまま（いまは `list_run_results_between`） | [02-hexagonal-architecture.md:265](../../design/02-hexagonal-architecture.md) |
| 3 | D-97 で保持を90日にそろえたが、`purge_cutoffs` のコード・docstring と 03 の 3-12 は「366 × retention_years 日」のまま | core/retention.py:14、[03:661](../../design/03-core-functions.md) |
| 4 | `ensure_single_product`・`select_feedbacks`・`parse_utc` などが 3-1 の地図に無い | 03 の 3-1 |
| 5 | purge のユースケースと `AlertRepository`（F9）が未実装 | — |
