# 品質劣化検知仕組み プロトタイプモック実装 前準備要件（改訂版）

> 参照元
> - 設計概要: 「品質劣化検知仕組み(モデル非依存) 設計概要」（2026-11-20時点版）。リポジトリ内: [docs/design/design-overview.md](../design/design-overview.md)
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
| 1 | 入力・AI評価 | Judge生評価結果・人間フィードバック（`feedback`）の取り込み。スキーマ検証・重複排除。Judge推論そのものは行わず、生評価結果をダミーデータとして注入する。対話ログ（`llm_invocation`）の本文は既存基盤の持ち物で、取り込みの**前に**準備処理が `contents` に注入する（取り込みは本文を書かない） |
| 2 | 一件に対する評価をスコア化する（決定論的パイプライン） | 変換アダプタ Step1〜3 → ハードゲート判定 → 減点合算計算（調整後スコア＋フラットスコアを同時算出） |
| 3 | データ蓄積・ベンチマーク検証（2層DB分離） | ベンチマーク用DB（直近プール・90日保持）と集計用DB（長期保存）への格納、人間評価の結合、ベンチマーク回帰の差分検証（後述の2種類）、Judge評価と人間評価のズレ確認（キャリブレーション） |
| 4 | 日次集計・異常検知・レポート | 昨日起点の日次バッチで [A][B][C] を算出 → 4つの異常検知基準を独立判定 → アラート通知・レポート出力 |

#### ベンチマーク回帰の2種類

ベンチマーク用DB（テストセット）は回帰の土台なので、次の2種類の比較がどちらもテストセットから実行できることを確認する。どちらも Judge の推論は行わない。

| 種類（`kind`） | 何を変えて比べるか | テストセットから使うもの | 新スコアの作り方 | 位置づけ |
|---|---|---|---|---|
| `config_change` | 変換アダプタ Config（旧 → 新） | 基準スコア＋集計用DBの Judge 生評価（`qc_raw_labels`） | 生評価を新 Config でスコア化し直す | 回帰機能の本体。仮説値の Config 調整の影響を過去データで確かめる |
| `judge_change` | Judge のモデル・プロンプト | 集計用DBの Judge 生評価（基準スコアを従来の Config で計算し直す: D-42・D-95）＋`ContentStore` の本文 | 本文を `JudgeClient` に送り、返ってきた生評価を最新の Config（新しい Judge の出力形式に合うもの。省けば従来の Config）でスコア化する（D-95）。モックの `FixtureJudgeClient` は合成の生評価を返す | 経路の確認だけ。テストセットが Judge に送り直せる形で保持されていることと、T1 決定後に Judge のアダプタを差し替えるだけで済むことを示す。合成の生評価の値には意味がないので、比較結果の中身は作り込まない |

* 回帰で出た新スコアは `benchmark_runs` にだけ保存し、集計用DB・ベンチマーク用DBには書かない（劣化検知に混ぜないため）。

### 本番構成との対応

| モデル図の要素 | 本番（基盤構成図） | モック |
|---|---|---|
| 生イベントの入力 | クロスアカウントの EventBridge → `Ingest-LLM-Events` / `Ingest-feedback`（既存基盤）が保存したデータの読み出し | ローカルファイル（JSON Lines） |
| 重複排除 | DynamoDB Conditional Write（`trace_id` + `timestamp`） | SQLite `ingested_events` テーブル |
| 入出力テキスト（本文） | S3（既存基盤が保存・仮名化済み・90日TTL。本システムは読むだけ） | SQLite `contents` テーブル |
| ベンチマーク用DB（直近プール） | 本システムのテーブル（基準スコアのみ・90日保持） | SQLite `benchmark_pool` テーブル |
| 集計用DB | 本システムの DynamoDB テーブル（評価・フィードバック・90日保持: D6） | SQLite `evaluations` / `feedbacks` ほか |
| Judge呼び出し・ベンチマーク実行・日次集計 | Step Functions | Python CLI（`argparse` で基準日を指定） |
| アラート通知 | Slack | コンソール出力 |
| レポート・ダッシュボード | Managed Grafana | Markdown / CSV ファイル出力 |

### 設計指針：軽量なポート＆アダプター（I/Oインターフェース分離）

本番AWS環境への移行時に「中心の計算・判定ロジック」を書き換えずに済むよう、役割を以下の5段に分離して実装する（詳細は [docs/design/02-hexagonal-architecture.md](../design/02-hexagonal-architecture.md)）。

* **Core（Domain/計算ロジック）**: 入出力手段を知らない純粋な関数・クラス。現在時刻も内部で取得せず、基準日（JSTの「昨日」）を引数で受け取る。
* **Ports（Interfaces/窓口）**: main が外部とやりとりするための約束ごと（`typing.Protocol` を基本とする）。コアのデータ型だけを知り、Adapters が実装する。Core は Ports を import しない（Core が外部とやりとりすることは無い）。
* **Adapters（モック実装）**: Portsをローカル技術（SQLite、ファイルI/O、標準出力）で実装したもの。
* **main（`usecases/`）**: ポートとコアをつなぐユースケース。ポートだけを知り、アダプタは引数で受け取る。
* **cli**: 組み立て役。アダプタを作り Config を読んで main を呼ぶ。

