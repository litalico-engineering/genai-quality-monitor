# 4. データモデル

[← 目次](README.md) ｜ 前: [3. コアの純粋関数](03-core-functions.md) ｜ 次: [5. 1件のスコア化](05-scoring.md)

> **状態: 4-2 だけ書いた（テーブル一覧と、DB 設計を始める前に決める論点）。** ほかの節は章立てのみ。中身は [設計検討メモ](design-notes.md) などに散らばっている。下の「材料」から集めて書く。

## 書く予定の節

| 節 | 置く図・表 | 材料 | 状態 |
|---|---|---|---|
| 4-1. データ型の全体図 | `core/models.py` のクラス図（Mermaid classDiagram） | コード `core/models.py` | 未執筆 |
| 4-2. 2層DB（集計用DB・ベンチマーク用DB） | テーブルの ER 図と、既存基盤が持つデータとの境界 | `adapters/mock/schema.sql`・要件定義 前準備③ | **書いた** |
| 4-3. 保持期間 | 90日のタイムライン図（すべての表を同じ基準日で消す） | 設計検討メモ 6-3・D-97・ADR S6 | 未執筆 |
| 4-4. 日時と基準日 | UTC と JST 基準日の変換 | コード `core/timeutil.py` | 未執筆 |

---

## 4-2. 2層DB（集計用DB・ベンチマーク用DB）

> **この節で分かること**
>
> * 本システムが持つ DB は **集計用DB** と **ベンチマーク用DB** の2つで、どのテーブルがどちらに入るか（4-2-1・4-2-2）
> * テーブル同士がどのキーでつながるか（4-2-3）
> * 既存基盤が持つデータ（入出力テキスト）との境界（4-2-4）
> * 本番の DB 設計を始める前に決めること（4-2-5）
>
> 正本は要件定義の [前準備③](../requirements/mock_prep_requirements.md) と、モックの [schema.sql](../../src/genai_quality_monitor/adapters/mock/schema.sql)。この節は両者を並べて、食い違いと決まっていないことを書き出す。

### 4-2-1. 1枚で見る

データは持ち主で3つに分かれる。本システムが持つのは青（集計用DB）と橙（ベンチマーク用DB）だけで、灰（既存基盤）は読むだけ（ADR 0001 の S3・R4）。

```mermaid
flowchart LR
    subgraph EXT["⚪ 既存基盤が持つ（読むだけ・設計の対象外）"]
        c[("contents<br/>仮名化済みの入出力テキスト<br/>本番: S3・90日TTL")]
    end
    subgraph AGG["🔵 集計用DB（90日保持: D-97）"]
        ie["ingested_events<br/>重複排除の台帳"]
        ev["evaluations<br/>評価1件のスコア"]
        fb["feedbacks<br/>人間評価"]
        br["benchmark_runs<br/>回帰の結果"]
        al["alerts / alert_runs<br/>アラート履歴"]
    end
    subgraph BEN["🟠 ベンチマーク用DB（直近プール・90日保持）"]
        bp["benchmark_pool<br/>基準スコアだけ（本文なし）"]
    end

    ev -. "product_id + message_id" .- fb
    bp -. "trace_id で本文を読む" .-> c
    ev -. "trace_id で生評価を読む" .- bp
    bp -. "回帰の入力" .-> br

    classDef ext fill:#e8ecf1,stroke:#64748b,color:#1f2937
    classDef agg fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef ben fill:#ffedd5,stroke:#ea580c,color:#1f2937
    class c ext
    class ie,ev,fb,br,al agg
    class bp ben
```

名前の注意: 「ベンチマーク用DB」が持つのは回帰の **土台**（テストセットの基準スコア）だけ。回帰の **結果**（`benchmark_runs`）は要件では集計用DB 側に置いている。回帰で出た新スコアは劣化検知に混ぜないため、`evaluations` にも `benchmark_pool` にも書かない（要件 前準備③・設計検討メモ 3章）。

### 4-2-2. テーブル一覧

