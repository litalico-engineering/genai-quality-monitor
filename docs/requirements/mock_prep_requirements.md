# 品質劣化検知仕組み プロトタイプモック実装 前準備要件（改訂版）

> 参照元
> - 設計概要: 「品質劣化検知仕組み(モデル非依存) 設計概要」（2026-11-20時点版）
> - 実装要件: 「品質劣化検知仕組み(モデル非依存) プロトタイプ実装要件」
> - モデル図: 品質劣化検知仕組み(モデル非依存) モデル図（詳細版／簡略版の2枚）
> - 基盤構成図: 生成AI品質保証基盤_アーキテクチャ.drawio
> - 正本スキーマ: `litalico-engineering/genai-quality-contracts`（`schemas/`）

---

## 1. 目的とアーキテクチャ方針

本要件は、AWS本番環境（EventBridge, S3, DynamoDB, Step Functions, Slack, Managed Grafana 等）に依存せず、ローカル環境で品質劣化検知のパイプラインを動作・検証するためのモック実装の準備事項を定義する。

モデル図に合わせ、モックで1周させるパイプラインは次の **4ブロック** とする。

| # | ブロック（モデル図） | モックでの範囲 |
|---|---|---|
| 1 | 入力・AI評価 | 対話ログ（`llm_invocation`）・Judge生評価結果・人間フィードバック（`feedback`）の取り込み。スキーマ検証・重複排除。Judge推論そのものは行わず、生評価結果をダミーデータとして注入する |
| 2 | 一件に対する評価をスコア化する（決定論的パイプライン） | 変換アダプタ Step1〜3 → ハードゲート判定 → 減点合算計算（調整後スコア＋フラットスコアを同時算出） |
| 3 | データ蓄積・ベンチマーク検証（2層DB分離） | ベンチマーク用DB（直近プール・90日保持）と集計用DB（長期保存）への格納、人間評価の結合、ベンチマーク回帰の差分検証、Judge評価と人間評価のズレ確認（キャリブレーション） |
| 4 | 日次集計・異常検知・レポート | 昨日起点の日次バッチで [A][B][C] を算出 → 4つの異常検知基準を独立判定 → アラート通知・レポート出力 |

### 本番構成との対応

| モデル図の要素 | 本番（基盤構成図） | モック |
|---|---|---|
| 生イベントの入力 | クロスアカウントの EventBridge → `Ingest-LLM-Events` / `Ingest-feedback`（既存基盤）が保存したデータの読み出し | ローカルファイル（JSON Lines） |
| 重複排除 | DynamoDB Conditional Write（`trace_id` + `timestamp`） | SQLite `ingested_events` テーブル |
| 入出力テキスト（本文） | S3（既存基盤が保存・仮名化済み・90日TTL。本システムは読むだけ） | SQLite `contents` テーブル |
| ベンチマーク用DB（直近プール） | 本システムのテーブル（基準スコアのみ・90日保持） | SQLite `benchmark_pool` テーブル |
| 集計用DB | 本システムの DynamoDB テーブル（評価・フィードバック・1年保持） | SQLite `evaluations` / `feedbacks` ほか |
| Judge呼び出し・ベンチマーク実行・日次集計 | Step Functions | Python CLI（`argparse` で基準日を指定） |
| アラート通知 | Slack | コンソール出力 |
| レポート・ダッシュボード | Managed Grafana | Markdown / CSV ファイル出力 |

### 設計指針：軽量なポート＆アダプター（I/Oインターフェース分離）

本番AWS環境への移行時に「中心の計算・判定ロジック」を書き換えずに済むよう、役割を以下の3層に分離して実装する。

* **Core（Domain/計算ロジック）**: 入出力手段を知らない純粋な関数・クラス。現在時刻も内部で取得せず、基準日（JSTの「昨日」）を引数で受け取る。
* **Ports（Interfaces/窓口）**: Coreが外部と通信するための抽象クラス（`typing.Protocol` を基本とする）。
* **Adapters（モック実装）**: Portsをローカル技術（SQLite、ファイルI/O、標準出力）で実装したもの。