依存の向きは `cli → usecases → ports`・`usecases → core`・`adapters → ports` とし（2章 R1）、`core` は何にも依存しない。`core` から `ports`・`adapters` や `sqlite3` 等を import しないこと。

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
| D6 | 保持期間 | 本システムが持つデータ（評価・フィードバック・アラート履歴・重複排除の台帳・回帰結果・ベンチマーク用プール）は**すべて90日**。入出力テキストは既存基盤が90日で消す | ADR 3章D・7章（削除の上限: メタデータ1年・入出力テキスト90日）・ADR 0001 S6・docs/design/design-notes.md D-97 |
| D7 | プロダクト単位の分離 | 評価・レポートは `product_id` ごとに分けて取得・出力できること。プロダクトの一覧は設定に持たず、データに含まれる `product_id` から決める（本番移行時にプロダクト用の設定を足さないため） | ADR 7章（プロダクトチームは自プロダクトのデータのみ参照） |
| D8 | Core に渡すデータの単位 | 1件ずつの評価レコードのリストでよい（日次集約は必須にしない） | ADR 8章（Judge は日次10%サンプリング・1,000件/日規模） |
| D9 | スコアを確定させるタイミング | 取り込み時に確定して保存し、計算し直しはベンチマーク検証のときだけ | ADR 1章（リアルタイム性不要）・設計概要 4-3（Config 版を記録） |
| D10 | ベンチマークの位置づけ | 新旧の相対比較に限定し、絶対的な品質保証には使わない | ADR 5章（シミュレーション精度の限界） |

**冪等性キーの詳細（D4）**

* 形式: `{event_type}#{trace_id}#{timestamp（UTC ISO 8601 に正規化）}`
* 既存基盤では種別ごとに別の Ingest で重複排除されるため、キーの先頭に `event_type` を付けて種別間の衝突を防ぐ
* `feedback` は正本スキーマ上 `trace_id` が null になり得る。その場合は捨てずに `feedback#{product_id}/{message_id}#{timestamp}` をキーにする（**ADR に記載がないため要確認**。docs/design/design-notes.md U11・D-29）
* `judge_result`（暫定）は `evaluated_at` を timestamp とみなす

**未確認事項（基盤の担当者に確認する）**

* `trace_id` がない `feedback` の冪等性キーの扱い
* Ingest が保存している S3 / DynamoDB のキー設計とデータ形式（`EventSource` / `ContentStore` の本番実装に必要）
* 本システムが新しく持つテーブル（評価・ベンチマーク用プール）の置き場所と命名
* 本文（`llm_invocation`）が Judge 生評価より先に保存されるか（評価の基準日が回答日時で決まるため。docs/design/design-notes.md U14）

---

## 2. 前準備要件定義

### 前準備①：ディレクトリ構成とI/Oインターフェースの定義

既存のパッケージ `src/genai_quality_monitor/`（uv管理）配下に、以下の構成を作成すること。

```
src/genai_quality_monitor/
├── core/
│   ├── models.py          # RawJudgeResult, ScoredJudgement, DailyAggregate, Alert 等のデータクラス
│   ├── config_validation.py  # 変換ステップ Config・異常検知 Config の中身の検証（YAML を読むのは cli）
│   ├── conversion.py      # 変換ステップ（モデル図の変換アダプタ）Step1 正規化 / Step2 算出対象制御 / Step3 重み付け。ヘキサゴナルの「アダプタ」と区別するため adapter と呼ばない
│   ├── scoring.py         # 総合品質スコア化（ハードゲート判定・減点合算計算。調整後・フラット同時算出）
│   ├── aggregation.py     # 日次集計 [A] 昨日 / [B] 昨日を含む7日 / [C] 一昨日までの7日 / 前週7日
│   ├── detection.py       # 4つの異常検知基準（独立判定・0件スキップ）
│   ├── benchmark.py       # ベースライン突合（基準スコア vs 新スコアの差分）
│   ├── calibration.py     # Judge評価と人間評価のズレ確認
│   ├── report.py          # レポート内容の組み立て（出力形式は知らない）
│   └── rounding.py        # 閾値と比べる前の丸め（小数第3位を四捨五入）
├── ports/
│   ├── event_source.py
│   ├── evaluation_repository.py
│   ├── feedback_repository.py
│   ├── benchmark_repository.py
│   ├── content_store.py   # 既存基盤の入出力テキスト（読み取り専用）
│   ├── ingest_ledger.py
│   ├── judge_client.py
│   ├── notifier.py
│   ├── alert_repository.py  # 発火したアラートの履歴
│   └── report_writer.py
├── adapters/
│   └── mock/
│       ├── local_file_event_source.py
│       ├── sqlite_repositories.py
│       ├── fixture_judge_client.py
│       ├── console_notifier.py
│       └── markdown_csv_report_writer.py
├── usecases/              # main（ユースケース）。ポートとコアをつなぐ。ポートだけを知り、アダプタは引数で受け取る
│   ├── ingest.py          # 取り込み＋スコア化（1件ずつ）
│   ├── daily.py           # 日次集計・劣化検知・アラート保存・通知・レポート（プロダクトごと）
│   ├── benchmark.py       # ベンチマーク回帰（config_change / judge_change）
│   └── purge.py           # 保持期間の削除
└── cli/                   # 組み立て役。アダプタを作り Config を読んで usecases を呼ぶ: ingest / daily / benchmark / purge 各コマンド
```

#### 必須インターフェース定義