| DB | テーブル | 1行が表すもの | 主キー | 保持 | 書く main | 読む main | ポート | モックの状態 |
|---|---|---|---|---|---|---|---|---|
| 🔵 集計用 | `ingested_events` | 取り込み済みのイベント1件 | `idempotency_key`（`event_type#trace_id#timestamp`） | 90日（論点 4: D-97） | ingest | ingest | `IngestLedger` | ある |
| 🔵 集計用 | `evaluations` | Judge の評価1件と、そのスコア | `trace_id` | 90日 | ingest | daily（結合して）・benchmark | `EvaluationRepository` | ある（`judge_output_format` が無い: 論点 3） |
| 🔵 集計用 | `feedbacks` | 人間評価（👍/👎）1件 | `id`（`idempotency_key` は UNIQUE） | 90日 | ingest | daily | `FeedbackRepository` | ある |
| 🔵 集計用 | `benchmark_runs` | 回帰1回の中の1件の差分 | (`run_id`, `trace_id`) | 90日（論点 1: D-97） | benchmark | daily（90日分） | `BenchmarkRepository` | ある（削除が無い） |
| 🔵 集計用 | `alerts` | 日次の実行1回で発火したアラート1件 | (`run_id`, `product_id`, `target_date_jst`, `kind`) | 90日 | daily | daily（レポート） | `AlertRepository` | **無い**（論点 2） |
| 🔵 集計用 | `alert_runs` | 日次の実行1回（アラート0件でも1行） | (`run_id`, `product_id`, `target_date_jst`) | 90日 | daily | daily（最新の実行を決める: D-44） | `AlertRepository` | **無い**（論点 2） |
| 🟠 ベンチマーク用 | `benchmark_pool` | テストセットの1件（基準スコア） | `trace_id` | 90日 | ingest | benchmark | `BenchmarkRepository` | ある |
| ⚪ 既存基盤 | `contents` | 入出力テキスト1件 | `trace_id` | 既存基盤（90日TTL） | （既存基盤） | benchmark（`judge_change`） | `ContentStore`（読むだけ） | ある（モック用に書き込みはアダプタだけ） |

共通の決まりごと（要件 前準備③・schema.sql の冒頭）:

* QC 別の値はすべて JSON で持ち、QC ごとの列は作らない。QC-06 以降を足してもスキーマを変えない。
* 日時は UTC の ISO 8601、基準日（`target_date_jst`）は JST の `YYYY-MM-DD`。削除は `target_date_jst` で切る。
* 人間評価はスコアに混ぜず、`feedbacks` に別に持つ。評価との結合は `product_id + message_id`。
* テーブル間に外部キーは張っていない（schema.sql）。対応する評価の無い 👎 も届く（ingest がその件数を数える: D-34）ので、`feedbacks` から `evaluations` への参照は必ずしも成り立たない。

`evaluations` の列は多いので、グループで示す（詳細は要件 前準備③）。

| グループ | 列 |
|---|---|
| 識別子 | `trace_id`（PK）, `message_id`, `product_id`, `idempotency_key`（UNIQUE） |
| 時刻 | `evaluated_at_utc`, `target_date_jst` |
| スコア | `adjusted_score`, `flat_score`, `hard_gate_triggered`, `adjusted_score_unclamped`, `flat_score_unclamped` |
| QC 別（JSON） | `qc_raw_labels`, `qc_scores`, `qc_reasons`, `qc_eligible` |
| バージョン | `config_version`, `judge_output_format`（要件にあり・モックに無い）, `judge_model_id`, `judge_prompt_version`, `model_id`, `prompt_version` |

### 4-2-3. テーブル同士のつながり

外部キーは無いが、次のキーで突き合わせる。点線は「同じ値を持つ」だけで、相手の行が必ずあるとは限らない。

```mermaid
erDiagram
    contents ||..o| benchmark_pool : "trace_id（本文はTTLで先に消えることがある）"
    evaluations ||..o| benchmark_pool : "trace_id（同じ評価から作る）"
    evaluations }o..o{ feedbacks : "product_id + message_id"
    benchmark_pool ||..o{ benchmark_runs : "trace_id"
    alert_runs ||..o{ alerts : "run_id + product_id + target_date_jst"

    evaluations {
        text trace_id PK
        text message_id
        text product_id
        real adjusted_score
        real flat_score
        json qc_raw_labels
        text config_version
        text target_date_jst
    }
    feedbacks {
        int id PK
        text idempotency_key UK
        text product_id
        text message_id
        text rating
        text target_date_jst
    }
    benchmark_pool {
        text trace_id PK
        text product_id
        real base_adjusted_score
        real base_flat_score
        json base_qc_scores
        text config_version
        text target_date_jst
    }
    benchmark_runs {
        text run_id PK
        text trace_id PK
        text kind
        real diff
        real flat_diff
        text new_config_version
    }
    alert_runs {
        text run_id PK
        text product_id PK
        text target_date_jst PK
        text executed_at_utc
    }
    alerts {
        text run_id PK
        text product_id PK
        text target_date_jst PK
        text kind PK
        real value
        real threshold
    }
    contents {
        text trace_id PK
        text input_text
        text output_text
        text target_date_jst
    }
    ingested_events {
        text idempotency_key PK
        text event_type
    }
```