依存の向きは `adapters → ports ← core` とし、`core` から `adapters` や `sqlite3` 等を import しないこと。

### アーキテクチャ決定事項（ADR 0001 を優先）

> アーキテクチャの候補・評価軸・トレードオフ・採用理由は [docs/adr/0001-quality-monitor-architecture.md](../adr/0001-quality-monitor-architecture.md) にまとめている。

基盤側の ADR（`genai-quality-policy/docs/adr/0001-quality-platform-architecture.md`）と本要件が食い違う場合は、**すべて ADR を優先する**。

| # | 論点 | 決定 | 根拠 |
|---|---|---|---|
| D1 | コードの行き先 | **既存基盤（`genai-quality-platform`）に統合される前提**で作る。作業は新規リポジトリ内で完結させ、既存リポジトリは読むだけにする | ADR Phase 3（2026年12月〜2027年2月）に Judge パイプライン・ベンチマーク回帰・品質劣化検知が含まれる |
| D2 | 外部入出力の境界 | Ports & Adapters を維持する。統合時はアダプタだけを本番実装に差し替え、既存コードは書き換えない | D1 |
| D3 | 入力の境界 | クロスアカウント転送は既存基盤の Ingest までで完結する。本システムは品質基盤アカウント内で、Ingest が保存したデータを読む側に立つ | ADR 2章（EventBridge クロスアカウント PutEvents） |
| D4 | 重複排除 | **`trace_id` + `timestamp`** による冪等性チェック（本番は DynamoDB Conditional Write）。SHA-256 ハッシュは使わない | ADR 5章（EventBridge の at-least-once 配信） |
| D5 | データの持ち主 | 入出力テキストは既存基盤の S3 が持ち、本システムは読むだけ（`ContentStore`）。ベンチマーク用DBは基準スコアだけを持つ | ADR 3章D・7章（入出力テキスト90日TTL） |
| D6 | 保持期間 | 評価・フィードバック（メタデータ）は1年、入出力テキストとベンチマーク用プールは90日 | ADR 3章D・7章 |
| D7 | プロダクト単位の分離 | 評価・レポートは `product_id` ごとに分けて取得・出力できること | ADR 7章（プロダクトチームは自プロダクトのデータのみ参照） |
| D8 | Core に渡すデータの単位 | 1件ずつの評価レコードのリストでよい（日次集約は必須にしない） | ADR 8章（Judge は日次10%サンプリング・1,000件/日規模） |
| D9 | スコアを確定させるタイミング | 取り込み時に確定して保存し、計算し直しはベンチマーク検証のときだけ | ADR 1章（リアルタイム性不要）・設計概要 4-3（Config 版を記録） |
| D10 | ベンチマークの位置づけ | 新旧の相対比較に限定し、絶対的な品質保証には使わない | ADR 5章（シミュレーション精度の限界） |

**冪等性キーの詳細（D4）**

* 形式: `{event_type}#{trace_id}#{timestamp（UTC ISO 8601 に正規化）}`
* 既存基盤では種別ごとに別の Ingest で重複排除されるため、キーの先頭に `event_type` を付けて種別間の衝突を防ぐ
* `feedback` は正本スキーマ上 `trace_id` が null になり得る。その場合は `product_id/message_id` で代替する（**ADR に記載がないため要確認**）
* `judge_result`（暫定）は `evaluated_at` を timestamp とみなす

**未確認事項（基盤の担当者に確認する）**

* `trace_id` がない `feedback` の冪等性キーの扱い
* Ingest が保存している S3 / DynamoDB のキー設計とデータ形式（`EventSource` / `ContentStore` の本番実装に必要）
* 本システムが新しく持つテーブル（評価・ベンチマーク用プール）の置き場所と命名

---

## 2. 前準備要件定義

### 前準備①：ディレクトリ構成とI/Oインターフェースの定義

既存のパッケージ `src/genai_quality_monitor/`（uv管理）配下に、以下の構成を作成すること。