| Port | 役割 | モック実装 | 本番実装（差し替え先） |
|---|---|---|---|
| `EventSource` | 生イベント（`feedback` / Judge生評価）の読み込み。`llm_invocation` は読まない（本文は取り込みの前に `contents` に入り、`ContentStore` で読む） | `LocalFileEventSource` | Ingest（既存基盤）が保存したデータの読み出し |
| `IngestLedger` | `trace_id` + `timestamp` の冪等性キーによる重複排除 | `SQLiteIngestLedger` | DynamoDB Conditional Write |
| `EvaluationRepository` | 集計用DB：スコア・QC別スコア・判定理由の保存、期間・基準日指定での取得、90日超の削除（D6） | `SQLiteEvaluationRepository` | DynamoDB |
| `FeedbackRepository` | 人間評価の保存と、`product_id + message_id` による評価との結合取得、90日超の削除（D6） | `SQLiteFeedbackRepository` | DynamoDB |
| `BenchmarkRepository` | ベンチマーク用DB：基準スコアの保存、回帰テスト用の抽出（`trace_id` の一覧を任意で指定できる。D-31）、90日超データの削除、回帰結果の保存 | `SQLiteBenchmarkRepository` | DynamoDB |
| `ContentStore` | 仮名化済み入出力テキストの読み出し（**読み取り専用**） | `SQLiteContentStore` | S3（既存基盤・90日TTL） |
| `JudgeClient` | ベンチマーク対象コンテンツをJudgeに送り生評価を得る | `FixtureJudgeClient`（事前用意した生評価を返す） | Judge LLM 呼び出し |
| `Notifier` | アラート通知の出力 | `ConsoleNotifier` | Slack |
| `AlertRepository` | 発火したアラートの履歴：実行ごとの追記保存（実行 ID・そのときの閾値付き。アラートが0件の実行も `alert_runs` に記録する）、期間指定での取得（日ごとに最新の実行の分）、90日超の削除（D6） | `SQLiteAlertRepository` | DynamoDB |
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
| `llm_invocations.jsonl` | 対話ログ（`event_type: llm_invocation`）。`content.input_text` / `output_text` を含める。取り込み（ingest）の**前に**、スモーク・テストの準備処理が既存基盤の S3 相当の `contents` に格納する（評価の基準日を回答日時で決めるため、ベンチマーク回帰で読み出すため）。取り込みでは読まない |
| `judge_results.jsonl` | Judge生評価結果（暫定スキーマ準拠） |
| `feedbacks.jsonl` | 人間評価フィードバック（`thumbs_up` / `thumbs_down`, コメント） |
| `benchmark_judge_results.jsonl` | ベンチマーク回帰（`judge_change`）用の「新しい Judge モデル/プロンプト」想定の生評価（`FixtureJudgeClient` が返す値） |
| `invalid/` | スキーマ違反・重複イベント（`EventSource` が弾いて `rejected()` で返し、取り込みのまとめに件数が出ることの確認用） |

**データ条件**

* 識別子は正本の形式に従うこと（`trace_id` は `{product_id}_{feature_id}_{ULID}`（feature_id は機能単位の識別子で、省略すると `{product_id}_{ULID}`）、`timestamp` は UTC の `Z` 付き ISO 8601）。日次の基準日判定は JST に変換して行うため、**UTC と JST で日付がまたがるイベント**（例: `2026-11-10T16:30:00Z` = JST 11/11 01:30）を含めること。
* 移動平均の算出に必要な期間として、基準日（昨日）から遡って **14日分**（基準日〜13日前。docs/design/03-core-functions.md F5・D-2）のデータを用意すること（15日分あっても問題はない）。
* 正規化・ハードゲート・異常検知の各分岐を網羅するよう、以下のシナリオを意図的に含めること。

| 区分 | 含めるデータ |
|---|---|
| 正規化 | 三値（`OK`/`warning`/`critical`）。五段階（`1`〜`5`）は1つの Config で扱える形式が1つなので通しのデータには入れず、単体テストで確かめる（全ラベルの正規化・1件スコア化・Config 検証。形式が効くのは正規化だけで、下流は三値の通しのテストで保証される: D-34） |
| ハードゲート | 算出対象QCで `critical`（または `1`）→ 総合0.0 になるケース／**算出対象外（`false`）のQCだけが0.0** でハードゲートが発動しないケース |
| 減点合算 | 設計概要の算出例（QC1つ中程度劣化→2.0、2軸同時劣化→0.0、3軸軽微劣化→2.5）を再現するケース |
| ①最低許容ライン割れ | 7日間移動平均が 3.2 を下回る期間 |
| ②漸減 | 単日の急落はないが、前週比で −0.3 以下に下がる期間 |
| ③急落 | 一昨日までは正常で、昨日の日次スコアだけが −0.3 以下に落ちる日 |
| ④突発事故 | 昨日の即0点率が 3% を超える日 |
| エッジケース | **有効件数0件の日**（③④スキップ、①②は7日間合計で算出）／複数アラートの同時発火 |
| 人間フィードバック | 原因切り分けの3パターン（スコア低下×人間評価低下、スコア高×人間評価低、アラート多発×人間評価変化なし）／対応する評価が存在しないフィードバック（集計・レポートには出ないのが正しい挙動。件数を取り込みのまとめに出す。期待値表に明記する: D-34）／`trace_id` の無い 👎（捨てずに `feedback#{product_id}/{message_id}#{timestamp}` のキーで取り込まれ、`message_id` で評価に結合される: D-29） |
| 取り込み | 同一イベントの重複（台帳で除かれ、重複件数が出る）、スキーマ違反イベント（`EventSource` が弾き、理由ごとの件数が出る）、本文の無い生評価（基準日は評価日時で代わり、`missing_content` の件数が出る: D-27） |
| スコア算出エラー | Config と形式が違う生評価、Config に無い QC、算出対象 QC の欠け、算出対象外 QC の欠け（エラーにならず None で保存されること）、未定義のラベル（各1件以上）。算出対象 QC が1つも無い Config は起動時の検証で `ConfigError` になり取り込みが始まらないので通しのデータには入れず、`NO_ELIGIBLE_QC` は単体テストで確かめる（D-34） |
| ベンチマーク（テストセット） | 10件: **陽性3件・陰性3件・偽陽性2件・偽陰性2件**（正常系5件・劣化系5件）。v1 → v2 の差分でこの4パターンが出るようにする（正常系なのに差分がちょうど −0.3 の件、劣化系なのに −0.29 にとどまる件を含める。この2件を同時に作るため、v2 はマッピングと重みの両方を変える: D-45）。期待値表に `trace_id` ごとに期待するパターンを書き、そのラベルが付いた10件を `trace_id` で抽出して回帰に流す（D-41） |
| プロダクト | 2プロダクト以上（プロダクトごとに集計・レポートが分かれることの確認用） |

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