### 4-2-4. 既存基盤との境界

| データ | 持ち主 | 本システムがすること | 理由 |
|---|---|---|---|
| 入出力テキスト（`contents`） | 既存基盤（Ingest が S3 に保存・90日TTL） | `ContentStore` で読むだけ。消えていたら回帰でその件を飛ばす | 複製すると保持期間と PII 管理の責任が二重になる（ADR 0001 S3・R4・要件 D5） |
| 本番ログ・人間評価のイベント | 既存基盤（Ingest が保存） | `EventSource` で読み、集計用DB・ベンチマーク用DB に詰め替える | 同上 |
| それ以外（4-2-2 の 🔵・🟠） | 本システム | 書く・読む・保持期間で消す | ADR 0001 P4（本番は DynamoDB） |

### 4-2-5. DB 設計を始める前に決めること

モック（SQLite）の形は決まっているが、本番（DynamoDB）の形はまだ何も決めていない。読み比べて見つかった食い違いと未決事項を並べる。

| # | 論点 | 分かっていること | 選択肢 | 決めるのに要るもの |
|---|---|---|---|---|
| 1 | **決着（D-97）** `benchmark_runs` の置き場と保持期間 | 要件 前準備③は集計用DB（1年）に置く。[2章 2-4](02-hexagonal-architecture.md) のポート表は `BenchmarkRepository` を90日としている。モックは `benchmark_runs` を消していない（`purge_before` は `benchmark_pool` だけ）。daily が読むのは90日分（`benchmark_report_days`） | (a) 集計用DB・1年 / (b) ベンチマーク用DB・90日 / (c) 集計用DB に置き、保持だけ90日 | **集計用DB に置いたまま、90日で消す**（D-97 で集計用DB も90日になるので (a)・(c) は同じになる）。実行日時の JST の日付で数える。モックで消すのは別の PR |
| 2 | `alerts` / `alert_runs` がモックに無い | 要件と D-36・D-44 に定義がある。`ports/` に `AlertRepository` が無く、schema.sql にもテーブルが無い | 要件の定義どおり作る（変える理由は今のところ無い） | — （実装の作業。設計で決めることは少ない） |
| 3 | `evaluations.judge_output_format` がモックに無い | 要件では必須の列。`config_change` で生評価を組み直すのに使う（F8） | (a) 列を足す / (b) `config_version` から引けるので持たない | 古い Config ファイルを残し続けるか（残さないなら列が要る） |
| 4 | **決着（D-97）** `ingested_events` の保持期間 | 要件では集計用DB（1年）に入るが、purge の対象（`purge_cutoffs`）に入っておらず、モックでは消していない | (a) 1年で消す / (b) 重複排除に要る短い期間（例: 数日）で消す（本番は DynamoDB の TTL） | **90日で消す**（評価・人間評価と同じ基準日。(a) の期間を90日にしたもの）。台帳の基準日の列と purge は F10 で足す |
| 5 | 本番の DynamoDB での形 | 決まっていない。schema.sql は SQLite 用で、JOIN・ビュー・CHECK 制約に頼っている | (a) テーブルごとに DynamoDB のテーブルを分ける / (b) 1つのテーブルにまとめ、キーの接頭辞で分ける（シングルテーブル設計） | daily・benchmark の読み方（基準日の範囲・プロダクトごと・`message_id` 結合）を満たすキーと GSI。保持期間を TTL でやるか purge でやるか |
| 6 | 評価と人間評価を本番で別々に保存するか（U25） | いまは `FeedbackRepository` の中で結合している（`v_evaluation_with_feedback`） | (a) 同じ場所に置き、読み出しで結合 / (b) 別々に置き、コアで結合 | 論点 5 の結論 |
| 7 | 既存基盤のキー設計とデータ形式 | 未確認（ADR 0001 の確認事項 2） | — | 既存基盤のチームへの確認。`EventSource` / `ContentStore` の本番実装はこれ待ち |

進め方の案: 1〜4 はモックの直しで閉じられる（1・4 は設計を D-97 で決めた。残りはモックの実装）。5〜7 は本番 DB 設計の本体で、7（既存基盤の確認）を待たずに 5 を検討できる。
