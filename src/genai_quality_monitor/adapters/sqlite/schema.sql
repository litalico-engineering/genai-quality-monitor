-- 列の意味は docs/notes/dev-policy-2026-12-late/test-cases.md の6節。
-- 日時は UTC で、+00:00 付きの ISO 8601。日付（date_jst）は集計で数える日で、JST の YYYY-MM-DD。

-- 入出力テキスト。基盤の S3 の代わり
CREATE TABLE IF NOT EXISTS contents (
    trace_id     TEXT PRIMARY KEY,
    input_text   TEXT,
    output_text  TEXT
);

-- 入出力テキスト以外と、その置き場所（content_ref）
CREATE TABLE IF NOT EXISTS llm_invocations (
    trace_id        TEXT PRIMARY KEY,  -- 重複を見るキー（R1）
    product_id      TEXT NOT NULL,
    message_id      TEXT,
    model_id        TEXT NOT NULL,
    prompt_version  TEXT,
    input_tokens    INTEGER NOT NULL,
    output_tokens   INTEGER NOT NULL,
    content_ref     TEXT REFERENCES contents (trace_id),  -- content が無ければ空
    timestamp_utc   TEXT NOT NULL,
    date_jst        TEXT NOT NULL
);

-- 評価。1つの trace_id に1行（R5）。LLM呼び出し記録の値も写す（本番の DynamoDB には結合が無いため）
CREATE TABLE IF NOT EXISTS evaluations (
    trace_id                  TEXT PRIMARY KEY,
    product_id                TEXT NOT NULL,
    date_jst                  TEXT NOT NULL,     -- 呼び出しの日（B15）。Judge が評価した日ではない
    adjusted_score            REAL NOT NULL CHECK (adjusted_score BETWEEN 0.0 AND 4.0),
    flat_score                REAL NOT NULL CHECK (flat_score BETWEEN 0.0 AND 4.0),
    hard_gate_triggered       INTEGER NOT NULL CHECK (hard_gate_triggered IN (0, 1)),  -- 即0点なら 1
    adjusted_score_unclamped  REAL,              -- 0.0 で止める前の値。即0点なら空
    flat_score_unclamped      REAL,
    model_id                  TEXT NOT NULL,
    prompt_version            TEXT,
    judge_model_id            TEXT NOT NULL,
    judge_prompt_version      TEXT NOT NULL,
    config_version            TEXT NOT NULL,
    qc_labels                 TEXT NOT NULL,     -- ここから4つは QC ごとの JSON
    qc_reasons                TEXT NOT NULL,
    qc_scores                 TEXT NOT NULL,     -- null は「算出対象から外した」の意味だけ
    qc_eligible               TEXT NOT NULL,
    evaluated_at_utc          TEXT NOT NULL,
    -- 即0点の印・スコア・止める前の値が食い違う行を残さない（P7）
    CHECK ((hard_gate_triggered = 1) = (adjusted_score_unclamped IS NULL)),
    CHECK ((hard_gate_triggered = 1) = (flat_score_unclamped IS NULL)),
    CHECK (hard_gate_triggered = 0 OR (adjusted_score = 0.0 AND flat_score = 0.0)),
    CHECK (adjusted_score_unclamped IS NULL OR adjusted_score = max(0.0, adjusted_score_unclamped)),
    CHECK (flat_score_unclamped IS NULL OR flat_score = max(0.0, flat_score_unclamped))
);

-- 人間フィードバック。対応する LLM呼び出し記録が無くても保存する（R3）
CREATE TABLE IF NOT EXISTS feedbacks (
    feedback_id    TEXT PRIMARY KEY,  -- 重複を見るキー（R2）
    product_id     TEXT NOT NULL,
    message_id     TEXT NOT NULL,
    trace_id       TEXT,              -- LLM呼び出し記録を指すとは限らない。結び付けには使わない（R3）
    rating         TEXT NOT NULL,
    comment        TEXT,
    category       TEXT,
    timestamp_utc  TEXT NOT NULL,
    date_jst       TEXT NOT NULL      -- 付いた日（B14）
);