```
src/genai_quality_monitor/
├── core/
│   ├── models.py          # RawEvaluation, ScoredEvaluation, DailyMetrics, Alert 等のデータクラス
│   ├── adapter.py         # 変換アダプタ Step1 正規化 / Step2 算出対象制御 / Step3 重み付け
│   ├── scoring.py         # ハードゲート判定・減点合算計算（調整後・フラット同時算出）
│   ├── aggregation.py     # 日次集計 [A] 昨日 / [B] 昨日を含む7日 / [C] 一昨日までの7日 / 前週7日
│   ├── detection.py       # 4つの異常検知基準（独立判定・0件スキップ）
│   ├── benchmark.py       # ベースライン突合（基準スコア vs 新スコアの差分）
│   ├── calibration.py     # Judge評価と人間評価のズレ確認
│   └── report.py          # レポート内容の組み立て（出力形式は知らない）
├── ports/
│   ├── event_source.py
│   ├── evaluation_repository.py
│   ├── feedback_repository.py
│   ├── benchmark_repository.py
│   ├── content_store.py   # 既存基盤の入出力テキスト（読み取り専用）
│   ├── ingest_ledger.py
│   ├── judge_client.py
│   ├── notifier.py
│   └── report_writer.py
├── adapters/
│   └── mock/
│       ├── local_file_event_source.py
│       ├── sqlite_repositories.py
│       ├── fixture_judge_client.py
│       ├── console_notifier.py
│       └── markdown_csv_report_writer.py
├── ingest/                # スキーマ検証（正本Validator準拠）・trace_id + timestamp による重複排除
└── cli/                   # ingest / score / daily / benchmark / purge 各コマンド
```

#### 必須インターフェース定義

| Port | 役割 | モック実装 | 本番実装（差し替え先） |
|---|---|---|---|
| `EventSource` | 生イベント（`llm_invocation` / `feedback` / Judge生評価）の読み込み | `LocalFileEventSource` | Ingest（既存基盤）が保存したデータの読み出し |
| `IngestLedger` | `trace_id` + `timestamp` の冪等性キーによる重複排除 | `SQLiteIngestLedger` | DynamoDB Conditional Write |
| `EvaluationRepository` | 集計用DB：スコア・QC別スコア・判定理由の保存、期間・基準日指定での取得、1年超の削除 | `SQLiteEvaluationRepository` | DynamoDB |
| `FeedbackRepository` | 人間評価の保存と、`product_id + message_id` による評価との結合取得、1年超の削除 | `SQLiteFeedbackRepository` | DynamoDB |
| `BenchmarkRepository` | ベンチマーク用DB：基準スコアの保存、回帰テスト用の抽出、90日超データの削除、回帰結果の保存 | `SQLiteBenchmarkRepository` | DynamoDB |
| `ContentStore` | 仮名化済み入出力テキストの読み出し（**読み取り専用**） | `SQLiteContentStore` | S3（既存基盤・90日TTL） |
| `JudgeClient` | ベンチマーク対象コンテンツをJudgeに送り生評価を得る | `FixtureJudgeClient`（事前用意した生評価を返す） | Judge LLM 呼び出し |
| `Notifier` | アラート通知の出力 | `ConsoleNotifier` | Slack |
| `ReportWriter` | レポート・ダッシュボード用データの出力 | `MarkdownCsvReportWriter` | Managed Grafana のデータソース |

* 重複排除は専用の `IngestLedger` Port で行い、冪等性キーの組み立て（純粋関数）だけを Core に置く（D4）。
* 変換アダプタConfigの読み込みはCLI層でYAMLを読み、Coreには検証済みのデータクラスとして渡す（Port化は不要）。

---

### 前準備②：正本スキーマの配置とダミー入力データの作成

#### 正本スキーマ（`schemas/`）

`genai-quality-contracts` の `schemas/` から以下を **すべて** 取得して配置する。`event-v1.schema.json` は他スキーマを `$id`（URN）で `$ref` 参照する `oneOf` のため、単体では検証できない。`jsonschema` の `referencing.Registry` に全スキーマを登録して検証すること。

