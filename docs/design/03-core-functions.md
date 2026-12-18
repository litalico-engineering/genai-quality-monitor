# 3. コアの純粋関数

[← 目次](README.md) ｜ 前: [2. ヘキサゴナル概要](02-hexagonal-architecture.md) ｜ 次: [4. データモデル](04-data-model.md)

> **この章で分かること**
>
> * コア（`core/`）にどんな純粋関数があり、何を受け取って何を返すか（3-1）
> * 全関数に共通する約束（3-2）と、新しく足すデータ型（3-3）
> * 関数ごとの仕様（シグネチャ・規則・エラー・例）（3-4〜3-12）
> * main とコアからの呼び出しフロー（3-13）
> * 仕様を書く中で新しく決めたこと（3-14）
> * エラーの型と固定の文言（3-15）
>
> 関数の分け方を決めた経緯は [設計検討メモ 5章・6章](design-notes.md)。この章は「実装するときに見る仕様」として書く。関数名・型名は実装時の名前の案で、コードができたらコードに合わせて直す。

---

## 3-1. 関数の地図

ファイル（モジュール）ごとに関数を並べた。矢印は「この関数の出力が、あの関数の入力になる」。🟧 は既にコードがあるもの、それ以外はこれから作るもの。

```mermaid
flowchart LR
    subgraph cfg["config_validation.py（Config の検証）"]
        A1["validate_scoring_config"]
        A2["validate_detection_config"]
    end
    subgraph conv["conversion.py（変換ステップ ①〜③）"]
        A3["resolve_product_config"]
        B1["normalize ①"]
        B2["decide_eligibility ②"]
        B3["decide_weights ③"]
    end
    subgraph sc["scoring.py（総合品質スコア化 ④⑤）"]
        C1["is_hard_gate ④"]
        C2["penalty_score ⑤"]
        C3["compute_total_score"]
        C4["score_one<br/>（1件スコア化）"]
    end
    subgraph agg["aggregation.py（日次集計）"]
        D0["discover_products"]
        D1["daily_stats"]
        D2["window_stats"]
        D3["aggregate_daily"]
    end
    subgraph det["detection.py（劣化検知）"]
        E1["check_below_floor ①"]
        E2["check_gradual_decline ②"]
        E3["check_sudden_drop ③"]
        E4["check_hard_gate_spike ④"]
        E5["detect"]
    end
    subgraph bm["benchmark.py（ベンチマーク検証）"]
        F1["compare_with_baseline"]
        F2["is_degraded"]
        F3["summarize_runs"]
    end
    subgraph cal["calibration.py"]
        G1["build_thumbs_down_rows"]
    end
    subgraph rep["report.py"]
        H1["build_daily_report"]
    end
    subgraph etc["その他（idempotency.py・timeutil.py・retention.py・rounding.py）"]
        I1["compute_idempotency_key"]:::exist
        I2["target_date_jst"]:::exist
        I3["purge_cutoffs"]
        I5["pool_since"]
        I4["round_for_compare"]
    end

    A1 --> A3 --> C4
    C4 --> B1 & B2 & B3
    B1 & B2 & B3 --> C3
    C3 --> C1 & C2
    D1 & D2 --> D3 --> E5
    E5 --> E1 & E2 & E3 & E4
    A2 --> E5
    C4 --> F1 --> F3
    F2 --> F3
    E5 --> H1
    D3 --> H1
    F3 --> H1
    G1 --> H1
    I4 -.-> E5 & F2

    classDef exist fill:#fed7aa,stroke:#ea580c,color:#1f2937
    classDef default fill:#ffedd5,stroke:#ea580c,color:#1f2937
```

| ファイル | 関数 | 一言で | モデル図 |
|---|---|---|---|
| `config_validation.py` | `validate_scoring_config` / `validate_detection_config` | YAML の中身を検証して型にする | — |
| `conversion.py` | `resolve_product_config` / `normalize` / `decide_eligibility` / `decide_weights` | プロダクト用の Config を合わせる、ラベル → 0.0〜4.0、算出対象、重み | ①〜③ |
| `scoring.py` | `is_hard_gate` / `penalty_score` / `compute_total_score` / `score_one` | 即0点か、減点合算、調整後・フラットスコア、1件まるごと | ④⑤ |
| `aggregation.py` | `discover_products` / `daily_stats` / `window_stats` / `aggregate_daily` | プロダクトの洗い出し、1日分、期間分、[A]〜[D] | 日次バッチ集計 |
| `detection.py` | `check_*` ×4 / `detect` | 基準①〜④を独立に判定 | 4つの異常検知基準 |
| `benchmark.py` | `compare_with_baseline` / `is_degraded` / `summarize_runs` | 1件の差分、デグレか、実行1回分のまとめ | ベースライン突合 |
| `calibration.py` | `build_thumbs_down_rows` | 人が悪いとした評価の一覧 | 人間フィードバックの並記 |
| `report.py` | `build_daily_report` | レポートの中身を組み立てる | レポート生成 |
| `idempotency.py` / `timeutil.py` / `retention.py` / `rounding.py` | `compute_idempotency_key` / `target_date_jst` / `purge_cutoffs`・`pool_since` / `round_for_compare` | 冪等性キー、JST の基準日、削除の基準日、閾値と比べる前の丸め | — |

---

## 3-2. 全関数に共通する約束