#### 集計用DB（90日保持）

| テーブル | 主な項目 |
|---|---|
| `ingested_events` | `idempotency_key`(PK, `event_type#trace_id#timestamp`), `event_type`, `ingested_at` — 重複排除用 |
| `evaluations` | 下表 |
| `feedbacks` | `idempotency_key`(UNIQUE), `product_id`, `message_id`, `trace_id`（NULL可）, `rating`, `comment`, `category`, `timestamp_utc`, `target_date_jst` |
| `benchmark_runs` | `run_id`, `trace_id`, `product_id`, `kind`（`config_change` / `judge_change`）, 基準スコア（調整後・フラット）, 新スコア（調整後・フラット）, 差分（調整後。デグレ判定に使う）, フラットの差分（切り分け用）, `base_config_version`, `new_config_version`, `new_judge_model_id` / `new_judge_prompt_version`（`judge_change` のときだけ）, `executed_at_utc` |
| `alerts` | `run_id`, `executed_at_utc`, `product_id`, `target_date_jst`, `kind`（4基準）, `value`, `threshold`, `message`, そのときの閾値（`DetectionConfig` の値） — 日次の実行ごとに**追記**する（置き換えない）。PK は (`run_id`, `product_id`, `target_date_jst`, `kind`)。レポートには（基準日, プロダクト）ごとに最新の実行の分を出す（D-36）。最新の実行は `alert_runs` で決める（D-44） |
| `alert_runs` | `run_id`, `product_id`, `target_date_jst`, `executed_at_utc`, そのときの閾値（`DetectionConfig` の値） — 日次の実行ごとに、アラートが0件でも1行追記する。PK は (`run_id`, `product_id`, `target_date_jst`)。（基準日, プロダクト）ごとに `executed_at_utc` が最大の行を「最新の実行」とし、その `run_id` の `alerts` を出す（0件ならアラートなし）（D-44） |

* 評価・フィードバック・アラート履歴（`alerts`・`alert_runs`）・重複排除の台帳（`ingested_events`）・回帰結果（`benchmark_runs`）は **90日超のデータを削除** する（D6）。ベンチマーク用DBと同じ基準日で消す（docs/design/design-notes.md D-97。実装までは、評価・フィードバック・アラート履歴は1年（366日）で消し、`ingested_events`・`benchmark_runs` は消さない）。

`evaluations` の必須カラム:

* **識別子**: `trace_id`（評価主軸, PK）, `message_id`, `product_id`, `idempotency_key`（UNIQUE）
* **時刻**: `evaluated_at_utc`（元のタイムスタンプ）, `target_date_jst`（基準日判定用のJST日付 `YYYY-MM-DD`、インデックス付与）
* **スコア**: `adjusted_score`（Config適用後・監視/アラート用）, `flat_score`（全軸重み1.0・過去比較用）, `hard_gate_triggered`（即0点フラグ）, `adjusted_score_unclamped` / `flat_score_unclamped`（減点合算の計算値を 0.0 の下限で止める前の値。負もあり。即0点のときは NULL。レポートで本来の値を見せるため）
* **QC別データ（JSONカラム）**: `qc_raw_labels`（Judge生ラベル）, `qc_scores`（正規化後 0.0〜4.0。Config の全 QC を持ち、生評価に無い QC は null）, `qc_reasons`（判定理由）, `qc_eligible`（算出対象フラグのスナップショット）
* **バージョン**: `config_version`（適用Config）, `judge_output_format`（Judge の出力形式。`config_change` で生評価を組み直すため: F8）, `judge_model_id`, `judge_prompt_version`, 評価対象の `model_id`, `prompt_version`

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