* `event-v1.schema.json`（エンベロープ）
* `llm-invocation-v1.schema.json`（対話ログ）
* `feedback-v1.schema.json`（人間評価フィードバック）
* `agent-step-v1.schema.json` / `review-result-v1.schema.json`（モックでは未使用だが `$ref` 解決のため配置）

取得元のコミットSHAを `schemas/README.md` に記録すること（正本との差分追跡のため）。

**Judge生評価結果の暫定スキーマ**: 正本リポジトリにJudge評価結果のスキーマは存在しないため、`schemas/local/judge-result-v0.schema.json` をモック用の暫定スキーマとして作成する。正本ではないことをファイル内 `description` に明記する。最低限の項目は以下。

* `trace_id`（評価対象の `llm_invocation` と紐付け）, `message_id`, `product_id`
* `judge_model_id`, `judge_prompt_version`, `evaluated_at`（UTC, ISO 8601）
* `output_format`（`ternary` / `five_level`）
* `qc_results`: QC ID をキーとし、`label`（`OK`/`warning`/`critical` または `1`〜`5`）と `reason`（判定理由）を持つオブジェクト

#### モック用ダミーデータ（`data/mock_input/`）

正本スキーマに準拠した JSON Lines（1行1イベント）で作成する。

| ファイル | 内容 |
|---|---|
| `llm_invocations.jsonl` | 対話ログ（`event_type: llm_invocation`）。`content.input_text` / `output_text` を含める（モックでは既存基盤の S3 相当の `contents` に格納し、ベンチマーク回帰で読み出すため） |
| `judge_results.jsonl` | Judge生評価結果（暫定スキーマ準拠） |
| `feedbacks.jsonl` | 人間評価フィードバック（`thumbs_up` / `thumbs_down`, コメント） |
| `benchmark_judge_results.jsonl` | ベンチマーク回帰用の「新モデル/新プロンプト」想定の生評価（`FixtureJudgeClient` が返す値） |
| `invalid/` | スキーマ違反・重複イベント（取り込みで弾かれることの確認用） |

**データ条件**

* 識別子は正本の形式に従うこと（`trace_id` は `{product_id}_{use_case}_{ULID}`、`timestamp` は UTC の `Z` 付き ISO 8601）。日次の基準日判定は JST に変換して行うため、**UTC と JST で日付がまたがるイベント**（例: `2026-11-10T16:30:00Z` = JST 11/11 01:30）を含めること。
* 移動平均の算出に必要な期間として、基準日（昨日）から遡って **最低15日分**（基準日〜14日前）のデータを用意すること。
* 正規化・ハードゲート・異常検知の各分岐を網羅するよう、以下のシナリオを意図的に含めること。

| 区分 | 含めるデータ |
|---|---|
| 正規化 | 三値（`OK`/`warning`/`critical`）と五段階（`1`〜`5`）の両形式 |
| ハードゲート | 算出対象QCで `critical`（または `1`）→ 総合0.0 になるケース／**算出対象外（`false`）のQCだけが0.0** でハードゲートが発動しないケース |
| 減点合算 | 設計概要の算出例（QC1つ中程度劣化→2.0、2軸同時劣化→0.0、3軸軽微劣化→2.5）を再現するケース |
| ①最低許容ライン割れ | 7日間移動平均が 3.2 を下回る期間 |
| ②漸減 | 単日の急落はないが、前週比で −0.3 以下に下がる期間 |
| ③急落 | 一昨日までは正常で、昨日の日次スコアだけが −0.3 以下に落ちる日 |
| ④突発事故 | 昨日の即0点率が 3% を超える日 |
| エッジケース | **有効件数0件の日**（③④スキップ、①②は7日間合計で算出）／複数アラートの同時発火 |
| 人間フィードバック | 原因切り分けの3パターン（スコア低下×人間評価低下、スコア高×人間評価低、アラート多発×人間評価変化なし）／対応する評価が存在しないフィードバック |
| 取り込み | 同一イベントの重複、スキーマ違反イベント |

