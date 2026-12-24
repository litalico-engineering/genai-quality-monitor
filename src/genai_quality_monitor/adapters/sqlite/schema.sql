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
    content_ref     TEXT,              -- contents の trace_id。content が無ければ空
    timestamp_utc   TEXT NOT NULL,
    date_jst        TEXT NOT NULL
);