* **キー構造**: `config_version` / `judge_output_format` / `normalization` / `defaults.eligible`・`defaults.weights` / `products.<product_id>.eligible`・`weights`（例は [docs/design/03-core-functions.md](../design/03-core-functions.md) 3-4）。QC の一覧は `defaults.eligible` のキーで決まる。
* **プロダクトごとの上書き**: Step2（算出対象フラグ）と Step3（重み）は、全プロダクト共通の既定値（`defaults`）と、プロダクトごとの上書き（`products.<product_id>`）を持てる。上書きの無いプロダクトは既定値を使う（プロダクトの一覧を設定に持たないため、新しいプロダクトは設定なしで動く）。Step1（正規化マッピング）は全プロダクト共通。`config_version` はファイル全体で1つ。
* 読み込み時の検証ルール: [docs/design/03-core-functions.md](../design/03-core-functions.md) 3-4 の規則に従う（規則の正本は3章）。主なもの: マッピング値が 0.0〜4.0 の範囲内で小数第1位までであること（第2位以降はエラー）、全QCに対象フラグと重みが定義されていること、重みが正の数で小数第1位までであること（第2位以降はエラー。プロダクトの上書きも同じ）。
* **評価軸は「追加のみ」**: QC IDの削除・改名は禁止し、使わなくなった軸は `false` で無効化する（過去データとの比較分断を防ぐため）。
* フラットスコアは Config の重みに関係なく全軸 `1.0` で算出する（Step2の算出対象フラグは適用する）。
* 減点合算の結果は **0.0 を下限として止める**（例: 2軸が 1.0 だと計算値は −5.0 → 0.0）。止める前の値も保存する。
* ハードゲートが発動したら、調整後スコアと **フラットスコアの両方を 0.0** にする。
* 純粋関数の分け方と入出力は [docs/design/design-notes.md](../design/design-notes.md) 5章。
* ベンチマーク回帰（`config_change`）の比較用に、`config_version` だけでなく中身も v1 と異なる `configs/adapter_config_v2.yaml` を用意する。v2 では **正規化マッピング（`warning` の値）と重み（プロダクトの上書きを含む）の両方を変える**。どちらか片方だけでは、差分がちょうど −0.30 の件と −0.29 の件を同時に作れないため（D-45。例: `warning` を 2.0 → 2.5 にし、warning の付いた QC の重みの和を 1.2 → 2.4 にした件は差分 −0.30、0.7 → 1.5 にした件は −0.2875 で丸めて −0.29）。

#### 異常検知設定（`configs/detection_config_v1.yaml`）

閾値は設計概要上「仮説値」のため、コードに埋め込まず別ファイルで管理する（変換アダプタとは目的が異なるため分離）。

| 項目 | 既定値 |
|---|---|
| ①最低許容ライン割れ：昨日を含む7日間移動平均 [B] < | 3.2 |
| ②漸減：[B] − 前週の7日間移動平均 ≤ | −0.3 |
| ③急落：昨日の日次スコア [A] − 一昨日までの7日間移動平均 [C] ≤ | −0.3 |
| ④突発事故：昨日の即0点率 > | 0.03 |
| ベンチマークのデグレ：新スコア − 基準スコア ≤ | −0.3 |
| 日次レポートに載せる回帰結果の期間 | 90日 |
| 移動平均の窓幅 | 7日 |
| ベンチマーク用DBの保持期間 | 90日 |
| 評価・フィードバックの保持期間 | 90日（D6・D-97。ベンチマーク用DBと1つの日数にまとめる。実装までは1年＝基準日から数えて366日分を残す: D-81） |
| 基準タイムゾーン | `Asia/Tokyo` |

* キーは `floor`（①）/ `gradual_threshold`（②）/ `sudden_threshold`（③）/ `hard_gate_rate_threshold`（④）/ `degrade_threshold` / `benchmark_report_days` / `window_days` / `pool_retention_days` / `retention_years` / `timezone`（上の表の順）。

* 移動平均は「対象期間のスコア合計 ÷ 対象期間の有効件数」で算出する（日次平均の平均ではない）。
* 閾値との比較は、比べる値の小数第3位を四捨五入して小数第2位にしてから行う（④の即0点率は百分率にしてから丸める）。保存する値は丸めない。
* 判定に使うスコアはすべて **調整後スコア** とする。
* 人間bad率は `thumbs_down` の件数 ÷ 人間評価の総件数（レポート用の指標。4つの検知基準には使わない）。人間評価が0件の日は値なしとする。
* レポートは原因の切り分け3パターンを人が見分けられる中身にする（自動判定はしない）: 直近14日の日別推移（日次スコア・人間bad率・件数・即0点率・QCごとのスコア・発火したアラート）、thumbs_down の付いた評価の一覧（スコアの高い順。QCごとのスコア・判定理由・コメント付き）、回帰結果（90日分。`judge_change` は注記付き）。詳細は [docs/design/design-notes.md](../design/design-notes.md) 6-6 D-15。
* 算出対象の QC が1つも無い Config・生評価の組み合わせはスコア算出エラー（`NO_ELIGIBLE_QC`）とする。
* スコア算出で Config と合わない Judge 生評価（形式違い・未定義の QC・算出対象 QC の欠け・未定義のラベル）はエラーとして値で返し、その件は保存しない。エラーの種類は [docs/design/design-notes.md](../design/design-notes.md) 6-6 D-10。

---

### 前準備⑤：期待値表（テストオラクル）の作成