---

### 前準備③：SQLite のテーブル定義（DDL）

モデル図の「2層DB分離」とデータの持ち主（D5）に合わせ、`src/genai_quality_monitor/adapters/mock/schema.sql` に以下を定義する。物理的には1つのSQLiteファイルでよいが、テーブルとRepository（Port）は持ち主・層ごとに分けること。

#### 既存基盤が持つデータのモック（本システムは読むだけ）— 本番 S3 相当

| テーブル | 主な項目 |
|---|---|
| `contents` | `trace_id`(PK), `product_id`, `message_id`, `model_id`, `prompt_version`, `input_text`, `output_text`, `is_truncated`, `timestamp_utc`, `target_date_jst` |

* 本番では Ingest が保存し、90日TTLで消える。モックでは既存基盤の動きを再現するための書き込み・削除をアダプタにだけ持たせ、Port（`ContentStore`）は読み取り専用にする。

#### ベンチマーク用DB（直近プール・90日保持）

| テーブル | 主な項目 |
|---|---|
| `benchmark_pool` | `trace_id`(PK), `message_id`, `product_id`, `model_id`, `prompt_version`, 基準スコア（調整後スコア・フラットスコア・QC別スコアJSON）, `config_version`, `stored_at_utc`, `target_date_jst` |

* 本文は持たず、基準スコアだけを持つ。回帰テスト時は `ContentStore` から本文を読み、見つからない（TTL切れ）ものはスキップする。
* **90日超のデータを古い順に削除** する（基準日を指定して実行）。

#### 集計用DB（1年保持）

| テーブル | 主な項目 |
|---|---|
| `ingested_events` | `idempotency_key`(PK, `event_type#trace_id#timestamp`), `event_type`, `ingested_at` — 重複排除用 |
| `evaluations` | 下表 |
| `feedbacks` | `idempotency_key`(UNIQUE), `product_id`, `message_id`, `trace_id`（NULL可）, `rating`, `comment`, `category`, `timestamp_utc`, `target_date_jst` |
| `benchmark_runs` | `run_id`, `trace_id`, 基準スコア, 新スコア, 差分, 新`model_id`/`prompt_version`, `config_version`, `executed_at_utc` |

* 評価・フィードバックは **1年超のデータを削除** する（D6）。

`evaluations` の必須カラム:

* **識別子**: `trace_id`（評価主軸, PK）, `message_id`, `product_id`, `idempotency_key`（UNIQUE）
* **時刻**: `evaluated_at_utc`（元のタイムスタンプ）, `target_date_jst`（基準日判定用のJST日付 `YYYY-MM-DD`、インデックス付与）
* **スコア**: `adjusted_score`（Config適用後・監視/アラート用）, `flat_score`（全軸重み1.0・過去比較用）, `hard_gate_triggered`（即0点フラグ）
* **QC別データ（JSONカラム）**: `qc_raw_labels`（Judge生ラベル）, `qc_scores`（正規化後 0.0〜4.0）, `qc_reasons`（判定理由）, `qc_eligible`（算出対象フラグのスナップショット）
* **バージョン**: `config_version`（適用Config）, `judge_model_id`, `judge_prompt_version`, 評価対象の `model_id`, `prompt_version`

**拡張性担保**: 将来の評価軸追加（QC-06以降）にスキーマ変更なしで対応するため、QC別の値はすべて JSON カラムで保持し、QCごとのカラムは作らない。

**人間評価の扱い**: 人間評価は**スコアに混ぜず**、`feedbacks` に独立して蓄積する。評価との結合は `product_id + message_id` で行う参照用ビュー（例: `v_evaluation_with_feedback`、LEFT JOIN）を用意し、レポートとキャリブレーション確認でのみ使用する。

---

### 前準備④：設定ファイル（Config YAML）

#### 変換アダプタ設定（`configs/adapter_config_v1.yaml`）

Judge生評価データを `0.0〜4.0` に正規化し、スコア計算を制御する。モデル図の変換アダプタ Step1〜3 に対応する **3要素を独立したセクション** として定義し、目的を混在させないこと。