| # | 約束 | 中身 |
|---|---|---|
| P1 | I/O をしない | ファイル・DB・ネットワーク・標準出力に触れない。`datetime.now()`・乱数も使わない（必要なら引数で受け取る） |
| P2 | 引数を書き換えない | 入力も出力も `frozen=True` の dataclass・タプル・`Mapping`。新しい値を作って返す |
| P3 | 同じ入力なら同じ出力 | 並び順も決める（下の「並び順」の列）。辞書の順番に頼らない |
| P4 | 1件の失敗は値で返す | 1件ずつ処理するもの（スコア化）は `ScoringError` を返す。例外にしない（[2章 2-7](02-hexagonal-architecture.md#2-7-エラーの扱い)） |
| P5 | 前提が壊れていたら例外 | Config の不正（起動時に1回だけ検証）は `ConfigError`。呼び出し側の誤り（違うプロダクトのデータを混ぜた等）は `CoreInputError`（`ValueError` を継承）。どちらも「直すまで動かさない」種類の誤り。**エラーの種類・値・文言はすべて固定し、テストする**（3-15） |
| P6 | 閾値の比較は丸めてから | スコアの有効桁は小数第2位までなので、閾値と比べる値は **小数第3位を四捨五入して小数第2位にしてから** 比べる（`round_for_compare`: 3-12）。例: `3.5 - 3.8` は `-0.2999999999999998` になるが、丸めると `-0.30` でデグレと判定される。率（④ 即0点率）は **百分率にしてから** 同じく丸める（1/29 = 3.448…% → 3.45% で、3% を超えるので発火。0.03448… をそのまま小数第2位にすると 0.03 になり、発火しなくなるため）。レポートに出す値も、同じく小数第2位に丸めた値にする（D-53）。平均は、合計と割り算を `Decimal` で行ってから丸める（float で足して割ると、10進でちょうど 3.015 の平均が 3.0149999999999997 になり、3.01 に丸まるため: D-54）。保存する値は丸めない **差と閾値を比べるもの（②③・デグレ判定）は、差を取る前に2つの値をそれぞれ `Decimal(str(値))` にしてから引き、その差を丸める**（float で引いてから丸めると、10進でちょうど −0.295 の差が値の組み合わせしだいで −0.30 にも −0.29 にもなるため。例: 3.01 − 3.305 は float で −0.29500…04、3.205 − 3.5 は −0.29499…93。D-32）。 |
| P7 | 割る数が0なら値なし | 平均・率は件数0なら `None`。0 で割らない |
| P8 | 1プロダクト分だけ受け取る | 集計・検知・レポートの関数は1プロダクトのデータだけを受け取る。混ざっていたら `ValueError`（D-14） |
| P9 | 前提を確かめる場所は1か所 | 入力の前提（算出対象の QC がある、窓の `start` ≤ `end`、値が有限の数など）を呼び出し元の関数や Config の検証が保証しているときは、呼ばれる側では確かめない。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（テストもしない）。そうした関数は「エラー」の行に「なし」と、前提を保証する場所を書く（D-48） |

---

## 3-3. 新しく足すデータ型

既存の型（`RawJudgeResult`・`EvaluationRecord`・`EvaluationWithFeedback`・`BenchmarkPoolEntry`・`BenchmarkRunResult`・`Alert`・`Report` など）は `core/models.py` にある。ここでは、純粋関数のために新しく足す型だけを並べる。既存の型には次のフィールドを足す: `BenchmarkRunResult` に `product_id`（F6）・`base_flat_score`・`new_flat_score`（フラットスコアの基準と新しい値。名前は `base_adjusted_score` / `new_adjusted_score`・`BenchmarkPoolEntry.base_flat_score` にそろえる。D-30・D-51）、`EvaluationRecord` に `adjusted_score_unclamped`・`flat_score_unclamped`（0.0 の下限で止める前の値。`ScoreResult` から写し、即0点なら `None`。キャリブレーションの「止める前の値」の出どころ。既定値は付けない）。

```mermaid
classDiagram
    direction LR
    class ScoringConfig {
        config_version
        judge_output_format
        normalization
        qc_ids
        default_eligible
        default_weights
        product_overrides
    }
    class ProductScoringConfig {
        product_id
        config_version
        judge_output_format
        normalization
        qc_ids
        eligible
        weights
    }
    class ScoreResult {
        adjusted_score
        flat_score
        hard_gate_triggered
        adjusted_score_unclamped
        flat_score_unclamped
    }
    class ScoredJudgement {
        trace_id
        product_id
        config_version
        result
        qc_scores
        qc_eligible
    }
    class ScoringError {
        kind
        trace_id
        qc_id
        detail
    }
    class DetectionConfig
    class DayStats
    class WindowStats
    class DailyAggregate {
        product_id
        base_date
        a
        b
        c
        d
        days
    }
    class CriterionResult {
        kind
        status
        value
        threshold
        detail
    }
    class DetectionResult {
        product_id
        base_date
        criteria
        alerts
    }
    class RunContext
    class BenchmarkSummary
    class ThumbsDownRow
    class DailyReportInput

    ScoringConfig --> ProductScoringConfig : resolve_product_config
    ProductScoringConfig --> ScoredJudgement : score_one
    ProductScoringConfig --> ScoringError : score_one
    ScoredJudgement *-- ScoreResult
    DailyAggregate *-- DayStats
    DailyAggregate *-- WindowStats
    DetectionResult *-- CriterionResult
    DailyReportInput o-- DailyAggregate
    DailyReportInput o-- DetectionResult
    DailyReportInput o-- BenchmarkSummary
    DailyReportInput o-- ThumbsDownRow
```

| 型 | フィールド | 説明 |
|---|---|---|
| `ScoringConfig` | `config_version: str`, `judge_output_format: str`（`ternary` / `five_level`）, `normalization: Mapping[str, float]`（ラベル → 0.0〜4.0。キーは文字列）, `qc_ids: tuple[str, ...]`, `default_eligible: Mapping[str, bool]`, `default_weights: Mapping[str, float]`, `product_overrides: Mapping[str, QcOverride]` | 変換ステップ Config ファイル1つ分 |
| `QcOverride` | `eligible: Mapping[str, bool]`, `weights: Mapping[str, float]`（どちらも一部の QC だけでよい） | プロダクトごとの上書き |
| `ProductScoringConfig` | `product_id`, `config_version`, `judge_output_format`, `normalization`, `qc_ids`, `eligible: Mapping[str, bool]`, `weights: Mapping[str, float]`（全 QC 分そろっている） | 既定値に上書きを重ねた、1プロダクト用の Config |
| `ScoreResult` | `adjusted_score: float`, `flat_score: float`, `hard_gate_triggered: bool`, `adjusted_score_unclamped: float \| None`, `flat_score_unclamped: float \| None` | 総合品質スコア化の結果 |
| `ScoredJudgement` | `trace_id`, `product_id`, `config_version`, `result: ScoreResult`, `qc_scores: Mapping[str, float \| None]`（Config の全 QC。生評価に無い QC は `None`）, `qc_eligible: Mapping[str, bool]` | 1件スコア化の成功。main がこれと `RawJudgeResult` から `EvaluationRecord` を作る |
| `ScoringError` | `kind: ScoringErrorKind`, `trace_id: str`, `qc_id: str \| None`, `detail: str` | 1件スコア化の失敗（D-10） |
| `ScoreOutcome` | `ScoredJudgement \| ScoringError` | `score_one` の戻り値 |
| `DetectionConfig` | `floor: float`(3.2), `gradual_threshold: float`(−0.3), `sudden_threshold: float`(−0.3), `hard_gate_rate_threshold: float`(0.03), `degrade_threshold: float`(−0.3), `window_days: int`(7), `benchmark_report_days: int`(90), `pool_retention_days: int`(90), `retention_years: int`(1), `timezone: str`(`Asia/Tokyo`) | 異常検知 Config ファイル1つ分 |
| `DayStats` | `date`, `eval_count`, `score_sum`, `hard_gate_count`, `qc_score_sum: Mapping[str, float]`, `qc_count: Mapping[str, int]`, `feedback_count`, `thumbs_down_count`, `config_versions: tuple[str, ...]`（その日の評価の `config_version`。重複を除いた昇順。R8）。計算で出すもの: `daily_score`, `hard_gate_rate`, `human_bad_rate`, `qc_average(qc_id)`（いずれも件数0なら `None`） 。作った後は書き換えられない（`qc_score_sum`・`qc_count` は読み取り専用の Mapping。D-65） | 1日分の集計 |
| `WindowStats` | `start: date`, `end: date`（両端を含む）, `eval_count`, `score_sum`。計算で出すもの: `average`（件数0なら `None`） | 期間分の集計（移動平均） |
| `DailyAggregate` | `product_id`, `base_date`, `a: DayStats`, `b / c / d: WindowStats`, `days: tuple[DayStats, ...]`（直近14日・日付の古い順） | 日次単位集計の結果 |
| `CriterionStatus` | `FIRED` / `NOT_FIRED` / `SKIPPED` | 基準1つの判定結果 |
| `CriterionResult` | `kind: AlertKind`, `status`, `value: float \| None`, `threshold: float`, `detail: str`, `compared_value: Decimal \| None`, `compared_threshold: Decimal` | 基準1つ分。`value`・`threshold` は丸める前の値（`Alert` に入る）。`compared_value`・`compared_threshold` は **判定で実際に比べた値**（小数第2位に丸めた `Decimal`。④は百分率）。スキップなら `compared_value` は `None`。レポートはこの2つを出す（D-72） |
| `DetectionResult` | `product_id`, `base_date`, `criteria: tuple[CriterionResult, ...]`（①〜④の順で必ず4つ）, `alerts: tuple[Alert, ...]` | 劣化検知の結果 |
| `RunContext` | `run_id`, `kind: BenchmarkKind`, `executed_at_utc`, `new_judge_model_id`, `new_judge_prompt_version` | 回帰の実行1回分の情報（main が決める）。新スコアからは分からないものだけを持つ（新しい Config の版は `scored.config_version` から取る: D-69） |
| `BenchmarkSummary` | `run_id`, `product_id`, `kind`, `executed_at_utc`, `base_config_versions: tuple[str, ...]`, `new_config_version`, `new_judge_model_id: str \| None`, `new_judge_prompt_version: str \| None`, `count`, `mean_diff: Decimal`, `mean_flat_diff: Decimal`, `degraded_count`, `run_degraded: bool` | 実行1回分のまとめ（`mean_flat_diff` は判定に使わず、レポートで見せるだけ: D-40）。平均は丸める前の `Decimal` で、`run_degraded` はこれを `round_decimal_for_compare` で丸めて決める。レポートも同じ関数で丸めて出す（D-72）。Judge の版は `judge_change` のときだけ入る（D-73） |
| `ThumbsDownRow` | `target_date`, `product_id`, `trace_id`, `message_id`, `adjusted_score`, `adjusted_score_unclamped`, `hard_gate_triggered`, `qc_scores`, `qc_reasons`, `comments: tuple[str, ...]`, `shared_feedback_rows: int`（同じ人間評価が付いた行数。D-37）。作った後は書き換えられない（`qc_scores`・`qc_reasons` は読み取り専用の Mapping。D-93） | thumbs_down の付いた評価1件 |
| `DailyReportInput` | `product_id`, `base_date`, `aggregate`, `detection`, `alert_history: tuple[Alert, ...]`, `benchmark_results: tuple[BenchmarkRunResult, ...]`, `thumbs_down_rows`, `detection_config` | レポート生成に渡すもの一式 |

`ScoringConfig`・`QcOverride` の `Mapping` の項目は、検証（3-4）が作った dict を `MappingProxyType` で包んだもので、書き換えられない（書き換えると `TypeError`。D-58）。書き換えてよいのは検証の中だけ。`ProductScoringConfig` の `Mapping` の項目も、作るときに dict に写してから `MappingProxyType` で包むので書き換えられない（渡した元の dict を後で変えても影響しない。D-60）。`ScoredJudgement` の `qc_scores`・`qc_eligible` も同じく、作るときに写して包む（D-63）。

---

## 3-4. Config の検証（`core/config_validation.py`）

YAML を読むのは cli。コアは読み込んだ中身（`Mapping`）を受け取って検証する。YAML のキー構造は次のとおり（D-23）。

```yaml
# configs/adapter_config_v1.yaml（変換ステップ Config）
config_version: "v1"
judge_output_format: ternary        # ternary / five_level
normalization:                      # ラベル → 0.0〜4.0（小数第1位まで）
  OK: 4.0
  warning: 2.0
  critical: 0.0
defaults:                           # QC の一覧は defaults.eligible のキーで決まる
  eligible: {QC-01: true, QC-02: true, QC-03: true, QC-04: true, QC-05: true}
  weights:  {QC-01: 1.0, QC-02: 1.0, QC-03: 1.0, QC-04: 1.0, QC-05: 1.0}
products:                           # プロダクトごとの上書き（無くてもよい。QC 単位）
  product_a:
    eligible: {QC-04: false}
    weights:  {QC-03: 2.0}
```

```yaml
# configs/detection_config_v1.yaml（異常検知 Config。キーは DetectionConfig の項目名）
floor: 3.2
gradual_threshold: -0.3
sudden_threshold: -0.3
hard_gate_rate_threshold: 0.03
degrade_threshold: -0.3
window_days: 7
benchmark_report_days: 90
pool_retention_days: 90
retention_years: 1
timezone: Asia/Tokyo
```

### `validate_scoring_config`

```python
def validate_scoring_config(raw: Mapping[str, Any]) -> ScoringConfig
```

| | |
|---|---|
| 役割 | 変換ステップ Config の中身を検証し、`ScoringConfig` にする |
| 規則 | ・`config_version` が空でない<br/>・`judge_output_format` が `ternary` / `five_level` のどちらか<br/>・正規化マッピングのキーが形式と合う（三値: `OK` `warning` `critical`、五段階: `1`〜`5`）。キーは文字列にそろえる<br/>・マッピングの値が 0.0〜4.0 で、**小数第1位まで**（第2位以降があればエラー。D-22）<br/>・`defaults` で全 QC に算出対象フラグと重みがある。重みは正の数で **小数第1位まで**（D-22）<br/>・`products.<id>` の上書きに出てくる QC は `qc_ids` にあるものだけ。重みは正の数で小数第1位まで |
| 追加の規則（D-24） | ・必須のキーが無ければエラー（`products` は無くてよい）<br/>・QC の一覧は `defaults.eligible` のキー。`defaults.weights`・上書きにそれ以外の QC があればエラー<br/>・数値は整数も受け付けて float にする（`4` → 4.0）。`true` / `false` と、YAML で float になる有限でない数（`.nan`・`.inf`・`-.inf`）は数として受け付けない（D-47）<br/>・算出対象フラグは `true` / `false` だけ<br/>・`judge_output_format` が不明なら、正規化マッピングのキーは確かめない（照らし合わせる形式が決まらないため。D-25 U1）<br/>・1つの値が複数の規則に反しても `problems` には1件だけ入れる。数か → 範囲 → 小数の桁数 の順に確かめ、最初に反した規則を記録する（D-25 U2）<br/>・既定値、または上書きを重ねた結果、算出対象の QC が1つも無いプロダクトがあればエラー（`score_one` の `NO_ELIGIBLE_QC` も念のため残す） |
| 追加の規則（2026-12-08） | ・`raw` そのものが対応表でなければ、path `（ファイル全体）` の1件だけで `ConfigError` にし、その先は確かめない（YAML が空なら `None` になるため。D-57）<br/>・名前が決まっている項目に知らない名前があればエラー。名前が決まっているのは、最上位の `config_version`・`judge_output_format`・`normalization`・`defaults`・`products`、`defaults` の下の `eligible`・`weights`、`products.<id>` の下の `eligible`・`weights`。プロダクト名・QC ID・ラベルは対象にしない（D-55）<br/>・QC ID・ラベル・プロダクト名のキーは文字列だけを受け付ける。文字列でないキーは誤りとして記録し、そのキーは QC の一覧にもマッピングにも入れない。例外は `judge_output_format` が `five_level` のときの `normalization` の整数キー 1〜5 で、文字列にそろえる。そろえて `5` と `"5"` のようにぶつかるラベルがあればエラー（D-56）<br/>・返す型の `Mapping` の項目は書き換えられない形にする（3-3。D-58） |
| エラー | 規則に1つでも反したら `ConfigError`。反したものを全部 `problems` に入れてから投げる（文言は 3-15） |

### `validate_detection_config`

```python
def validate_detection_config(raw: Mapping[str, Any]) -> DetectionConfig
```

| | |
|---|---|
| 役割 | 異常検知 Config を検証し、`DetectionConfig` にする |
| 規則 | ・`raw` そのものが対応表でなければ、path `（ファイル全体）` の1件だけで `ConfigError`（D-57）<br/>・上の10項目のほかの名前があればエラー（D-55）<br/>・`floor` が 0.0〜4.0<br/>・`gradual_threshold` / `sudden_threshold` / `degrade_threshold` が 0 以下<br/>・`hard_gate_rate_threshold` が 0〜1<br/>・閾値はすべて **小数第2位まで**（D-24）<br/>・日数・年数は整数で、`window_days` 1〜90、`benchmark_report_days` 1〜365、`pool_retention_days` 1〜365、`retention_years` 1〜10（日付の計算が桁あふれしないように、業務の意味で上限を決める。D-59）<br/>・`timezone` は `Asia/Tokyo` だけ（基準日の計算が JST 固定のため）<br/>・必須のキーが無ければエラー<br/>・数値の受け付け方は変換ステップ Config と同じ: 閾値は整数も受け付けて float にし（`3` → 3.0）、`true` / `false` と、YAML で float になる有限でない数（`.nan`・`.inf`・`-.inf`）は数として受け付けない（日数・年数でも。D-47）。1つの値には1件だけ、数か → 範囲 → 小数の桁数（日数・年数は整数か） の順で確かめる（D-25 U2・U3） |
| エラー | `ConfigError` |

---

## 3-5. 変換ステップ（`core/conversion.py`）

モデル図の「変換アダプタ」Step1〜3。① と ②③ は独立していて、総合品質スコア化で合流する。その前に、プロダクト用の Config を合わせる。

### `resolve_product_config`

```python
def resolve_product_config(config: ScoringConfig, product_id: str) -> ProductScoringConfig
```

| | |
|---|---|
| 役割 | 既定値に、そのプロダクトの上書き（あれば）を重ねる（D-14） |
| 規則 | ・上書きの無いプロダクトは既定値そのまま<br/>・上書きは QC 単位（上書きに書いてない QC は既定値）<br/>・正規化マッピングと `config_version` は全プロダクト共通 |
| エラー | なし（検証済みの `ScoringConfig` だけを受け取るため） |
| 例 | 既定 `QC-03 重み 1.0`、`products.product_a.weights.QC-03: 2.0` → product_a は 2.0、product_b は 1.0 |

### `normalize`（①）

```python
def normalize(raw: RawJudgeResult, config: ProductScoringConfig) -> Mapping[str, float | None] | ScoringError
```

| | |
|---|---|
| 役割 | Judge 生評価のラベルを 0.0〜4.0 のスコアにする |
| 規則 | ・算出対象かどうかは見ない（それは `score_one` の仕事）<br/>・確かめる順番: 形式 → 未定義の QC → ラベル。最初に見つかった誤り1つを返す<br/>・QC は ID の昇順に確かめる（どの誤りを返すかを決まった形にする）<br/>・**生評価に無い QC（キーが無い、または値が null）はエラーにせず、スコアを `None` にする**。Judge が QC を出さなくなっても（プロダクトが QC を外した場合など）ここでは止めない<br/>・ラベルは `None` かどうかを先に見てから、`str(label)` にしてマッピングを引く（`5` も `"5"` も同じ。`str(None)` は `"None"` になるため順番が大事）。前後の空白は取り除かない（`"OK "` は `UNKNOWN_LABEL`: D-61）<br/>・成功なら **Config の全 QC の分** を返す（QC 名を残し、評価の無い QC は `None`） |
| エラー | `FORMAT_MISMATCH`（`output_format` が Config と違う）／ `UNKNOWN_QC`（Config に無い QC がある。**値が null でもキーがあれば対象**: D-24）／ `UNKNOWN_LABEL`（マッピングに無いラベル）。`detail` の文言は 3-15 |
| 例 | 三値・Config の QC が QC-01〜03 で、生評価が `{"QC-01": "OK", "QC-02": "warning"}` → `{"QC-01": 4.0, "QC-02": 2.0, "QC-03": None}` |

### `decide_eligibility`（②）／ `decide_weights`（③）

```python
def decide_eligibility(config: ProductScoringConfig) -> Mapping[str, bool]
def decide_weights(config: ProductScoringConfig) -> Mapping[str, float]
```

| | |
|---|---|
| 役割 | 全 QC の算出対象フラグ・重みを返す |
| 規則 | プロダクト用 Config から取り出すだけ。モデル図の Step を、コード上でも1つずつ見えるようにするために関数にしておく。返す対応表は書き換えられない（`MappingProxyType`。`normalize` の返り値も同じ: D-60） |
| エラー | なし |

---

## 3-6. 総合品質スコア化（`core/scoring.py`）

### `score_one`（1件スコア化）の中の流れ

```mermaid
flowchart TD
    in(["RawJudgeResult ＋ ProductScoringConfig"]) --> n["normalize ①"]
    n -->|ScoringError| e1(["ScoringError を返す<br/>形式・未定義の QC・ラベル"])
    n -->|"QCごとのスコア<br/>（無い QC は None）"| el["decide_eligibility ②<br/>decide_weights ③"]
    el --> z{"算出対象の QC が<br/>1つでもある？"}
    z -->|いいえ| e2(["NO_ELIGIBLE_QC"])
    z -->|はい| m{"算出対象の QC の<br/>スコアが全部ある？<br/>（None が無い？）"}
    m -->|いいえ| e3(["MISSING_QC"])
    m -->|はい| t["compute_total_score"]
    t --> hg{"is_hard_gate ④<br/>算出対象に 0.0 がある？"}
    hg -->|はい| zero["調整後 0.0 ・ フラット 0.0<br/>止める前の値は None"]
    hg -->|いいえ| p["penalty_score ⑤ を2回<br/>Config の重み → adjusted_unclamped<br/>全部 1.0 → flat_unclamped"]
    p --> clamp["0.0 で下限を止める"]
    zero & clamp --> ok(["ScoredJudgement を返す"])

    classDef err fill:#fee2e2,stroke:#dc2626,color:#1f2937
    classDef ok fill:#dcfce7,stroke:#16a34a,color:#1f2937
    class e1,e2,e3 err
    class ok ok
```

### `is_hard_gate`（④）

```python
def is_hard_gate(scores: Mapping[str, float], eligible: Mapping[str, bool]) -> bool
```

| | |
|---|---|
| 役割 | 算出対象の QC に 0.0 があるか |
| 規則 | 算出対象外の QC が 0.0 でも即0点にしない。0.0 との比較は P6 の丸めをしてから行う |
| エラー | なし。前提「算出対象の QC が1つ以上あり、そのスコアがすべてある」は呼び出し元の `score_one` が保証する（`NO_ELIGIBLE_QC`・`MISSING_QC`）。「スコア・重みが有限の数」は Config の検証が保証する（D-47）。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（D-48） |

### `penalty_score`（⑤）

```python
def penalty_score(
    scores: Mapping[str, float], eligible: Mapping[str, bool], weights: Mapping[str, float]
) -> float
```

| | |
|---|---|
| 役割 | `4.0 - 0.5 × Σ{重み × (4.0 - スコア)^2}` を算出対象の QC だけで計算する |
| 規則 | ・下限で止めない（負の値も返す）。上限は式の形から 4.0<br/>・スコア・重みを `Decimal(str(値))` にしてから計算し、最後に float に戻す。float のまま計算すると、10進でちょうど 2.555 になる値が `2.5549999999999997` になり、P6 の丸めで 2.55 になるため（D-62） |
| エラー | なし（前提は `is_hard_gate` と同じ。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（D-48）） |
| 例 | 重み 1.0 で 1軸 2.0 → `4.0 - 0.5 × 4 = 2.0`／2軸 1.0 → `4.0 - 0.5 × 18 = -5.0` |

### `compute_total_score`

```python
def compute_total_score(
    scores: Mapping[str, float], eligible: Mapping[str, bool], weights: Mapping[str, float]
) -> ScoreResult
```

| | |
|---|---|
| 役割 | 即0点の判定と減点合算をまとめ、調整後スコアとフラットスコアを出す |
| 規則 | ・即0点 → 調整後・フラットとも 0.0、`*_unclamped` は `None`<br/>・それ以外 → `penalty_score` を Config の重みで1回、全部 1.0 で1回呼び、それぞれ `max(0.0, 値)` にする<br/>・フラットスコア専用の関数は作らない（式を1か所にする） |
| エラー | なし（前提は `is_hard_gate` と同じ。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（D-48）） |

境界値（全 QC 算出対象・重み 1.0）:

| QCスコア | ハードゲート | 止める前 | `adjusted_score` |
|---|---|---|---|
| 1軸 2.0、他 4.0 | false | 2.0 | 2.0 |
| 2軸 2.0、他 4.0 | false | 0.0 | 0.0 |
| 3軸 3.0、他 4.0 | false | 2.5 | 2.5 |
| 2軸 1.0、他 4.0 | false | −5.0 | 0.0 |
| 1軸 0.0 | true | None | 0.0 |
| 算出対象外の1軸だけ 0.0、他 4.0 | false | 4.0 | 4.0 |

### `score_one`

```python
def score_one(raw: RawJudgeResult, config: ProductScoringConfig) -> ScoreOutcome
```

| | |
|---|---|
| 役割 | 変換ステップ → 総合品質スコア化を順に呼ぶ。取り込み・`config_change`・`judge_change` の3か所が同じ入口を使う |
| 規則 | ・`raw.product_id` と `config.product_id` が違えば `CoreInputError(PRODUCT_MISMATCH)`（P5）<br/>・算出対象の QC が1つも無ければ `NO_ELIGIBLE_QC`<br/>・算出対象の QC のスコアが `None`（生評価に無い）なら `MISSING_QC`（QC ID の昇順で最初の1つ）。説明文には「Judge の出力が欠けたか、プロダクトが QC を外したのに上書き設定が算出対象のままか」を確認するよう書く<br/>・算出対象外の QC が `None` なのはエラーにしない（スコアに使わないため）<br/>・`qc_scores`・`qc_eligible` とも全 QC の分を入れる（`qc_scores` は `None` を含みうる） |
| エラー（値で返す） | `normalize` のエラー3種、`NO_ELIGIBLE_QC`、`MISSING_QC` |

> **プロダクトが QC を外すとき**: Judge 側は何も変えなくてよい（外した QC を出さなくなるだけ）。こちらは QC を消さず、そのプロダクトの上書きでその QC を `false` にする。上書きを直す前の評価は `MISSING_QC` になるので、外す日に合わせて Config の版を上げる（3-14 の N2）。

---

## 3-7. 日次集計（`core/aggregation.py`）

### 集計の窓

基準日（JST の昨日）を 11/26 とした例。基準日〜13日前の **14日分** を使う（D-1・D-2）。

```mermaid
gantt
    title 集計の窓（基準日 = 11/26 の例）
    dateFormat YYYY-MM-DD
    axisFormat %m/%d
    section [A] 昨日
    基準日の1日          :a, 2026-11-26, 1d
    section [B] 昨日を含む7日
    基準日〜6日前        :b, 2026-11-20, 7d
    section [C] 一昨日までの7日
    1日前〜7日前         :c, 2026-11-19, 7d
    section [D] 前週の7日
    7日前〜13日前        :d, 2026-11-13, 7d
    section レポートの日別推移
    直近14日             :t, 2026-11-13, 14d
```

### 集計の前提

集計の関数は、次のことを確かめずに前提とする（D-48 と同じく、保証する場所で確かめる）。

| 前提 | 保証する場所 |
|---|---|
| 人間評価の `rating` は `thumbs_up` か `thumbs_down` のどちらか | 人間評価の契約スキーマ（取り込みの前に検証される）。人間bad率の分母はこの2つの合計なので、ほかの値が来ると率が下がる |
| 同じ評価（`trace_id`）が二重に渡されない | 取り込みの冪等性と、2件目を `DUPLICATE_EVALUATION` として保存しないこと（D-37）。集計は評価の重複を除かない |
| 1日に読む件数はプロトタイプの規模（1プロダクト1日500件 × 10プロダクトほど） | 運用の想定。`aggregate_daily` は日ごとに全件をなめる（2 × `window_days` 回）。件数が大きく増えたら、日付で1回だけ振り分ける形に変える |

### `discover_products`

```python
def discover_products(records: Sequence[EvaluationWithFeedback]) -> tuple[str, ...]
```

| | |
|---|---|
| 役割 | データに含まれる `product_id` を重複なく返す（プロダクトの一覧を設定に持たない: D-14） |
| 並び順 | 文字列の昇順 |
| エラー | なし（受け付けない入力が無い。0件なら空を返す） |

### `daily_stats`

```python
def daily_stats(records: Sequence[EvaluationWithFeedback], day: date) -> DayStats
```

| | |
|---|---|
| 役割 | 1日分（評価の `target_date_jst == day`）を数える |
| 規則 | ・有効件数 = 保存されている評価の件数（スコア化エラーの件は保存されないので入らない）<br/>・`score_sum` は調整後スコアの合計<br/>・QCごとの合計・件数は、その QC が算出対象で、スコアが `None` でない評価だけで数える（即0点の評価も含める。どの軸が 0.0 だったかを見せるため）<br/>・人間評価は **人間評価の日付**（`FeedbackRecord.target_date_jst == day`）で数える。同じ `message_id` に評価が複数あると同じ人間評価が何度も出てくるので、`idempotency_key` で重複を除いてから数える<br/>・同じ回答（`product_id` と `message_id` が同じ）に人間評価が複数あれば付け直しとみなし、最初の日（人間評価の日付が最も早い日）のうち `timestamp_utc` が最も新しい1件だけを数える（日時が同じなら `idempotency_key` の昇順で後ろのもの）。日をまたいだ付け直しは数えない（D-64）<br/>・`human_bad_rate` = thumbs_down ÷（thumbs_up + thumbs_down）。0件なら `None`（D-8）<br/>・人間評価は、渡された評価に結合されたものだけを数える。読む期間より前の評価に、期間内に付いた人間評価は数えない（まれなので受け入れる: D-24）<br/>・`config_versions` は、その日の評価の `config_version` を重複を除いて昇順に並べる（評価が0件なら空。R8）<br/>・プロダクトが混ざっていたら `CoreInputError(MIXED_PRODUCTS)`（P8）<br/>・合計（`score_sum`・QCごとの合計）は `Decimal(str(値))` で足してから float に戻す。日次スコア・QCごとの平均は、`Decimal(str(合計))` を件数で割ってから float に戻す（float で足して割ると、10進でちょうど .xx5 の平均がずれて丸めが変わるため: D-54） |

### `window_stats`

```python
def window_stats(days: Sequence[DayStats], start: date, end: date) -> WindowStats
```

| | |
|---|---|
| 役割 | 期間（両端を含む）の合計と件数を足し、移動平均を出す |
| 規則 | 平均は **合計 ÷ 件数**（日ごとの平均の平均ではない）。合計は `Decimal(str(値))` で足し、平均は `Decimal` のまま割ってから float に戻す（D-54）。件数0なら `None` |
| エラー | なし。前提「`start` ≤ `end`」は、呼び出し元の `aggregate_daily` が検証済みの `window_days`（1 以上）から窓を作るので保証される。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（D-48） |

### `aggregate_daily`

```python
def aggregate_daily(
    records: Sequence[EvaluationWithFeedback], product_id: str, base_date: date, window_days: int
) -> DailyAggregate
```

| | |
|---|---|
| 役割 | [A][B][C][D] と、レポート用の直近14日の日別集計を作る |
| 規則 | ・[A] = 基準日、[B] = 基準日〜(window−1)日前、[C] = 1日前〜window日前、[D] = window日前〜(2×window−1)日前<br/>・`days` は 2×window 日分（window=7 なら14日）。データの無い日も件数0の `DayStats` として入れる<br/>・窓の外の評価は無視する（main が15日分を渡しても問題ない）<br/>・`DailyAggregate.product_id` は引数の `product_id`。評価が0件でも決まる（すべて件数0の集計を返し、検知はスキップになる: D-66）<br/>・プロダクトが混ざっていたら `CoreInputError(MIXED_PRODUCTS)`（P8）。1つだけでも引数の `product_id` と違えば `CoreInputError(PRODUCT_MISMATCH)`（混在を先に確かめる: D-66） |

---

## 3-8. 劣化検知（`core/detection.py`）

4つの基準は独立に判定し、同時に発火してよい。

| 関数 | 値 | 発火の条件 | スキップの条件 |
|---|---|---|---|
| `check_below_floor`（①） | [B] の平均 | 値 **<** `floor`（3.2） | [B] の件数0 |
| `check_gradual_decline`（②） | [B] − [D] | 値 **≤** `gradual_threshold`（−0.3） | [B] か [D] の件数0 |
| `check_sudden_drop`（③） | [A] の日次スコア − [C] | 値 **≤** `sudden_threshold`（−0.3） | [A] か [C] の件数0 |
| `check_hard_gate_spike`（④） | [A] の即0点率 | 値 **>** `hard_gate_rate_threshold`（0.03） | [A] の件数0 |

```python
def check_below_floor(agg: DailyAggregate, cfg: DetectionConfig) -> CriterionResult
# check_gradual_decline / check_sudden_drop / check_hard_gate_spike も同じ形

def detect(agg: DailyAggregate, cfg: DetectionConfig) -> DetectionResult
```

```mermaid
flowchart LR
    agg["DailyAggregate"] --> c1["① check_below_floor"] & c2["② check_gradual_decline"] & c3["③ check_sudden_drop"] & c4["④ check_hard_gate_spike"]
    c1 & c2 & c3 & c4 --> s{"それぞれ"}
    s -->|件数0| sk["SKIPPED<br/>値は None"]
    s -->|条件を満たす| f["FIRED<br/>→ Alert を作る"]
    s -->|満たさない| nf["NOT_FIRED"]

    classDef fired fill:#fee2e2,stroke:#dc2626,color:#1f2937
    classDef skip fill:#f3f4f6,stroke:#9ca3af,color:#1f2937
    class f fired
    class sk skip
```

| | |
|---|---|
| `detect` の規則 | ・①〜④を必ず全部呼び、`criteria` に①〜④の順で4つ入れる（スキップも結果として残す）<br/>・`FIRED` のものだけ `Alert(kind, target_date=base_date, value, threshold, product_id, message)` にする<br/>・比較は P6 の丸めをしてから。①〜③は **合計と件数から `Decimal` のまま** 平均（③の [A] は日次スコア）を出し、②③はその差を取って、丸めてから `Decimal(str(閾値))` と比べる（`WindowStats.average` などの float の平均や `diff_for_compare` を経由しない: D-32・D-67）（④は **件数から `Decimal` で** 百分率を出して丸め、`3.00` と比べる。`Decimal(即0点件数) × 100 ÷ Decimal(有効件数)`。小数の率に 100 を掛けない: D-24）。`value` は丸めずに持つ<br/>・実際に比べた2つの値を `compared_value`（丸めた平均・差・百分率）と `compared_threshold`（`Decimal(str(閾値))` を丸めたもの。④は百分率にしてから丸める）に持つ。スキップなら `compared_value` は `None`、`compared_threshold` は持つ（レポートが判定と同じ値を出すため: D-72）<br/>・最小件数による判定スキップは設けない（D-5） |
| エラー（`check_*` ×4・`detect`） | なし。入力は `aggregate_daily` の出力と検証済みの異常検知 Config だけ（閾値が有限の数であることは D-47）。窓が空のときは誤りではなく `SKIPPED`。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（D-48） |
| 例 | [B] 平均 3.15・[D] 平均 3.50・[A] 0件 → ① FIRED、② FIRED（−0.35）、③④ SKIPPED |

---

## 3-9. ベンチマーク検証（`core/benchmark.py`）

### `compare_with_baseline`

```python
def compare_with_baseline(
    entry: BenchmarkPoolEntry, scored: ScoredJudgement, ctx: RunContext
) -> BenchmarkRunResult
```

| | |
|---|---|
| 役割 | テストセットの1件の基準スコアと、新しいスコアを並べる。差分は2つ持つ: **`diff` = 調整後スコアの差**（新 − 基準。デグレ判定に使う）、**`flat_diff` = フラットスコアの差**（重みの影響かマッピングの影響かを切り分けるために記録する）（D-30） |
| 規則 | ・`entry.trace_id` と `scored.trace_id` が違えば `CoreInputError(TRACE_ID_MISMATCH)`<br/>・`entry.product_id` と `scored.product_id` が違えば `CoreInputError(PRODUCT_MISMATCH)`。`product_id` は `entry`（テストセット）から取る（F6・D-51）<br/>・確かめる順は `trace_id` → `product_id` → `kind` と Judge の版（最初に見つかった1つを投げる）<br/>・`base_adjusted_score` / `base_flat_score` は `entry` の基準スコア、`new_adjusted_score` / `new_flat_score` は `scored.result` の調整後・フラットスコア<br/>・`ctx.kind` が `config_change` なのに Judge のモデル・プロンプト版が入っていれば `CoreInputError(KIND_CONTEXT_MISMATCH)`（D-24）<br/>・`ctx.kind` が `judge_change` なのに Judge のモデル・プロンプト版のどちらかが無ければ `CoreInputError(KIND_CONTEXT_MISMATCH)`（どの Judge で評価したかが記録に残らないため: D-71）<br/>・`diff` / `flat_diff` は `diff_for_compare(新, 基準)` で取る（float で引かない。D-32）<br/>・`base_config_version` は `entry.config_version`（`judge_change` では main が基準スコアを今の Config で計算し直した entry を渡すので、今の版になる: D-42）、`new_config_version` は `scored.config_version`<br/>・Judge のモデル・プロンプト版は `judge_change` のときだけ入れる |

### `is_degraded`

```python
def is_degraded(diff: float, threshold: float) -> bool
```

| | |
|---|---|
| 役割 | 1件・1回分の差分がデグレか |
| 規則 | 判定は **調整後スコアの差 `diff`** で行う（`flat_diff` は判定に使わない。D-30）。`round_for_compare(diff) <= threshold`（−0.3）。テストセットの「ちょうど −0.3」の件は **デグレ**、「−0.29」の件は **デグレでない**（D-12 の偽陽性・偽陰性の境界ケース） |
| エラー | なし。`diff` は `diff_for_compare` の出力、`threshold` は検証済みの `degrade_threshold`（正なら Config エラー）。前提が守られない入力は呼び出し側の誤りで、挙動は決めない（D-48） |

### `summarize_runs`

```python
def summarize_runs(
    results: Sequence[BenchmarkRunResult], threshold: float
) -> tuple[BenchmarkSummary, ...]
```

| | |
|---|---|
| 役割 | 回帰結果を **`run_id` × `product_id`** ごとにまとめる（main が実行直後に1回分を渡しても、レポート用に90日分を渡しても、同じ実行・同じプロダクトなら同じ判定になる。プロダクトを混ぜない: D-14・D-33） |
| 規則 | ・`mean_diff` = 差分（調整後）の平均。差分を `Decimal(str(値))` で足し、`Decimal` のまま件数で割って、**`Decimal` のまま** 持つ（`mean_flat_diff` も同じ: D-54・D-72）。丸める前の値を持つ。まとめは1件以上の結果から作るので、件数0は無い<br/>・`mean_flat_diff` = フラットの差分の平均。判定には使わない（D-40）<br/>・`degraded_count` = `is_degraded` が true の件数<br/>・`run_degraded` = `mean_diff` を `round_decimal_for_compare` で丸め、`Decimal(str(threshold))` 以下なら true（D-7・D-67・D-68）。レポートも同じ `mean_diff` を同じ関数で丸めて出すので、見える値と判定がずれない（D-72）<br/>・`base_config_versions` は出てきた版を重複なく昇順で<br/>・`new_judge_model_id`・`new_judge_prompt_version` は回帰結果の値（1つの実行でそろっていることは下で確かめる。`config_change` では `None`: D-73）<br/>・1つの `run_id` の中で `kind`・`new_config_version`・実行日時・Judge の版のどれかが混ざっていたら `CoreInputError(MIXED_RUN)`（D-24・D-70）<br/>・`executed_at_utc` はそろっていることを確かめたうえで、その値を持つ |
| 並び順 | 実行日時の新しい順、同じなら `run_id` の昇順、その中で `product_id` の昇順 |
| 注意 | スコア化エラーの件数・本文切れでスキップした件数は回帰結果に保存されないので、ここでは数えない（実行直後に main がコンソールに出す） |

---

## 3-10. キャリブレーション（`core/calibration.py`）

### `build_thumbs_down_rows`

```python
def build_thumbs_down_rows(
    records: Sequence[EvaluationWithFeedback], start: date, end: date
) -> tuple[ThumbsDownRow, ...]
```

| | |
|---|---|
| 役割 | 人が thumbs_down を付けた評価を、Judge がどう採点したかと並べる（原因の切り分け「スコア高い × 人間評価は低い」用: D-15） |
| 規則 | ・評価の日付が期間内で、選んだ人間評価が thumbs_down の評価を対象にする<br/>・人間評価は、`daily_stats` と同じ規則（同じ回答への付け直しは最初の日の最新の1件だけ: D-64）で選んだものだけを見る。選ぶときは `records` の人間評価すべて（期間の外の評価に付いたものも）を見る（`aggregation.select_feedbacks` を使う）<br/>・1つの評価に付く人間評価は同じ回答への付け直しなので、残る thumbs_down は多くて1件。`comments` は0〜1個になる（D-90）<br/>・同じ人間評価が重なって入っていても1件と数える（重複は `idempotency_key` で除く）<br/>・コメントが無い（`None`）thumbs_down は `comments` に入れない（空文字・空白だけのもの（`str.strip()` で空になるもの）も入れない: D-91）。評価そのものは一覧に載せる（D-23）。コメントは書き換えず、そのまま入れる<br/>・`shared_feedback_rows` は、その行の thumbs_down（`idempotency_key`）が付いている、一覧の中の行数。1つの `message_id` に評価が複数あると同じ 👎 が何行にも並ぶので、件数を見誤らないよう各行に出す。ふつうは 1（D-37）<br/>・前提が崩れて1つの行に thumbs_down が複数残ったときも結果が入力の順で変わらないよう、`comments` は人間評価の日時の古い順（D-24）→ `idempotency_key` の昇順（D-25 R4）に並べ、`shared_feedback_rows` はそのうち最大の行数を出す（D-90）<br/>・プロダクトが混ざっていたら `CoreInputError(MIXED_PRODUCTS)`（P8）<br/>・各行の `product_id` は評価の `product_id`（レポート生成が、ほかの入力と同じプロダクトかを確かめるため: D-74）<br/>・判定（「高い」の閾値）はしない |
| エラー | `CoreInputError(MIXED_PRODUCTS)`（P8）だけ。人間評価が評価と同じ `product_id`・`message_id` で結び付いていることは `FeedbackRepository.list_evaluations_with_feedback`（F5）が保証し、ここでは確かめない。結び付いていない入力は呼び出し側の誤りで、挙動は決めない（P9・D-89） |
| 並び順 | 調整後スコアの高い順 → 止める前の値の高い順（`None` は最後）→ `trace_id` の昇順。Judge が高く付けたのに人が悪いとしたものが上に来る |

---

## 3-11. レポート生成（`core/report.py`）

### `build_daily_report`

```python
def build_daily_report(inp: DailyReportInput) -> Report
```

| | |
|---|---|
| 役割 | 1プロダクト・1日分のレポートの中身を組み立てる。Markdown・CSV などの形式は知らない（`ReportWriter` の仕事）。レポートの雛形はまだ決まっていないので、コアは下の4つの表を **全部・全行** 出し、どれをどの形で載せるかは表示側（`ReportWriter`）が選ぶ（行数の上限も設けない: D-76） |
| 規則 | ・入力がすべて同じプロダクト・同じ基準日のものかを確かめる（呼び出し側は保証しない: D-74）。順に (1) `product_id`: 集計 → 検知結果 → アラート履歴 → thumbs_down → 回帰結果 の順に `inp.product_id` と比べ、最初に違ったものを `CoreInputError(PRODUCT_MISMATCH)`、(2) 基準日: 集計 → 検知結果 の `base_date` を `inp.base_date` と比べ、違えば `CoreInputError(BASE_DATE_MISMATCH)`、(3) 期間: アラート履歴・thumbs_down の日付が日別推移の期間（基準日 − (2×`window_days` − 1) 日 〜 基準日）の中か、回帰結果の実行日（`executed_at_utc` の JST の日付）が回帰の期間（基準日 − (`benchmark_report_days` − 1) 日 〜 基準日）の中かを、アラート履歴 → thumbs_down → 回帰結果 の順に確かめ、外なら `CoreInputError(OUT_OF_WINDOW)`。どれも入力の並びで最初に見つかった1つを投げる（文言は 3-15）<br/>・下の表の4つの表を、この順で入れる。`Report.alerts` は `detection.alerts`。`summary` には、発火した基準の数・[A] の件数・人間評価の件数を1行ずつ書く<br/>・表に入れる数（スコア・平均・差・閾値・率）は、**判定で比べたのと同じ `Decimal`** を小数第2位に丸めた値にする（float に戻さない）。`criteria` は `CriterionResult.compared_value`・`compared_threshold` をそのまま、`benchmark_runs` の平均差分は `BenchmarkSummary.mean_diff`・`mean_flat_diff` を `round_decimal_for_compare` で丸めた値（`run_degraded` と同じ丸め）、`daily_trend` の平均は合計と件数から `Decimal` のまま割って丸めた値、`thumbs_down` のスコアは `Decimal(str(値))` を丸めた値。小数第1位に丸め直さない。率（即0点率・人間bad率、④の値と閾値）は **百分率** にしてから丸める。率は件数から `Decimal` で出し、小数の率に 100 を掛けない（④の判定と同じ: P6・D-24）。件数・日付・文字列はそのまま、`None` は `None`（D-53・D-72）<br/>・表の行は書き換えられない `Mapping`（`MappingProxyType`）にする（P2・D-77）<br/>・表の title に書く日数は Config から出す（日別推移は 2×`window_days`、回帰は `benchmark_report_days`: D-75） |

| 表（`ReportTable.name`） | 行 | 列 | 原因の切り分けで使う場面 |
|---|---|---|---|
| `criteria` | 基準①〜④ | 基準・判定（発火 / 発火しない / スキップ）・値・閾値 | — |
| `daily_trend` | 直近 2×`window_days` 日（既定14日。古い順） | 日付・日次スコア・有効件数・即0点率・人間bad率・人間評価の件数・QCごとの平均スコア・Config の版（`DayStats.config_versions` を「、」でつなぐ。評価のある直近の前の日（表の中で `config_versions` が空でない日。0件の日は飛ばす）と `config_versions` が違う日には「版の境目」と書く。0件の日と、表の中に評価のある前の日が無い日（先頭の行、先頭から0件の日が続いた後の最初の日）には書かない（D-49）。移動平均の窓が境目をまたぐと新旧のスコアが混ざり②③が誤発火しうるので、人が判断できるように出す。判定は止めない: R8・D-38）・その日に発火したアラート（`alert_history` から。`AlertKind` の値で書き、複数あれば①〜④の順に「、」でつなぐ。例: `below_floor、sudden_drop`: D-24・D-25 R3） | 「スコアと人間評価が一緒に動いているか」「アラート多発 × 人間評価は変化なし」 |
| `thumbs_down` | `build_thumbs_down_rows` の結果 | 日付・trace_id・調整後スコア・止める前の値・即0点・QCごとのスコアと判定理由・コメント・**同じ人間評価が付いた行数**（1つの `message_id` に評価が複数あるとき、同じ 👎 が何行に並んでいるか。D-37） | 「スコア高い × 人間評価は低い」 |
| `benchmark_runs` | `summarize_runs`（直近 `benchmark_report_days` 日。既定90日） | 実行日時・run_id・種類（kind）・基準の版 → 新しい版・Judge の版（`judge_change` の行だけ「モデル / プロンプト版」。`config_change` の行は空: D-73）・件数・**平均差分（調整後・判定に使う）**・**フラットの平均差分（参考）**・デグレ件数・デグレか・注記 | 判定は調整後の差で行うので、列名で判定に使う方と参考を分ける。**この2つの列見出しは固定の文言とし、単体テストで確かめる**（ほかの列見出しは見せ方なので固定しない: D-50）。フラットの平均差分は、フラットスコアに影響しないはずの変更（重みだけの変更など）で実際に 0 になっているかを確かめるために見せる（D-40）。`judge_change` の行の「注記」列に「架空の Judge による経路確認で、値に意味はない」と書く（D-17・D-24）。`config_change` の行の注記は空 |

### `ReportWriter`（アダプタ）が守ること

コアの `Report` を Markdown・CSV などに書くのはアダプタ（モックは `MarkdownCsvReportWriter`）。コアは表の中身を作るだけで、書き出す形式に合わせた対策はしない。次をアダプタで守り、アダプタのテストで確かめる。

| 守ること | 規則 |
|---|---|
| セルを式として実行させない（D-78） | CSV では、文字列のセル・列見出しが `=`・`+`・`-`・`@`・タブ・CR で始まるとき、先頭に `'` を付ける。数（`Decimal`・`int`・`float`）は付けずに数として書く（`-0.30` はそのまま）。Markdown では `\|` を `\\|` に、改行（`\r\n`・`\n`・`\r`）を空白1つにする |
| ファイル名に安全でない文字を使わない（D-79・D-94） | ファイル名に使う `product_id` は契約の形（`[a-z0-9][a-z0-9._-]{0,127}`。英小文字か数字で始まり、英小文字・数字・`.`・`_`・`-` の128文字まで）だけ（D-94。コードは英数字・`_`・`-` のままで、直すのはこれから）、表の名前は英数字・`_` だけ。文字列の全体で確かめ、外れたら1つも書かずに `ValueError`。書き換え・置き換えはしない（別のプロダクトと同じファイル名になりうるため）。`product_id` が `None` のときはファイル名に入れない |
| 数を判定と同じ桁で書く（D-53・D-72・D-80） | Markdown と CSV で同じ文字列にする。`Decimal` は小数第2位まで（`3.5` → `3.50`。`round_decimal_for_compare` を通し、`-0.00` にしない）、`int` はそのまま、`float` は `round_for_compare` で丸めて小数第2位まで、真偽は `true`・`false`、日時は `isoformat()`、日付は `YYYY-MM-DD`、`None` は空 |

---

## 3-12. その他（`core/idempotency.py`・`core/timeutil.py`・`core/retention.py`・`core/rounding.py`）

| 関数 | シグネチャ | 規則 | 状態 |
|---|---|---|---|
| `compute_idempotency_key` | `(event_type: str, payload: Mapping[str, Any]) -> str` | キーは `{event_type}#{trace_id}#{UTC に正規化した timestamp}`（ADR S2）。timestamp は RFC 3339 の date-time として読み、UTC の `Z` 付きにそろえ、小数秒は全桁を残す（末尾の 0 は落とす: D-86）。ID の形は確かめない（契約スキーマの検証が受け持つ: D-94）。キーに入れる ID は `%` → `%25`、`#` → `%23`、`/` → `%2F` の順で置き換える（区切りの `#`・`/` が値に入っても、別のイベントが同じキーにならないため。英数字・`_`・`-`・`.` の ID は変わらない: D-94。D-87 を変更）。`feedback` で `trace_id` が無い（null）ときは、捨てずに **`feedback#{product_id}/{message_id}#{UTC に正規化した timestamp}`** を使う（ADR 0001 6章・8章の暫定。本番の形は U11 で確認する。D-29）。それでも必要な項目が無ければ `IdempotencyKeyError`。キーを作れないイベントは、`EventSource` の実装が `RejectedEvent` にして `rejected()` で返す（F1・D-28） | 🟧 実装済み（D-94 の置き換えはこれから） |
| `target_date_jst` | `(dt: datetime) -> date` | UTC の日時を JST の日付（基準日の判定に使う）にする。`datetime` でなければ `CoreInputError(NOT_A_DATE)`、タイムゾーンの無い日時（`utcoffset()` が `None`）は `ValueError`（文言は 3-15、D-25 R1・D-88） | 🟧 実装済み |
| `purge_cutoffs` | `(today: date, cfg: DetectionConfig) -> PurgeCutoffs` | 評価・人間評価・アラートは **`today − 366 × retention_years` 日**、テストセットは `today − pool_retention_days`（90日）。どちらも日数で数える。各リポジトリの `purge_before` は「この日より前」を消すので、前日（基準日）から数えて、評価・人間評価・アラートは 366 × `retention_years` 日分、テストセットは `pool_retention_days` 日分が残る。1年を 366 日で数えるのは、2/29 をまたいでも1年分を必ず残すため（閏日をまたがなければ1年と1日が残る: D-81）。`IngestLedger.purge_before` には `evaluations` の日付を渡し、台帳に記録した基準日で消す（F10・D-52）。`AlertRepository.purge_before` には `alerts` の日付を渡し、アラートが発火した日（`alerts`・`alert_runs` の `target_date_jst`。検知の基準日）で消す（F9・D-83）。エラー: `today` が `date` でなければ（時刻付きの `datetime` も）`CoreInputError(NOT_A_DATE)`（データを消す基準なので D-48 の例外にする: D-84）。日数・年数は検証済みなので確かめない（D-48） | 🟧 実装済み |
| `pool_since` | `(base_date: date, cfg: DetectionConfig) -> date` | 回帰の件を選ぶ起点（`sample_pool` の `since`）。`base_date − (pool_retention_days − 1)` で、基準日を含めて `pool_retention_days` 日分になる。`purge_cutoffs(基準日の翌日).benchmark_pool` と同じ日になる（D-46・D-82）。エラーはなし（`purge_cutoffs` と同じ: D-48） | 🟧 実装済み |
| `diff_for_compare` | `(new: float, base: float) -> float` | `Decimal(str(new)) - Decimal(str(base))` を float に戻す。閾値と比べる差（回帰の `diff` / `flat_diff`）は必ずこれで取ってから `round_for_compare` に渡す（P6・D-32）。エラーはなし（前提「有限の数」は `round_for_compare` と同じ: D-48） | 済 |
| `round_for_compare` | `(x: float) -> float` | `Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP)` を float に戻す。Python の `round()` は偶数丸めで、`2.675` が `2.67` になるなど四捨五入にならないため使わない。負の数は 0 から遠い側へ丸める（−0.295 → −0.30）。丸めた結果が 0 のときは `0.0` を返す（`−0.0` にしない。丸めた差はレポートにも出すので、`−0.004` が `-0.00` と表示されないようにする: PR #7 R1）。エラーはなし。前提「有限の数」は、スコアがマッピングの値からしか作られず、マッピング・閾値の `nan`・`inf` を Config の検証で弾く（D-47）ので保証される（D-48） | 済 |
| `round_decimal_for_compare` | `(x: Decimal) -> Decimal` | `round_for_compare` の `Decimal` 版。`Decimal` のまま出した平均や差を、float に戻さずに丸める（検知の①〜④・回帰の実行の判定: D-67・D-68）。結果が 0 なら符号を落とす | 🟧 実装済み |
| `decimal_mean` | `(total: float, count: int) -> Decimal` | `Decimal(str(total)) ÷ Decimal(count)` を `Decimal` のまま返す（丸めない）。検知の①〜③と、レポートの日別推移の平均が同じ式を使う（D-54・D-67・D-72）。前提 `count ≥ 1` は呼び出し側が件数0を先に見て保証する（D-48） | これから |
| `decimal_percent` | `(part: int, whole: int) -> Decimal` | `Decimal(part) × 100 ÷ Decimal(whole)` を `Decimal` のまま返す（丸めない）。小数の率に 100 を掛けない（D-24）。検知の④と、レポートの即0点率・人間bad率が同じ式を使う（D-72）。前提 `whole ≥ 1` は呼び出し側が保証する（D-48） | これから |

`diff_for_compare`・`round_for_compare`・`round_decimal_for_compare`・`decimal_mean`・`decimal_percent` は `core/rounding.py` に、`purge_cutoffs`・`pool_since` は `core/retention.py` に置く（`PurgeCutoffs` の型は `core/models.py`）。`PurgeCutoffs` は `evaluations` / `feedbacks` / `alerts` / `benchmark_pool` の4つの日付を持つ（`alert_runs` は `alerts` の日付で一緒に消す: D-44）。

---

## 3-13. 呼び出しフロー

ここでは「誰が・どの順で・どの関数を呼ぶか」を書く。🟣 cli が設定と時刻を決め、🟢 main（`usecases/`）がポートと純粋関数を交互に呼び、🟠 コアの関数はコアの関数だけを呼ぶ。

### 3-13-1. 全体図: どの main がどの関数を呼ぶか

```mermaid
flowchart LR
    subgraph CLI["🟣 cli（起動時に1回）"]
        v1["validate_scoring_config"]
        v2["validate_detection_config"]
        td["target_date_jst"]
    end
    subgraph ING["🟢 ingest"]
        i1["resolve_product_config"]
        i2["score_one"]
        i3["target_date_jst"]
    end
    subgraph DAY["🟢 daily"]
        d1["discover_products"]
        d2["aggregate_daily"]
        d3["detect"]
        d4["build_thumbs_down_rows"]
        d5["build_daily_report"]
    end
    subgraph BEN["🟢 benchmark"]
        b1["resolve_product_config"]
        b2["score_one"]
        b0["pool_since"]
        b3["compare_with_baseline"]
        b4["summarize_runs"]
    end
    subgraph PUR["🟢 purge"]
        p1["purge_cutoffs"]
    end
    CLI ==>|検証済み Config・基準日・run_id| ING & DAY & BEN & PUR

    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    class v1,v2,td,i1,i2,i3,d1,d2,d3,d4,d5,b0,b1,b2,b3,b4,p1 co
```

| コアの関数 | cli | ingest | daily | benchmark | purge |
|---|:-:|:-:|:-:|:-:|:-:|
| `validate_scoring_config` / `validate_detection_config` | ● | | | | |
| `target_date_jst` | ● 基準日 | ● 評価の日付 | | | |
| `resolve_product_config` | | ● | | ● 新 Config | |
| `score_one` | | ● | | ● | |
| `discover_products` / `aggregate_daily` / `detect` | | | ● | | |
| `build_thumbs_down_rows` / `build_daily_report` | | | ● | | |
| `pool_since` / `compare_with_baseline` / `summarize_runs` | | | | ● | |
| `purge_cutoffs` | | | | | ● |
| `compute_idempotency_key` | （⚪ `EventSource` の実装が呼ぶ: F1） | | | | |

### 3-13-2. cli: 起動時

```mermaid
flowchart TD
    y["Config YAML を読む<br/>（ファイル I/O は cli）"] --> v["🟠 validate_scoring_config<br/>🟠 validate_detection_config"]
    v -->|ConfigError| stop(["止める（1件も処理しない）"])
    v -->|検証済み| a["アダプタを作る"]
    a --> t["基準日 = 🟠 target_date_jst(現在時刻) の前日<br/>run_id・実行日時を決める（F7）"]
    t --> u["🟢 main を呼ぶ"]

    classDef err fill:#fee2e2,stroke:#dc2626,color:#1f2937
    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    class stop err
    class v co
```

* Config の不正は起動時に1回だけ見つけて止める（P5）。main とコアは検証済みの型だけを受け取る。
* 現在時刻・`run_id`（UUID）は純粋でないので cli が作って渡す（F7）。CLI 引数で基準日を渡したときはそれを使う（再実行用）。

### 3-13-3. ingest: 取り込み・スコア化

**前提: 本文（`llm_invocation`）は、取り込みの前に `ContentStore` に入っている**（D-27）。入れるのは既存基盤で、モックではスモーク・テストの準備処理が代わりに行う。ingest は本文を書かず、`ContentStore` を読むだけ（R4）。

```mermaid
flowchart LR
    p["本文を入れる<br/>（本番: 既存基盤 ／ モック: 準備処理）"] --> i["🟢 ingest<br/>生評価・人間評価を取り込み、<br/>スコアと基準日を確定"] --> d["🟢 daily"]
```

* 順番が逆になると、劣化の日を取り違える。基準日は回答日時で決まり（F2）、本文が無ければ Judge の評価日時で代える。スコアと基準日は取り込みのときに確定するので、後から本文を入れても直らない。
  * 例: 11/30 に回答し 12/1 に Judge が採点した件を、本文より先に取り込むと 12/1 の件として集計される。
* 本文が無く評価日時で代えた件は `missing_content` として数え、取り込みのまとめに出す。順番の間違いは仕組みでは防げないので、この件数で気づく。
* **D-98 で変更**: 取り込みは、3種が trace_id で結べるか・結んだ回答と `product_id`・`message_id` が同じか・同じ trace_id の2件目でないか・人間評価が回答と同じ日か、を確かめ、結べない行は落として理由を記録する（評価日時では代えない）。結ぶ相手は同じ実行の `llm_invocation` と `ContentStore`。下の流れ図は D-98 の前のもの。

```mermaid
sequenceDiagram
    autonumber
    participant M as 🟢 main ingest
    participant ES as 🔵 EventSource
    participant L as 🔵 IngestLedger
    participant CV as 🟠 conversion
    participant SC as 🟠 scoring
    participant CS as 🔵 ContentStore
    participant TU as 🟠 timeutil
    participant R as 🔵 Evaluation・Benchmark・Feedback Repository

    M->>ES: read()
    ES-->>M: 詰め替え済みのイベント（スキーマに合い、冪等性キーを作れたものだけ。F1）
    M->>ES: rejected()
    ES-->>M: 読めなかったイベント → 理由ごとに数える（D-28）
    loop 1件ずつ
        M->>L: is_ingested(key)
        alt 取り込み済み
            L-->>M: true → 数えて次へ
        else 人間評価（FeedbackRecord）
            M->>R: FeedbackRepository.save
            M->>L: mark_ingested(key, 人間評価の日付)（D-52）
        else Judge 生評価（RawJudgeResult）
            rect rgb(255, 237, 213)
                M->>CV: resolve_product_config（プロダクトごとに1回。F4）
                CV-->>M: ProductScoringConfig
                M->>SC: score_one(raw, config)
                SC-->>M: ScoredJudgement または ScoringError
            end
            alt ScoringError
                M->>M: 種類ごとに数える（台帳に記録しない。F3）
            else ScoredJudgement
                M->>CS: get(trace_id)（回答日時・回答側モデル。F2）
                CS-->>M: ContentRecord または None
                opt None（本文が無い）
                    M->>M: 評価日時で代え、missing_content を数える（D-27）
                end
                rect rgb(255, 237, 213)
                    M->>TU: target_date_jst(回答日時)
                    TU-->>M: 評価の基準日
                end
                M->>R: EvaluationRepository.save
                M->>R: BenchmarkRepository.save_pool_entry
                M->>L: mark_ingested(key, 評価の基準日)（保存の後。F3・D-52）
            end
        end
    end
    loop この実行で保存した人間評価
        M->>R: EvaluationRepository.exists_for_message(product, message_id)（F11）
        R-->>M: false なら feedback_without_evaluation を数える（D-34）
    end
```

```python
def ingest(source, ledger, contents, evaluations, feedbacks, pool, scoring: ScoringConfig) -> IngestSummary:
    configs: dict[str, ProductScoringConfig] = {}
    saved_feedbacks: list[FeedbackRecord] = []
    for r in source.rejected():                                       # [P] 読めなかった件（D-28）
        summary.rejected[r.reason] += 1                                # 数えるだけで検証はしない
    for ev in source.read():                                          # [P] 詰め替え済み（F1）
        if ledger.is_ingested(ev.idempotency_key):                    # [P]
            summary.duplicates += 1
            continue
        if isinstance(ev.record, FeedbackRecord):
            feedbacks.save(ev.record)                                  # [P]
            day = ev.record.target_date_jst                            # 台帳の基準日は人間評価の日付（D-52）
            saved_feedbacks.append(ev.record)
        else:
            raw = ev.record                                            # RawJudgeResult
            if raw.product_id not in configs:
                configs[raw.product_id] = resolve_product_config(scoring, raw.product_id)  # [F]
            outcome = score_one(raw, configs[raw.product_id])          # [F]
            if isinstance(outcome, ScoringError):
                summary.errors[outcome.kind] += 1                      # 台帳に記録しない（F3）
                continue
            content = contents.get(raw.trace_id)                       # [P]（F2）
            if content is None:
                summary.missing_content += 1                           # 評価日時で代えた件（D-27）
            answered_at = content.timestamp_utc if content else raw.evaluated_at_utc
            day = target_date_jst(answered_at)                         # [F] 評価の基準日。台帳にも記録する（D-52）
            if evaluations.exists(raw.trace_id):                       # [P] 1つの trace_id に評価は1件（D-37）
                summary.errors["DUPLICATE_EVALUATION"] += 1            # 再評価は数えて台帳に記録する
                ledger.mark_ingested(ev.idempotency_key, ev.event_type, day)
                continue
            record = EvaluationRecord(..., target_date_jst=day)
            evaluations.save(record)                                   # [P]
            pool.save_pool_entry(BenchmarkPoolEntry(...))              # [P]
        ledger.mark_ingested(ev.idempotency_key, ev.event_type, day)  # [P] 保存の後（F3）。基準日は purge のため（D-52）
    for pid in sorted(scoring.product_overrides.keys() - configs.keys()):  # データに出てこないプロダクトの上書き（K13・D-38）
        summary.warnings.append(f"Config の上書きにあるプロダクト {pid} が、今回のデータにありません（打ち間違いではありませんか）")
    for fb in saved_feedbacks:                                        # 生評価を全部保存した後に見る（同じ実行で後から来た評価にも結合できるため）
        if not evaluations.exists_for_message(fb.product_id, fb.message_id):  # [P]（F11）
            summary.feedback_without_evaluation += 1                   # 集計・レポートには出ない件（D-34）
    return summary
```

* Config の上書き（`products.<id>`）にあるのに、今回の生評価に1件も出てこないプロダクトは、main が警告としてまとめに出す（K13・D-38）。打ち間違い（`Product_A`）だと上書きが効かず既定値で動くので、それに気づくため。コアは純粋なままにし、検知は main で行う（D-14）。その日データが無いだけのプロダクトも警告される（止めはしない）。
* 対応する評価が無い人間評価は `feedback_without_evaluation` として数え、取り込みのまとめに出す（D-34）。日次集計は評価に人間評価を結合するので、この件は集計・レポートに出ない。それが正しい挙動で、件数だけで気づけるようにする。数えるのは「この実行の終わりの時点で評価が無い件」で、後の実行で評価が届けば、その日からは集計に入る。

`EvaluationRecord` と `BenchmarkPoolEntry` への詰め替えは、業務ルールの無い値の受け渡しなので main に書く（日付の計算だけ `target_date_jst` を呼ぶ）。

### 3-13-4. daily: 日次集計・劣化検知・レポート

```mermaid
sequenceDiagram
    autonumber
    participant M as 🟢 main daily
    participant FR as 🔵 FeedbackRepository
    participant AG as 🟠 aggregation
    participant DT as 🟠 detection
    participant AR as 🔵 AlertRepository
    participant BR as 🔵 BenchmarkRepository
    participant RP as 🟠 calibration・report
    participant OUT as 🔵 Notifier・ReportWriter

    M->>FR: list_evaluations_with_feedback(基準日−13日 〜 基準日)（F5）
    FR-->>M: 評価＋人間評価
    rect rgb(255, 237, 213)
        M->>AG: discover_products
        AG-->>M: product_id の一覧（昇順）
    end
    loop プロダクトごと（1つ失敗しても次へ進む: D-14）
        rect rgb(255, 237, 213)
            M->>AG: aggregate_daily(そのプロダクトの分, product_id, 基準日, 7)
            AG-->>M: DailyAggregate
            M->>DT: detect(DailyAggregate, DetectionConfig)
            DT-->>M: DetectionResult（基準①〜④＋アラート）
        end
        M->>AR: append_run(run_id, 基準日, product, アラート, 閾値)（追記。D-36）
        M->>AR: list_by_date_range(直近14日, product)（日ごとに最新の実行の分だけ。最新は alert_runs で決める: D-44）
        M->>BR: 回帰結果を期間・プロダクトで読む（直近90日。F6）
        rect rgb(255, 237, 213)
            M->>RP: build_thumbs_down_rows(直近14日)
            M->>RP: build_daily_report(DailyReportInput)
            RP-->>M: Report
        end
        M->>OUT: ReportWriter.write
        opt アラートがある
            M->>OUT: Notifier.notify（書き出しの後。D-35）
        end
    end
    Note over M: 止まったプロダクトが1つでもあれば、cli は失敗の終了コードで終える（D-35）
```

```python
def daily(base_date, feedbacks, pool, alert_repo, notifier, writer, det: DetectionConfig) -> DailySummary:
    start = base_date - timedelta(days=2 * det.window_days - 1)         # 14日分（F5）
    records = feedbacks.list_evaluations_with_feedback(start, base_date)  # [P]
    for pid in discover_products(records):                               # [F]
        try:
            mine = [r for r in records if r.evaluation.product_id == pid]
            agg = aggregate_daily(mine, pid, base_date, det.window_days) # [F]
            result = detect(agg, det)                                    # [F]
            alert_repo.append_run(run_id, base_date, pid, result.alerts, det)  # [P] 追記で先に保存（D-36）。0件でも実行の記録を1行残す（D-44）
            history = alert_repo.list_by_date_range(start, base_date, pid)  # [P] （基準日, プロダクト）ごとに最新の実行の分（最新は alert_runs の実行日時で決める: D-44）
            runs = pool.list_run_results_between(                        # [P] 新しいメソッド（F6）
                base_date - timedelta(days=det.benchmark_report_days - 1), base_date, pid)
            rows = build_thumbs_down_rows(mine, start, base_date)        # [F]
            report = build_daily_report(DailyReportInput(                # [F]
                pid, base_date, agg, result, tuple(history), tuple(runs), rows, det))
            writer.write(report)                                         # [P] 先に書き出す（D-35）
            if result.alerts:
                notifier.notify(result.alerts)                           # [P] 書き出しの後。再実行で二重に届かない
        except Exception as e:
            summary.failed[pid] = (type(e).__name__, str(e))             # 他のプロダクトは続ける（D-14）。種類と文言を残す（D-35）
    return summary                                                       # failed が1つでもあれば cli は失敗の終了コード
```

* `AlertRepository`（F9）を実装するまでは、アラートを保存せず、アラート履歴はこの実行で出たそのプロダクトの分だけを渡す（[D-96](design-notes.md)）。
* 順番は「アラートの保存 → レポートの書き出し → 通知」（D-35）。通知の後で書き出しに失敗して再実行すると、同じアラートが2回届くため。書き出しに失敗した日は通知されないが、直して再実行すれば1回だけ届く。
* バグ由来の例外（`CoreInputError` など）でも他のプロダクトは続ける（D-14）。止まったプロダクトと例外の種類・文言を `DailySummary.failed` に残し、1つでもあれば cli は失敗の終了コードで終える。テストでは `failed` が空であることを確かめる。

### 3-13-5. benchmark: ベンチマーク回帰

```mermaid
sequenceDiagram
    autonumber
    participant M as 🟢 main benchmark
    participant BR as 🔵 BenchmarkRepository
    participant ER as 🔵 EvaluationRepository
    participant CS as 🔵 ContentStore
    participant J as 🔵 JudgeClient（架空）
    participant CV as 🟠 conversion
    participant SC as 🟠 scoring
    participant BM as 🟠 benchmark

    M->>BR: sample_pool(件数, since=pool_since(基準日), trace_ids=指定があれば)（D-31・D-82）
    BR-->>M: テストセット（基準スコア）
    loop 1件ずつ
        M->>ER: get(trace_id)
        ER-->>M: EvaluationRecord（保存済みの生ラベル）
        M->>M: RawJudgeResult に組み直す（F8）
        alt config_change
            M->>M: 組み直した生評価をそのまま使う
        else judge_change
            M->>CS: get(trace_id)
            CS-->>M: 本文（無ければスキップ）
            M->>J: evaluate(JudgeRequest)
            J-->>M: RawJudgeResult（通信失敗ならスキップ）
        end
        rect rgb(255, 237, 213)
            M->>CV: resolve_product_config(新 Config, product)（judge_change は最新の Config: D-95）
            M->>SC: score_one
            SC-->>M: ScoredJudgement または ScoringError（エラーは数えて次へ）
            opt judge_change
                M->>SC: score_one(保存済みの生評価, 従来の Config)
                SC-->>M: 計算し直した基準スコア（D-42・D-95）
            end
            M->>BM: compare_with_baseline(テストセットの1件, 新スコア, RunContext)
            BM-->>M: BenchmarkRunResult
        end
        M->>BR: save_run_result
    end
    rect rgb(255, 237, 213)
        M->>BM: summarize_runs(今回の結果, デグレ閾値)
        BM-->>M: BenchmarkSummary（平均差分・フラットの平均差分・デグレ件数）
    end
    Note over M: まとめ・エラー件数・スキップ件数をコンソールに出す
```

```python
def benchmark(kind, pool, evaluations, contents, judge, new_scoring: ScoringConfig,
              base_scoring: ScoringConfig | None,                # judge_change の従来の Config（D-95）
              ctx: RunContext, det: DetectionConfig, sample_size: int, base_date,
              trace_ids: Sequence[str] | None = None) -> BenchmarkReport:
    entries = pool.sample_pool(sample_size, since=pool_since(base_date, det),  # 🟠 削除の基準日と同じ日（D-82）
                               trace_ids=trace_ids)                # [P] 指定があればその件だけ（D-31）
    configs, base_configs, results = {}, {}, []
    for e in entries:
        rec = evaluations.get(e.trace_id)                              # [P] 保存済みの生評価（F8）
        if rec is None:
            skipped += 1; continue
        stored_raw = raw_from_record(rec)                              # 生ラベル・理由・出力形式から組み直す（F8）
        if kind is BenchmarkKind.CONFIG_CHANGE:
            raw = stored_raw
        else:
            content = contents.get(e.trace_id)                         # [P]
            if content is None:
                skipped += 1; continue
            try:
                raw = judge.evaluate(JudgeRequest(...))                # [P]
            except JudgeUnavailableError:
                skipped += 1; continue
        if e.product_id not in configs:
            configs[e.product_id] = resolve_product_config(new_scoring, e.product_id)  # [F]
        cfg = configs[e.product_id]
        outcome = score_one(raw, cfg)                                  # [F]
        if isinstance(outcome, ScoringError):
            errors += 1; continue
        if kind is BenchmarkKind.JUDGE_CHANGE:
            if e.product_id not in base_configs:
                base_configs[e.product_id] = resolve_product_config(base_scoring or new_scoring, e.product_id)
            base = score_one(stored_raw, base_configs[e.product_id])   # [F] 基準は従来の Config で計算し直す（D-42・D-95）
            if isinstance(base, ScoringError):
                errors += 1; continue
            e = with_baseline(e, base)                                 # 基準スコアと版を差し替える（main の詰め替え）
        result = compare_with_baseline(e, outcome, ctx)                # [F]
        pool.save_run_result(result)                                   # [P]
        results.append(result)
    summaries = summarize_runs(results, det.degrade_threshold)         # [F]（結果0件なら空）
    return BenchmarkReport(summaries, errors, skipped)
```

* `judge_change` のときは、`base_scoring` に従来の Config、`new_scoring` に最新の Config（新しい Judge の出力形式に合うもの）を渡す。**基準スコアは、保存済みの生評価を従来の Config で計算し直してから比べる**（`with_baseline` で entry の基準スコアと `config_version` を差し替える）。こうすると Config を変えた直後でも全件を比べられる（D-42）。`base_scoring` を省くと両方に `new_scoring` を使い、差分は Judge を変えた影響だけになる。Judge の切り替えで出力形式が変わるときは、2つの Config を分けないと採点できない（このとき差分には Config の影響も混ざる: D-95）。
* F8 までの暫定（D-95）: 保存済みの生評価の出力形式がまだ保存されていないので、基準スコアは計算し直さない。テストセットの基準の版が従来の Config の版と同じ件は基準スコアをそのまま使い、違う件はスキップとして数える。
* Config と Judge を同時に見直すときは、`config_change`（旧 Judge の生評価 × 新 Config）と `judge_change`（新 Judge × 新 Config、基準も新 Config）の両方を流すと、Config の影響と Judge の影響を分けて読める（D-42）。
* まとめはプロダクトごとの行になり、コンソールにもプロダクトごとに並べる。「全体としてデグレか」の1行は出さない（D-33）。
* `trace_ids` を渡すと、テストセットからその件だけを取り出す（期待値表の10件を確実に流すため。D-12・D-31）。渡さなければ新しい日付順に `sample_size` 件。指定した件がテストセットに無ければスキップとして数える。
* 新スコアは集計用DB・テストセットには書かない（回帰結果にだけ保存する）。

### 3-13-6. purge: 保持期間の削除

```mermaid
flowchart LR
    m["🟢 main purge"] --> c["🟠 purge_cutoffs(今日, DetectionConfig)"]
    c --> d1["366日前<br/>（2/29 をまたいでも1年分を残す）"] --> r1{{"Evaluation・Feedback・Alert<br/>Repository・IngestLedger<br/>.purge_before"}}
    c --> d2["90日前"] --> r2{{"BenchmarkRepository.purge_before"}}
    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    class c,d1,d2 co
    class r1,r2 po
```

### 3-13-7. コアの中の呼び出し

コアの関数がコアの関数を呼ぶ形は、次の5つの木だけ。木の外の関数は他の関数を呼ばない（値を受け取って返すだけ）。

```mermaid
flowchart LR
    so["score_one"] --> n["normalize ①"] & de["decide_eligibility ②"] & dw["decide_weights ③"] & ct["compute_total_score"]
    ct --> hg["is_hard_gate ④"] & ps["penalty_score ⑤<br/>（2回: Config の重み・全部 1.0）"]

    ad["aggregate_daily"] --> ds["daily_stats<br/>（14回: 1日ずつ）"] & ws["window_stats<br/>（4回: A〜D）"]

    dt["detect"] --> k1["check_below_floor"] & k2["check_gradual_decline"] & k3["check_sudden_drop"] & k4["check_hard_gate_spike"]

    sr["summarize_runs"] --> id["is_degraded"]

    br["build_daily_report"] --> sr

    k1 & k2 & k3 & k4 & id & hg --> rc["round_for_compare"]

    classDef root fill:#ffedd5,stroke:#ea580c,stroke-width:2px,color:#1f2937
    classDef leaf fill:#fff7ed,stroke:#fdba74,color:#1f2937
    class so,ad,dt,sr,br root
    class n,de,dw,ct,hg,ps,ds,ws,k1,k2,k3,k4,id,rc leaf
```

モジュールどうしの依存（矢印 = import する向き）。上から下へだけ向かい、循環しない。

```mermaid
flowchart TB
    rep["report.py"] --> bm["benchmark.py"]
    sc["scoring.py"] --> conv["conversion.py"]
    bm & det["detection.py"] & sc --> rnd["rounding.py"]
    cal["calibration.py"] --> agg["aggregation.py"]
    rep & bm & cal & det & agg & sc & conv & cv["config_validation.py"] & tu["timeutil.py"] & idm["idempotency.py"] --> mdl["models.py<br/>（データ型。3-3 の型もここ）"]

    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    class rep,bm,cal,det,agg,sc,conv,rnd,cv,tu,idm,mdl co
```

| ルール | 中身 |
|---|---|
| 呼ぶのは下だけ | コアの関数が呼ぶのは、同じモジュールか、上の図で下にあるモジュールの関数だけ |
| 木を深くしない | 木の高さは3段まで（`score_one` → `compute_total_score` → `penalty_score`）。それ以上の組み合わせは main で行う |
| 型は `models.py` | 3-3 の新しい型も `models.py` に置く。モジュールどうしは型のために import し合わない |

### 3-13-8. この節で決めたこと・後で直すもの（2026-11-27 確定）

フローを書く中で、いまのコード・ポートとの食い違いが見つかった。設計としてはこの形にし、ポートとテーブルの変更は実装のときに行う（[設計検討メモ D-21](design-notes.md)）。

| # | 内容 | いまのコード | 理由 |
|---|---|---|---|
| F1 | 生イベントの詰め替え（正本スキーマ → `FeedbackRecord`、Judge の出力 → `RawJudgeResult`）と冪等性キーの作成は、`EventSource` の実装（アダプタ）が行う。`EventSource.read()` は詰め替え済みの値とキーを返す。スキーマ違反やキーを作れないイベントは `read()` に含めず、`rejected()` で返す。main は件数を取り込みのまとめに出すだけで、検証はしない（D-28） | `read()` は `RawEvent`（payload のまま）を返し、詰め替えは `mock_smoke` が行っている。キーはアダプタが作っている | 外部の形式を知るのはアダプタの責務（R7）。キーの計算自体はコアの純粋関数 `compute_idempotency_key` で、アダプタがそれを呼ぶ |
| F2 | 評価の基準日は **回答の日時**（`ContentStore` の `timestamp_utc`）で決める。回答の記録が無ければ Judge の評価日時を使う。回答側モデル・プロンプト版も `ContentStore` から取る。`llm_invocation` を `ContentStore` に入れるのは既存基盤の仕事で、モックではスモーク・テストの準備処理が代わりに行う。**入れるのは取り込みの前**で、ingest は本文を書かない。本文が無く評価日時で代えた件は `missing_content` として数える（D-27） | `mock_smoke` が `llm_invocation` を読んで本文を入れ、評価に回答日時を付けている | 劣化は「いつの回答が悪かったか」で見るため。本文と回答の記録は既存基盤が持つ（R4） |
| F3 | `ScoringError` の件は台帳に記録しない。保存が全部終わってから台帳に記録する | `mark_ingested` を最初に呼んでいる | Config を直して ingest をやり直せば取り込めるようにするため。保存の途中で落ちてもやり直せる（保存は `trace_id` で重複しない） |
| F4 | `resolve_product_config` は main がプロダクトごとに1回だけ呼び、結果を使い回す | — | 純粋関数なので何度呼んでも同じ結果。毎件呼ぶ必要がない |
| F5 | daily が読む期間は `2 × window_days` 日（14日）。[2章](02-hexagonal-architecture.md) の「15日分」は14日分に直した | `mock_smoke` は基準日1日分だけ | 判定に使うのは14日分（D-2） |
| F6 | 回帰結果に `product_id`（テストセットの entry から取る。新スコアと違えば `PRODUCT_MISMATCH`: D-51）を持たせ、`BenchmarkRepository` に「期間とプロダクトで回帰結果を読む」メソッドを足す | 実装済み（`list_run_results_between(first, last, product_id)`。期間は実行日時の JST の日付: D-96） | プロダクトごとのレポートに直近90日の回帰結果を載せるため（D-11） |
| F7 | 現在時刻・基準日・`run_id`・実行日時は cli が決めて main に渡す | `mock_smoke` の中で `datetime.now()` を呼んでいる | 純粋でない値を main とコアから追い出し、テストで固定できるようにするため |
| F8 | `EvaluationRecord`（`evaluations` テーブル）に Judge の出力形式（`judge_output_format`）を保存する。`config_change` は保存済みの生ラベル・判定理由・出力形式から `RawJudgeResult` を組み直して `score_one` に渡す | 出力形式を保存していない | 組み直すのに出力形式が要る。新 Config で形式を変えたときは `FORMAT_MISMATCH` として正しく見つかる |
| F9 | `AlertRepository` ポートと `alerts`・`alert_runs` テーブルを作る（D-18・D-36 の追記、主キーと最新の実行の決め方は D-44）。`purge_before(cutoff)` は `target_date_jst < cutoff`（発火した日）の `alerts`・`alert_runs` を消す（D-83）。F6 と合わせて行う | ポート・テーブルが無い | daily とレポートの「アラート多発」で使う（DoD-5）。2章・3章の流れにあるのに TODO から漏れていた（D-39） |
| F10 | `IngestLedger` に `purge_before` を足し、purge の対象に入れる（保持は評価と同じ。D-97 で90日）。台帳に基準日の列を足し、`mark_ingested(key, event_type, target_date_jst)` で main が渡す（評価は評価の基準日、人間評価は人間評価の日付）。purge は `PurgeCutoffs.evaluations` を渡し、基準日がそれより前の行を消す（D-52） | `purge_before` が無い | 保持1年としているのに削除されない（D-39） |
| F11 | `EvaluationRepository` に `exists_for_message(product_id, message_id)` を足し、ingest のまとめに `feedback_without_evaluation` を足す | 対応する評価が無い 👎 を数える処理が無い | 集計・レポートに出ない 👎 の件数を取り込みのまとめで見せるため（D-34） |
| F12 | ingest で3種を trace_id で結べるかを確かめ、結べない行は落として `linkage_rejected` に理由を出す。`ContentStore` に `find_by_message(product_id, message_id)` を足す（D-98） | 実装済み | SDK 側で trace_id の扱いが漏れても、別の回答の評価・人間評価を集計に入れないため |

**単体テストで固定する挙動**（仕様どおりだが直感と違うもの。後から「バグでは」と直されないようにする: D-39）

| # | 挙動 | DoD |
|---|---|---|
| K8 | データの最初の日を1日目とすると、[D]（基準日の7〜13日前）は **7日目まで空**なので②はスキップ。8〜13日目は7日に満たない [D] と比べる。[C]（1〜7日前）は **1日目だけ空**で③はスキップ、2〜7日目は7日に満たない [C] と比べる（D-5 で受け入れた） | DoD-4 |
| K15 | ①は丸めてから `< 3.2` と比べるので、平均 3.1951 は 3.20 になり発火しない（実質の閾値は 3.195） | DoD-4 |
| K16 | QC の確認の順は文字列の昇順なので、`QC-10` が `QC-2` より先に来る。QC ID は2桁（`QC-01`）にそろえる | DoD-2・3 |
| E22 | 回帰の新スコアは集計用DB・テストセットに書かれない | DoD-6-b |

---

## 3-14. この章で決めたこと（2026-11-27 確定）

仕様を書く中で決めた細部。いずれも確定（[設計検討メモ D-20](design-notes.md)）。

| # | 内容 | 理由 |
|---|---|---|
| N1 | 閾値との比較は、小数第3位を四捨五入して小数第2位にしてから（P6・`round_for_compare`）。率は百分率にしてから丸める | スコアの有効桁は小数第2位まで。小数の誤差で「ちょうど −0.3」がデグレにならない問題を防ぐ（D-12 の偽陽性の境界ケース）。率をそのまま丸めると 3.4% が 0.03 になり発火しなくなるため、百分率にする |
| N2 | 生評価に無い QC は、① `normalize` でエラーにせず **QC 名を残してスコアを `None`** にする。`score_one` で、算出対象なのに `None` なら `MISSING_QC`、算出対象外なら通す | Judge に「全 QC を出す」約束を課さずに、プロダクトが QC を外す運用を扱うため（Judge は未決: T1）。こちらは QC を消さずに足すだけにし、外すときは上書きで `false` にする。代わりに、算出対象外の QC の欠けには気づけない（スコアには影響しない）し、算出対象の QC の欠けが「Judge の欠け」か「上書きの直し忘れ」かは人が見分ける |
| N3 | 1件スコア化の成功は、QCごとのスコアと算出対象フラグも持つ `ScoredJudgement` を返す | 保存に必要なものを1つの値で返すため |
| N4 | ラベルは `None` かどうかを先に見てから、`str()` にして正規化マッピングを引く | 五段階の `5` と `"5"` を同じに扱うため。`str(None)` が `"None"` にならないよう先に見る |
| N5 | 人間評価は人間評価の日付で数え、`idempotency_key` で重複を除く（同じ回答への付け直しは、最初の日の最新の1件だけを数える: D-64） | 評価と人間評価の結合で同じ人間評価が複数回出るため |
| N6 | QCごとの日別平均には即0点の評価も含める | どの軸が 0.0 だったかを推移で見せるため |
| N7 | thumbs_down の一覧は直近14日分 | 日別推移表と期間をそろえ、追加でデータを読まずに作るため |
| N8 | 「1年」は 366 日、90日は 90 日で、どちらも日数で数える（D-81 で「カレンダーで1年前の同じ日付」から変えた） | 2/29 をまたいでも1年分を必ず残すため |
| N9 | Config の検証は `core/config_validation.py` に置く。`resolve_product_config` は検証ではないので `core/conversion.py` に置く | `config.py` だと「設定そのもの」に読めるため。ファイル名に「検証」を入れる |

---

## 3-15. エラーの型と固定の文言（2026-11-27 決定: D-24）

エラーは「種類（コード）」「食い違った値」「文言」の3つをすべて固定し、テストで確かめる。文言の `{...}` には値が入る。値が複数あるときは昇順に並べて `, ` でつなぐ。**`{値}`（利用者が渡した値そのもの）は Python の `repr()` で書く**（D-25 U4）。文字列は `'yes'` のように引用符が付くので、数（`-1.0`）や真偽値（`True`）と見分けられる。`{qc_id}`・`{label}`・`{expected}` など、値の名前が決まっている所は `str()` のまま。アラートやレポートの文言（見せ方）は固定しない。

```mermaid
flowchart LR
    subgraph val["値で返す（1件の失敗）"]
        se["ScoringError<br/>kind・trace_id・qc_id・detail"]
    end
    subgraph exc["例外で止める（直すまで動かさない）"]
        ce["ConfigError<br/>problems: (path, reason) の一覧"]
        ci["CoreInputError（ValueError を継承）<br/>code・expected・actual"]
        ik["IdempotencyKeyError（ValueError を継承）<br/>既存"]
    end
    classDef v fill:#ffedd5,stroke:#ea580c,color:#1f2937
    classDef e fill:#fee2e2,stroke:#dc2626,color:#1f2937
    class se v
    class ce,ci,ik e
```

### `ScoringError.detail`

| `kind` | 文言 |
|---|---|
| `FORMAT_MISMATCH` | `出力形式が Config と一致しません（生評価: {raw の形式}, Config: {Config の形式}）` |
| `UNKNOWN_QC` | `{qc_id} は Config に定義がありません` |
| `UNKNOWN_LABEL` | `{qc_id} のラベル「{label}」は正規化マッピングにありません（形式: {Config の形式}）` |
| `MISSING_QC` | `{qc_id} は算出対象ですが、生評価にありません（Judge の出力が欠けていないか、プロダクトの上書きで算出対象外にし忘れていないかを確認してください）` |
| `NO_ELIGIBLE_QC` | `算出対象の QC がありません（product_id: {product_id}）` |

### `ConfigError`

```python
@dataclass(frozen=True)
class ConfigProblem:
    path: str      # 例: "defaults.weights.QC-03"、"normalization.warning"、"floor"
    reason: str    # 下の表の文言

class ConfigError(Exception):
    problems: tuple[ConfigProblem, ...]   # path の昇順
    # str(e) = "Config が不正です（{件数}件）: {path}: {reason} / {path}: {reason} / ..."
```

| 規則 | `reason` の文言 |
|---|---|
| 必須のキーが無い | `必須の項目がありません` |
| `config_version` が空 | `空にはできません` |
| 形式が不明 | `ternary か five_level を指定してください（値: {値}）`。このときマッピングのキーは確かめない（U1） |
| マッピングのキーが形式と合わない | `{形式} のラベルと一致しません（足りない: {ラベル}, 余分: {ラベル}）`（無い側は `なし`） |
| 数でない（`true` / `false`、`.nan`・`.inf`・`-.inf` を含む: D-47） | `数を指定してください（値: {値}）` |
| マッピング値が範囲外 | `0.0〜4.0 で指定してください（値: {値}）` |
| 小数第1位を超える（マッピング値・重み） | `小数第1位までで指定してください（値: {値}）` |
| 重みが 0 以下 | `正の数を指定してください（値: {値}）` |
| 算出対象フラグが bool でない | `true か false を指定してください（値: {値}）` |
| Config 全体・入れ物（`normalization`・`defaults`・`products` など）が対応表でない | `キーと値の組で指定してください（値: {値}）`。Config 全体のときの path は `（ファイル全体）`（D-57） |
| 名前が決まっている項目に、知らない名前がある | `知らない項目です`（path はその項目の位置。例: `products.product_a.weight`。D-55） |
| QC ID・ラベル・プロダクト名のキーが文字列でない | `キーは文字列で指定してください（値: {値}）`（path は `{親の path}.{str(キー)}`。D-56） |
| 五段階のラベルを文字列にそろえるとぶつかる | `ラベルが重なっています（{ラベル}）`（path は `normalization`。D-56） |
| 未定義の QC（`defaults.weights`・上書き） | `defaults.eligible に無い QC です` |
| 算出対象の QC が1つも無い | `算出対象の QC がありません`（path は `defaults.eligible` か `products.{product_id}.eligible`） |

1つの値が複数の規則に反するとき（例: `4.15` は範囲外かつ小数第2位あり）は、数か → 範囲 → 小数の桁数 の順に確かめて最初の1件だけを入れる（U2）。`4.15` なら `0.0〜4.0 で指定してください（値: 4.15）` だけになる。

| 規則（異常検知 Config） | `reason` の文言 |
|---|---|
| 数でない（`true` / `false`、`.nan`・`.inf`・`-.inf` を含む。日数・年数でも: D-47） | `数を指定してください（値: {値}）` |
| `floor` が範囲外 | `0.0〜4.0 で指定してください（値: {値}）` |
| 差の閾値が正 | `0 以下で指定してください（値: {値}）` |
| 率の閾値が範囲外 | `0〜1 で指定してください（値: {値}）` |
| 閾値が小数第2位を超える | `小数第2位までで指定してください（値: {値}）` |
| 日数・年数が範囲外または整数でない | `1〜{上限} の整数で指定してください（値: {値}）`（上限は `window_days` 90、`benchmark_report_days`・`pool_retention_days` 365、`retention_years` 10。D-59） |
| Config 全体が対応表でない | `キーと値の組で指定してください（値: {値}）`（path は `（ファイル全体）`。D-57） |
| 10項目のほかの名前がある | `知らない項目です`（D-55） |
| `timezone` が `Asia/Tokyo` 以外 | `Asia/Tokyo だけ指定できます（値: {値}）` |

### `CoreInputError`

```python
class CoreInputErrorCode(StrEnum):
    PRODUCT_MISMATCH = "product_mismatch"
    MIXED_PRODUCTS = "mixed_products"
    TRACE_ID_MISMATCH = "trace_id_mismatch"
    KIND_CONTEXT_MISMATCH = "kind_context_mismatch"
    MIXED_RUN = "mixed_run"
    BASE_DATE_MISMATCH = "base_date_mismatch"
    OUT_OF_WINDOW = "out_of_window"
    NOT_A_DATE = "not_a_date"

class CoreInputError(ValueError):
    code: CoreInputErrorCode
    expected: object
    actual: object
```

| コード | 起きる関数 | `expected` / `actual` | 文言 |
|---|---|---|---|
| `PRODUCT_MISMATCH` | `score_one` | Config の `product_id` / 生評価の `product_id` | `product_id が Config と一致しません（生評価: {actual}, Config: {expected}）` |
| `PRODUCT_MISMATCH` | `build_daily_report` | 入力の `product_id` / 違っていた入力の `product_id`（集計 → 検知結果 → アラート履歴 → thumbs_down → 回帰結果 の順に確かめ、最初に違ったもの。集計を先に見るのは D-25 R2 のまま: D-74） | `product_id が一致しません（レポート: {expected}, {入力}: {actual}）`。`{入力}` は `集計`・`検知結果`・`アラート履歴`・`thumbs_down`・`回帰結果` |
| `BASE_DATE_MISMATCH` | `build_daily_report` | 入力の `base_date` / 違っていた入力の `base_date`（集計 → 検知結果 の順: D-74） | `基準日が一致しません（レポート: {expected}, {入力}: {actual}）`。日付は ISO 8601（`2026-11-26`）。`{入力}` は `集計`・`検知結果` |
| `OUT_OF_WINDOW` | `build_daily_report` | （期間の最初の日, 最後の日） / 期間の外にあった日付（アラート履歴 → thumbs_down → 回帰結果 の順。回帰結果は実行日時の JST の日付: D-74） | `{入力}の日付が期間の外です（期間: {最初の日}〜{最後の日}, 日付: {actual}）`。日付は ISO 8601。`{入力}` は `アラート履歴`・`thumbs_down`・`回帰結果` |
| `PRODUCT_MISMATCH` | `compare_with_baseline` | テストセットの `product_id` / 新スコアの `product_id`（`trace_id` の後に確かめる: D-51） | `product_id が一致しません（テストセット: {expected}, 新スコア: {actual}）` |
| `PRODUCT_MISMATCH` | `aggregate_daily` | 引数の `product_id` / データの `product_id`（データが1プロダクト分のとき。混在は `MIXED_PRODUCTS` を先に返す: D-66） | `product_id が一致しません（指定: {expected}, データ: {actual}）` |
| `MIXED_PRODUCTS` | `daily_stats` / `aggregate_daily` / `build_thumbs_down_rows` | `None` / 出てきた `product_id` の一覧（昇順） | `1プロダクト分のデータに複数の product_id が含まれています（{一覧}）` |
| `TRACE_ID_MISMATCH` | `compare_with_baseline` | テストセットの `trace_id` / 新スコアの `trace_id` | `trace_id が一致しません（テストセット: {expected}, 新スコア: {actual}）` |
| `KIND_CONTEXT_MISMATCH` | `compare_with_baseline` | `None` / （モデル, プロンプト） | `config_change` で版がある: `config_change では Judge の版を指定できません（モデル: {モデル}, プロンプト: {プロンプト}）`。`judge_change` で版が欠けている: `judge_change では Judge の版が必要です（モデル: {モデル}, プロンプト: {プロンプト}）`（D-71）。どちらも無い側は `なし` |
| `MIXED_RUN` | `summarize_runs` | `None` / 混ざった値の一覧（昇順） | `1つの run_id に異なる {項目名} が混ざっています（run_id: {run_id}, 値: {一覧}）`。項目名は `kind` → `new_config_version` → `executed_at_utc` → `new_judge_model_id` → `new_judge_prompt_version` の順に確かめ、最初に見つかったもの |
| `NOT_A_DATE` | `purge_cutoffs` | `None` / 渡された `today`（`date` でないもの。時刻付きの `datetime` も: D-84） | `today は時刻の無い日付（date）で渡してください（値: {値}）` |
| `NOT_A_DATE` | `target_date_jst` / `to_utc_iso` | `None` / 渡された値（`datetime` でないもの。`date`・文字列も: D-88） | `日時（datetime）で渡してください（値: {値}）` |

### `IdempotencyKeyError`（既存）

| 条件 | 文言 |
|---|---|
| 項目が無い・空（`None`・空文字） | `{項目名} がありません`（例: `identity.trace_id がありません`） |
| 日時として読めない（文字列でない値、RFC 3339 の date-time の形でない値、存在しない日時、UTC にすると 1〜9999 年の外に出る日時: D-85・D-86） | `{項目名} が不正な日時です（値: {値}）` |
| ID（`trace_id`・`identity.product_id`・`identity.message_id`）が文字列でない（D-94） | `{項目名} が文字列ではありません（値: {値}）` |

ID に英数字・`_`・`-` のほかの文字があっても誤りにしない（D-94。D-87 の `{項目名} に使えない文字があります（値: {値}）` は使わなくなる）。コードは D-87 のままで、直すのはこれから。

`EventSource` の実装は、この例外を受けたイベントを `RejectedEvent` にして `rejected()` で返す（F1・D-28）。`IdempotencyKeyError` でない例外を漏らすと読み込み全体が止まるので、日時の誤りはすべてこの例外にそろえる（D-85）。

### `core/timeutil.py` の日時の誤り（D-25 R1・D-88）

`target_date_jst`・`to_utc_iso`（`datetime` を受ける）と `parse_utc`（文字列を受ける）に共通の文言。

| 条件 | 例外 | 文言 |
|---|---|---|
| `datetime` でない（`date`・文字列も） | `CoreInputError(NOT_A_DATE)`、`expected=None`、`actual=渡した値` | `日時（datetime）で渡してください（値: {値}）` |
| タイムゾーンの無い日時（`utcoffset()` が `None`。`tzinfo` があっても `None` を返すものを含む） | `ValueError` | `日時にタイムゾーンがありません（値: {値}）`（例: `日時にタイムゾーンがありません（値: datetime.datetime(2026, 11, 25, 0, 0)）`） |
| `parse_utc` で、タイムゾーンだけが無い文字列 | `ValueError` | 上と同じ |
| `parse_utc` で、ほかの読めない値（文字列でない・RFC 3339 の形でない・存在しない・範囲の外） | `ValueError` | `日時として読めません（値: {値}）` |

`compute_idempotency_key` はこの `ValueError` を受けて、上の `IdempotencyKeyError` の文言（項目名付き）にする。

