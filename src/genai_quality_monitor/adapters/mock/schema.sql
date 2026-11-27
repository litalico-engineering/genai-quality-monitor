-- 品質劣化検知モック用 SQLite DDL（ADR 0001 優先）
--
-- テーブルの持ち主で2つに分かれる:
--   [既存基盤が持つ・本システムは読むだけ]  contents（本番: S3 入出力テキスト・90日TTL）
--   [本システムが持つ]                      それ以外（本番: 本システム用の DynamoDB テーブル）
-- 保持期間（ADR 0001）: メタデータ1年、入出力テキスト90日。モックでは purge_before で削除する。
-- QC別の値はすべて JSON カラムで持ち、QC-06 以降の追加でスキーマを変えない。
-- 日時は UTC の ISO 8601 文字列、基準日は JST の YYYY-MM-DD 文字列。

PRAGMA foreign_keys = ON;

------------------------------------------------------------
-- 既存基盤が持つデータのモック（本システムからは読むだけ）
------------------------------------------------------------

-- 仮名化済みの入出力テキスト（本番: Ingest が S3 に保存。90日TTL）
CREATE TABLE IF NOT EXISTS contents (
    trace_id         TEXT PRIMARY KEY,
    product_id       TEXT NOT NULL,
    message_id       TEXT,
    model_id         TEXT,
    prompt_version   TEXT,
    input_text       TEXT,
    output_text      TEXT,
    is_truncated     INTEGER NOT NULL DEFAULT 0 CHECK (is_truncated IN (0, 1)),
    timestamp_utc    TEXT NOT NULL,
    target_date_jst  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_contents_date ON contents (target_date_jst);

------------------------------------------------------------
-- 集計用DB（本システムが持つ・1年保持）
------------------------------------------------------------

-- 重複排除用の取り込み台帳（冪等性キー = event_type#trace_id#timestamp）
CREATE TABLE IF NOT EXISTS ingested_events (
    idempotency_key  TEXT PRIMARY KEY,
    event_type       TEXT NOT NULL,
    ingested_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS evaluations (
    trace_id              TEXT PRIMARY KEY,  -- 評価主軸
    message_id            TEXT,
    product_id            TEXT NOT NULL,
    idempotency_key       TEXT NOT NULL UNIQUE,
    evaluated_at_utc      TEXT NOT NULL,
    target_date_jst       TEXT NOT NULL,     -- 基準日判定用
    adjusted_score        REAL NOT NULL CHECK (adjusted_score BETWEEN 0.0 AND 4.0),
    flat_score            REAL NOT NULL CHECK (flat_score BETWEEN 0.0 AND 4.0),
    hard_gate_triggered   INTEGER NOT NULL CHECK (hard_gate_triggered IN (0, 1)),
    -- 減点合算の計算値（0.0 の下限で止める前・負もあり）。即0点のときは NULL
    adjusted_score_unclamped  REAL CHECK (adjusted_score_unclamped <= 4.0),
    flat_score_unclamped      REAL CHECK (flat_score_unclamped <= 4.0),
    qc_raw_labels        TEXT NOT NULL CHECK (json_valid(qc_raw_labels)),
    qc_scores             TEXT NOT NULL CHECK (json_valid(qc_scores)),
    qc_reasons            TEXT NOT NULL CHECK (json_valid(qc_reasons)),
    qc_eligible           TEXT NOT NULL CHECK (json_valid(qc_eligible)),
    config_version        TEXT NOT NULL,
    judge_model_id        TEXT,
    judge_prompt_version  TEXT,
    model_id              TEXT,              -- 評価対象（回答側）のモデル
    prompt_version        TEXT,
    created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_evaluations_date
    ON evaluations (product_id, target_date_jst);
CREATE INDEX IF NOT EXISTS idx_evaluations_message
    ON evaluations (product_id, message_id);

-- 人間評価（スコアには混ぜない）
CREATE TABLE IF NOT EXISTS feedbacks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key  TEXT NOT NULL UNIQUE,
    product_id       TEXT NOT NULL,
    message_id       TEXT NOT NULL,          -- フィードバック主軸
    trace_id         TEXT,
    rating           TEXT NOT NULL CHECK (rating IN ('thumbs_up', 'thumbs_down')),
    comment          TEXT,
    category         TEXT,
    timestamp_utc    TEXT NOT NULL,
    target_date_jst  TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_feedbacks_message
    ON feedbacks (product_id, message_id);
CREATE INDEX IF NOT EXISTS idx_feedbacks_date
    ON feedbacks (product_id, target_date_jst);

-- 評価と人間評価の参照用ビュー（product_id + message_id で LEFT JOIN）
CREATE VIEW IF NOT EXISTS v_evaluation_with_feedback AS
SELECT
    e.trace_id,
    e.product_id,
    e.message_id,
    e.target_date_jst,
    e.adjusted_score,
    e.flat_score,
    e.hard_gate_triggered,
    e.qc_scores,
    f.idempotency_key  AS feedback_idempotency_key,
    f.rating           AS feedback_rating,
    f.comment          AS feedback_comment
FROM evaluations e
LEFT JOIN feedbacks f
    ON f.product_id = e.product_id
   AND f.message_id = e.message_id;

-- ベンチマーク回帰の実行結果
CREATE TABLE IF NOT EXISTS benchmark_runs (
    run_id                    TEXT NOT NULL,
    trace_id                  TEXT NOT NULL,
    kind                      TEXT NOT NULL CHECK (kind IN ('config_change', 'judge_change')),
    base_adjusted_score       REAL NOT NULL,
    new_adjusted_score        REAL NOT NULL,
    diff                      REAL NOT NULL,
    base_config_version       TEXT NOT NULL,
    new_config_version        TEXT NOT NULL,
    new_judge_model_id        TEXT,  -- judge_change のときだけ
    new_judge_prompt_version  TEXT,  -- judge_change のときだけ
    executed_at_utc           TEXT NOT NULL,
    PRIMARY KEY (run_id, trace_id)
);

-- 発火したアラートの履歴（1年保持）。日次の再実行では (基準日, プロダクト) 単位で置き換える
CREATE TABLE IF NOT EXISTS alerts (
    product_id       TEXT NOT NULL,
    target_date_jst  TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('below_floor', 'gradual_decline', 'sudden_drop', 'hard_gate_spike')),
    value            REAL NOT NULL,
    threshold        REAL NOT NULL,
    message          TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (product_id, target_date_jst, kind)
);

------------------------------------------------------------
-- ベンチマーク用DB（直近プール・本システムが持つ・90日保持）
-- 本文は持たず、基準スコアだけを持つ。本文は contents（既存基盤）から読む。
------------------------------------------------------------

CREATE TABLE IF NOT EXISTS benchmark_pool (
    trace_id             TEXT PRIMARY KEY,
    message_id           TEXT,
    product_id           TEXT NOT NULL,
    model_id             TEXT,
    prompt_version       TEXT,
    base_adjusted_score  REAL NOT NULL,
    base_flat_score      REAL NOT NULL,
    base_qc_scores       TEXT NOT NULL CHECK (json_valid(base_qc_scores)),
    config_version       TEXT NOT NULL,
    stored_at_utc        TEXT NOT NULL,
    target_date_jst      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_benchmark_pool_date
    ON benchmark_pool (target_date_jst);