| Step | 項目 | 内容 |
|---|---|---|
| メタ | `config_version` | スコアと一緒に保存する版。値を変えたら必ず版を上げる |
| メタ | `judge_output_format` | `ternary` / `five_level` |
| Step1 | 正規化マッピング（判定基準の補正） | 三値: `OK`=4.0, `warning`=2.0, `critical`=0.0 ／ 五段階: `5`=4.0, `4`=3.0, `3`=2.0, `2`=1.0, `1`=0.0。Judgeの甘さ・厳しさの補正はこの数値の調整のみで行う |
| Step2 | 算出対象フラグ（対象外制御） | QC-01〜05 それぞれ `true` / `false`。`false` のQCはハードゲート判定・減点合算のどちらにも含めない |
| Step3 | 重要度の重み | QC-01〜05 それぞれの倍率（デフォルト `1.0`）。プロダクトごとに重視する品質を厳しく見る目的にのみ使う |

* 読み込み時の検証ルール: マッピング値が 0.0〜4.0 の範囲内であること、全QCに対象フラグと重みが定義されていること、重みが正の数であること。
* **評価軸は「追加のみ」**: QC IDの削除・改名は禁止し、使わなくなった軸は `false` で無効化する（過去データとの比較分断を防ぐため）。
* フラットスコアは Config の重みに関係なく全軸 `1.0` で算出する（Step2の算出対象フラグは適用する）。

#### 異常検知設定（`configs/detection_config_v1.yaml`）

閾値は設計概要上「仮説値」のため、コードに埋め込まず別ファイルで管理する（変換アダプタとは目的が異なるため分離）。

| 項目 | 既定値 |
|---|---|
| ①最低許容ライン割れ：昨日を含む7日間移動平均 [B] < | 3.2 |
| ②漸減：[B] − 前週の7日間移動平均 ≤ | −0.3 |
| ③急落：昨日の日次スコア [A] − 一昨日までの7日間移動平均 [C] ≤ | −0.3 |
| ④突発事故：昨日の即0点率 > | 0.03 |
| 移動平均の窓幅 | 7日 |
| ベンチマーク用DBの保持期間 | 90日 |
| 評価・フィードバックの保持期間 | 1年 |
| 基準タイムゾーン | `Asia/Tokyo` |

* 移動平均は「対象期間のスコア合計 ÷ 対象期間の有効件数」で算出する（日次平均の平均ではない）。
* 判定に使うスコアはすべて **調整後スコア** とする。

---

### 前準備⑤：期待値表（テストオラクル）の作成

ダミーデータで「正しく動いた」と判定できるよう、`data/mock_input/expected/` に期待値を用意し、`unittest` から参照する。

* 一件ごとのスコア: 代表ケースの `adjusted_score` / `flat_score` / `hard_gate_triggered`
* 日次集計: 指定基準日における [A] 日次スコア・即0点率・人間bad率、[B]、[C]、前週7日間移動平均
* 異常検知: 指定基準日ごとに発火すべきアラート種別（①〜④）とスキップされるべき判定
* ベンチマーク: 基準スコアと新スコアの差分

---

## 3. 完成の定義（前準備のDoD）

* [ ] `core` が `ports` 以外の外部I/Oに依存しておらず、Portごとにモック実装が1つ以上存在する
* [ ] 正本スキーマ5種が配置され、ダミーデータの正常系が全件検証を通過し、`invalid/` が全件弾かれる
* [ ] ダミーデータが前準備②の網羅シナリオ表をすべて満たしている
* [ ] `db/schema.sql` で2層のテーブルが作成でき、QC別データがJSONカラムで保持される
* [ ] 2つのConfig YAMLが検証ルールを満たして読み込める
* [ ] 期待値表がシナリオごとに用意されている

---

## 付録：初版からの変更点