ダミーデータで「正しく動いた」と判定できるよう、`data/mock_input/expected/` に期待値を用意し、`unittest` から参照する。

* 一件ごとのスコア: 代表ケースの `adjusted_score` / `flat_score` / `hard_gate_triggered` / `adjusted_score_unclamped` / `flat_score_unclamped`（下限 0.0 で止まるケース、即0点でフラットスコアも 0.0 になるケースを含める）
* 日次集計: 指定基準日における [A] 日次スコア・即0点率・人間bad率、[B]、[C]、前週7日間移動平均
* 異常検知: 指定基準日ごとに発火すべきアラート種別（①〜④）とスキップされるべき判定
* ベンチマーク: `config_change` の10件それぞれについて、`trace_id`・期待するパターン（陽性・陰性・偽陽性・偽陰性。ここから正解ラベルの正常系 / 劣化系も分かる）・基準スコアと新スコアの差分（v1 → v2。調整後）・フラットの差分（参考。D-30）・デグレ判定（差分 ≤ −0.3）。このパターンのラベルで10件を抽出する（D-41）。4パターンの期待件数（3・3・2・2）とフラットの平均差分も書く。`judge_change` は経路が通ること（件数・スキップ件数）だけを期待値にする
* 次の DoD の期待値は、ここではなく **単体テストを設計するときに書く**（D-46）: DoD-1-b（QC を足しても通る）、DoD-5-a（レポートの表の中身）、DoD-5-b（回帰の結果が日次レポートに載る）、DoD-6-a-2（90日を過ぎたテストセットが消える。どの日付の列で数えるかも、このとき決める）
* 単体テスト要件（コアの純粋関数。5文書・398ケース。期待値はこの文書のケースから作る。DoD との対応と洗い出しの完了条件は [docs/test/README.md](../test/README.md)）:
  * 総合品質スコア化（正常系・ハードゲート）: [docs/test/unit_test_scoring.md](../test/unit_test_scoring.md)
  * 減点合算計算・フラットスコア: [docs/test/unit_test_penalty_flat.md](../test/unit_test_penalty_flat.md)
  * Config の検証・変換ステップ・1件スコア化のエラー: [docs/test/unit_test_conversion_config.md](../test/unit_test_conversion_config.md)
  * 日次集計・劣化検知: [docs/test/unit_test_aggregation_detection.md](../test/unit_test_aggregation_detection.md)
  * ベンチマーク検証・キャリブレーション・レポート生成・その他: [docs/test/unit_test_benchmark_report.md](../test/unit_test_benchmark_report.md)

---

## 3. 完成の定義（前準備のDoD）