| 区分 | 変更内容 | 理由（根拠） |
|---|---|---|
| 修正 | パイプラインを4ブロック（入力・AI評価／スコア化／データ蓄積・ベンチマーク検証／日次集計・異常検知・レポート）で整理 | モデル図の構成に合わせるため |
| 修正 | ディレクトリを既存パッケージ `src/genai_quality_monitor/` 配下に変更 | リポジトリが uv 管理のパッケージ構成で初期化済みのため |
| 修正 | `EventLoader` → `EventSource`。差し替え先を「S3・SQS」から「EventBridge → Ingest Lambda」に変更 | 基盤構成図では品質保証基盤アカウントへの入口は EventBridge であり、SQS はプロダクト側に置かれるため |
| 追加 | `FeedbackRepository` / `BenchmarkRepository` / `JudgeClient` / `ReportWriter` の各Port | モデル図の2層DB分離・ベンチマーク回帰実行・レポート出力に対応するため |
| 追加 | Core に `benchmark`（ベースライン突合）と `calibration`（Judgeと人間評価のズレ確認）を追加 | モデル図ブロック3に対応するため |
| 修正 | スキーマ配置を `event-v1` のみから正本5種すべてに変更 | `event-v1` は他スキーマを `$ref` 参照する `oneOf` で、単体では検証できないため |
| 追加 | Judge生評価結果の暫定スキーマ | 正本リポジトリに該当スキーマが存在しないため |
| 追加 | ダミーデータの網羅シナリオ（4アラート、0件日、算出対象外QCの0.0、UTC/JST境界、重複・スキーマ違反、15日分以上） | 4基準・エッジケース・取り込み処理を検証できるようにするため |
| 修正 | DDLを2層（ベンチマーク用DB・90日保持／集計用DB・長期保存）に分離 | モデル図ブロック3の「2層DB分離」に合わせるため |
| 追加 | 判定理由（`qc_reasons`）・ハードゲートフラグ・評価対象モデル/プロンプト版・Judgeモデル版のカラム | モデル図の「各QCスコア/判定理由を蓄積」、レポートの原因切り分け、モデル・プロンプト変更時の比較のため |
| 修正 | 人間評価は評価テーブルに混ぜず独立テーブル＋結合ビューで保持 | 簡略版モデル図の「スコアに混ぜず評価履歴DBで蓄積」に合わせるため |
| 修正 | 五段階評価の正規化マッピングを具体化（1→0.0 〜 5→4.0） | `1` を即0点（ハードゲート対象）として扱うことを明確にするため |
| 追加 | 算出対象外のQCはハードゲート判定にも含めないルール、評価軸の追加のみルール | 設計概要 4-1「算出対象（true）のQC」と 4-3「足していく設計方針」に合わせるため |
| 追加 | 異常検知用Config（閾値・窓幅・保持期間・タイムゾーン）を別ファイル化 | 閾値は仮説値で調整前提のため。変換アダプタと目的を分けるため |
| 追加 | 前準備⑤ 期待値表、前準備のDoD | ダミーデータでの検証結果を自動判定できるようにするため |
| 削除 | 「DynamoDB（メタデータ・フィードバック・評価）を SQLite で再現」という1対1の表現 | ベンチマーク用DBは本番では S3（90日TTL）に相当し、DynamoDB だけでは対応が表せないため |
| 追加 | アーキテクチャ決定事項 D1〜D10（ADR 0001 優先） | 基盤側の ADR と食い違う場合は ADR を優先する方針にしたため |
| 修正 | 重複排除を SHA-256 から `trace_id` + `timestamp` に変更 | ADR 0001 の冪等性チェックに合わせるため |
| 修正 | 入力の境界を「EventBridge の受信」から「Ingest が保存したデータの読み出し」に変更 | クロスアカウント転送は既存基盤の Ingest までで完結するため |
| 修正 | ベンチマーク用DBから本文を外し、`ContentStore`（読み取り専用）を追加 | 入出力テキストは既存基盤の S3 が持つため。本システムで複製しない |
| 修正 | 集計用DBを「長期保存」から「1年保持」に変更 | ADR 0001 のメタデータ保持期間に合わせるため |