* [ ] `core` が何も import しておらず（`ports`・`adapters`・外部I/Oのどれにも依存しない。2章 R1）、Portごとにモック実装が1つ以上存在する
* [ ] 正本スキーマ5種が配置され、ダミーデータの正常系が全件検証を通過し、`invalid/` が全件弾かれる
* [ ] ダミーデータが前準備②の網羅シナリオ表をすべて満たしている
* [ ] `src/genai_quality_monitor/adapters/mock/schema.sql` で2層のテーブルが作成でき、QC別データがJSONカラムで保持される
* [ ] Config YAML 3つ（変換アダプタ v1・v2、異常検知）が検証ルールを満たして読み込める
* [ ] テストセットから `config_change` と `judge_change` の両方の回帰が実行できる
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
| 追加 | ベンチマーク回帰を `config_change`（本体）と `judge_change`（経路確認のみ）の2種類に整理。`benchmark_runs` に `kind`・新旧 `config_version` を追加し、新モデル版を Judge のモデル・プロンプト版と明記 | スコープ「新旧Config比較」「テストセット管理（ベンチマーク回帰の土台）」と、Judge 推論は対象外という条件を両立させるため。詳細は [docs/design/design-notes.md](../design/design-notes.md) 4章 |
| 追加 | 比較用の変換アダプタ Config v2 | `config_change` の期待値を作るため |
| 追加 | 減点合算の下限 0.0、即0点のときのフラットスコア 0.0、下限で止める前の値（`*_unclamped`）の保存 | 計算式が負になり得るため。レポートで本来の値と各QCスコアを見せるため |
| 追加 | レポートの中身（原因の切り分け3パターン用）、`NO_ELIGIBLE_QC` エラー、回帰結果に `judge_change` を注記付きで載せる | 未決事項 U5'・U6'・U7' を決めたため（docs/design/design-notes.md 6-6 D-15〜D-17） |
| 追加 | `AlertRepository` Port と `alerts` テーブル | レポートで「アラート多発」を見せるため（docs/design/design-notes.md 6-6 D-18） |
| 修正 | CLI を `ingest / daily / benchmark / purge` の4つに整理（`score` を `ingest` に統合） | D9（取り込み時にスコア確定）と合わせるため |
| 追加 | 変換アダプタ Config に、算出対象フラグ・重みのプロダクトごとの上書き（既定値＋上書き） | 重みはプロダクトごとに決めるもので、新しいプロダクトを設定なしで動かすため |
| 追加 | テストセット10件（正常系7・劣化系3）と4パターンの期待値、プロダクトをデータから決める方針 | 未決事項 U8・U10 を決めたため（docs/design/design-notes.md 6-6） |
| 追加 | デグレ閾値 −0.3、人間bad率の定義、回帰結果のレポート期間 90日、スコア算出エラーの種類 | 未決事項 U1・U3・U6・U7 を決めたため（docs/design/design-notes.md 6-6） |
| 追加 | `core/config_validation.py`・`core/rounding.py`。閾値との比較は小数第2位に四捨五入してから（率は百分率で）。生評価に無い QC は None で残し、算出対象なら `MISSING_QC`（Judge に約束を課さない）。「1年」はカレンダーで計算 | コアの純粋関数の仕様を決めたため（docs/design/design-notes.md 6-6 D-20） |
| 追加（実装時） | `EventSource.read()` は詰め替え済みの値（`FeedbackRecord` / `RawJudgeResult`）と冪等性キーを返す。評価の基準日は回答日時（`ContentStore`）。`ScoringError` の件は台帳に記録しない。`benchmark_runs` に `product_id`、`evaluations` に `judge_output_format` を足し、回帰結果を期間・プロダクトで読むメソッドを足す。現在時刻・`run_id` は cli が決める | 呼び出しフローを決めたため（docs/design/design-notes.md 6-6 D-21、docs/design/03-core-functions.md 3-13-8） |
| 追加 | 正規化マッピングの値と重みは小数第1位まで（Config 検証）。総合品質スコア化の単体テスト要件を `docs/test/` に置く | ハードゲートの境界（0.0 と 0.1）を決めるため（docs/design/design-notes.md 6-6 D-22） |
| 追加 | エラーの種類・値・文言を固定してテストする（`CoreInputError` を新設）。Config 検証の細部（必須キー・整数・bool・閾値の桁数・`timezone`） | 単体テスト要件を作る中で見つかった未確認を決めたため（docs/design/design-notes.md 6-6 D-24） |
| 追加 | `usecases/`（ingest・daily・benchmark・purge の main）を cli から分ける | 本番では Lambda の入口から同じ main を呼ぶため（ADR 0001 R2・R3）。cli は組み立て役だけにする（docs/design/design-notes.md 6-6 D-19） |
| 修正 | `core/adapter.py` → `core/conversion.py` | 変換ステップはコアの業務ルールで、ヘキサゴナルの「アダプタ」とは別物のため |
| 修正 | 本文（`llm_invocation`）は取り込みの前に準備処理が `contents` に注入する。取り込み・`EventSource` は本文を扱わない。本文が無く評価日時で基準日を代えた件は取り込みのまとめに件数を出す | 本文が生評価より後に入ると評価の基準日を取り違え、取り込み後には直らないため。`ContentStore` は読み取り専用（R4・D5）（docs/design/design-notes.md 6-7 D-27、レビュー P1） |
| 修正 | `ingest/` フォルダを削り、スキーマ検証と冪等性キーを作れないイベントの除外は `EventSource` の実装が行う（`rejected()` で返す）。main は件数を取り込みのまとめに出す | 層（core・ports・adapters・usecases・cli）に `ingest/` の置き場所が無く、弾いた件が数えられないと検知の物差しが黙ってずれるため（docs/design/design-notes.md 6-7 D-28、レビュー P2） |
| 修正 | `trace_id` の無い `feedback` のキーを `feedback#{product_id}/{message_id}#{timestamp}` と明記し、3章でも捨てずに拾う | 3章だけが ADR 0001 と食い違い、`trace_id` の無い 👎 が黙って消えていたため（docs/design/design-notes.md 6-7 D-29、レビュー P3） |
| 修正 | 回帰結果に調整後スコアの差とフラットスコアの差を両方持たせ、デグレ判定は調整後スコアの差で行う | 差分がどのスコアの差か決まっておらず、どちらを取るかで判定が変わるため。2つ並べれば重みとマッピングの影響を1回で切り分けられる（docs/design/design-notes.md 6-7 D-30、レビュー P4） |
| 修正 | `sample_pool` に `trace_id` の一覧を任意で渡せる引数を足し、期待値表の10件を指定して回帰に流す | 新しい日付順の抽出だけでは、用意した10件ではない件が選ばれ、4パターンを確かめられないため（docs/design/design-notes.md 6-7 D-31、レビュー P5） |
| 修正 | 閾値と比べる差は、2つの値を `Decimal` にしてから引いて丸める（`diff_for_compare`） | float で引いてから丸めると、10進で同じ差でも値の組み合わせで境界の判定が変わるため（docs/design/design-notes.md 6-7 D-32、レビュー P6） |
| 修正 | 回帰のまとめを `run_id` × `product_id` で出す。`judge_change` は基準スコアの `config_version` が今の Config と同じ件だけ比べる | 実行直後のまとめとプロダクト別レポートで判定が食い違い、`judge_change` の差分に Config の変更分が混ざっていたため（docs/design/design-notes.md 6-7 D-33、レビュー P7） |
| 修正 | 網羅シナリオから五段階と「算出対象 QC が1つも無いプロダクト」を外して単体テストに回し、対応する評価が無い 👎 は「出ないのが正しい」と期待値表に明記する | 3章の仕様では通しのテストデータで作れない・期待値が書けないシナリオがあり、テストが通っても DoD を満たしたと言えなかったため（docs/design/design-notes.md 6-7 D-34、レビュー P8） |
| 修正 | アラート履歴を（基準日, プロダクト）単位の置き換えから、実行ごとの追記（実行 ID・そのときの閾値付き）に変える。表示は最新の実行の分 | 閾値を変えた後に過去日を再実行すると当時のアラートが消え、閾値の調整が改善になったかを追えなかったため（docs/design/design-notes.md 6-7 D-36、レビュー P10） |
| 修正 | 1つの `trace_id` に評価は1件と明記し、2件目は再評価のエラーとして数えて台帳に記録する。thumbs_down の一覧に、同じ人間評価が付いた行数の列を足す | 再評価が黙って捨てられ、1つの `message_id` に評価が複数あると同じ 👎 が何行も並んで件数を見誤るため（docs/design/design-notes.md 6-7 D-37、レビュー P11） |
| 追加 | 前提・運用ルール9件を明記（上書きのプロダクト名の打ち間違いは main が警告、④の閾値は整数パーセント、float のラベルはエラーのまま、Config の版の上げ忘れは運用ルール、比較は同じ `config_version` の範囲、版の境目をレポートに出す、判定理由の保持は本番前に決める、スコア化エラーは件数で見る、版はファイル全体で1つ） | 前提が書かれていないと、後から読んだ人がスコアや判定の意味を取り違えるため（docs/design/design-notes.md 6-7 D-38、レビュー P12） |
| 修正 | 3章を正として書き残しを直す（型名を `RawJudgeResult` / `ScoredJudgement` / `DailyAggregate` に、依存の向きと層を2章の5段に、`benchmark_runs.product_id`・`evaluations.judge_output_format` をテーブル定義に、ブロック表の崩れ、`schema.sql` の場所、データは14日分、検証ルールは3章 3-4 を参照）。付録の行の順を直す | 規則の正本を3章1か所にし、要件と食い違う記述を根拠に誤った設計判断をしないため（レビュー P13） |
| 追加 | 日次レポートの回帰結果に、フラットの平均差分を参考として並べる（判定は調整後の差のまま） | フラットスコアに影響しないはずの変更（重みだけの変更など）で、実際に影響が出ていないかを確かめられるようにするため（docs/design/design-notes.md 6-7 D-40。旧 U15） |
| 修正 | テストセット10件の内訳を、正常系7・劣化系3から、陽性3・陰性3・偽陽性2・偽陰性2 に変える。期待値表に期待するパターンを書き、そのラベルの付いた10件を `trace_id` で抽出する | 4パターンを各2件以上にして、1件だけの偶然で検証が通らないようにするため（docs/design/design-notes.md 6-7 D-41。旧 U16 のうちプロトタイプの分） |
| 修正 | `judge_change` は、基準スコアを保存済みの生評価から今の Config で計算し直して比べる（版の違う件をスキップしない） | Config と同時に Judge を見直す運用がありうるため。版の違う件をスキップすると、Config を変えた直後に比べる件が残らない（docs/design/design-notes.md 6-7 D-42。旧 U17、D-33 の一部を変更） |
| 修正 | 設計概要の DoD-6-a を「基準スコアを含むテストセットがベンチマーク用DBにあり、本文は `ContentStore` から読める」に直す | DoD の「元コンテンツ…がベンチマーク用DBに」が D5（ベンチマーク用DBは基準スコアだけ）と食い違っていたため（docs/design/design-notes.md 6-7 D-43） |
| 修正 | `alert_runs` テーブルを足し、アラートが0件の実行も記録する。（基準日, プロダクト）ごとの最新の実行は `alert_runs` の実行日時で決める | `alerts` の PK に `kind` が入るため0件の実行が残らず、閾値を変えて再実行しアラートが消えたときに、前の実行が最新として表示されてしまうため（docs/design/design-notes.md 6-7 D-44。旧 U21） |
| 修正 | v2 の Config は、正規化マッピングと重みの両方を変える | 片方だけでは、差分がちょうど −0.30 の件と −0.29 の件を同時に作れず、偽陽性・偽陰性の境界の件がそろわないため（docs/design/design-notes.md 6-7 D-45） |
| 追加 | DoD-1-b・5-a・5-b・6-a-2 の期待値は、単体テストを設計するときに書くと明記する | 期待値表にも単体テストの方針にも書かれておらず、照合で「確かめる手段が無い」と出たため（docs/design/design-notes.md 6-7 D-46） |
| 修正 | Ports の説明と前準備の DoD の1行目を、「Core はポートも含めて何も import しない」向きに直す | 「Core が外部と通信するための抽象クラス」「`core` が `ports` 以外の外部I/Oに依存しておらず」が、コアがポートを使うように読め、2章 R1 と逆だったため（docs/design/02-hexagonal-architecture.md R1、レビュー P13 の照合） |
| 修正 | `judge_change` は従来の Config（基準スコア）と最新の Config（新しい Judge の生評価）を受け取る。最新を省けば従来の Config を両方に使う | Judge の切り替えで出力形式が変わると、Config 1つでは新しい生評価が `FORMAT_MISMATCH` になり比べられないため（docs/design/design-notes.md 6-22 D-95。D-42 の一部を変更） |
| 修正 | 本システムが持つデータの保持期間を、すべて90日にそろえる（評価・フィードバック・アラート履歴を1年から90日へ。`ingested_events`・`benchmark_runs` も90日で消す） | 基盤ADRの1年は削除の上限で、残す義務ではない。本文が90日で消えるとメタデータを長く残す意味は薄く、自由記述のコメントや判定理由を含むため（docs/design/design-notes.md 6-24 D-97） |
