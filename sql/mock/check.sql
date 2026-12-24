-- DB の値を期待値と照合する。先に expected.sql を実行しておく。
-- 1つ目の結果は明細、2つ目は件数の集計。

DROP TABLE IF EXISTS temp.checked;
CREATE TEMP TABLE checked AS
WITH actual AS (
    SELECT 'llm_invocations' AS table_name, '' AS key, '行数' AS col, count(*) AS value FROM llm_invocations
    UNION ALL SELECT 'contents', '', '行数', count(*) FROM contents
    UNION ALL SELECT 'evaluations', '', '行数', count(*) FROM evaluations
    UNION ALL SELECT 'feedbacks', '', '行数', count(*) FROM feedbacks
    UNION ALL SELECT 'llm_invocations', trace_id, 'product_id', product_id FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'message_id', message_id FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'model_id', model_id FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'prompt_version', prompt_version FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'input_tokens', input_tokens FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'output_tokens', output_tokens FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'content_ref', content_ref FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'timestamp_utc', timestamp_utc FROM llm_invocations
    UNION ALL SELECT 'llm_invocations', trace_id, 'date_jst', date_jst FROM llm_invocations
    UNION ALL SELECT 'contents', trace_id, 'input_text', input_text FROM contents
    UNION ALL SELECT 'contents', trace_id, 'output_text', output_text FROM contents
    UNION ALL SELECT 'evaluations', trace_id, 'adjusted_score', adjusted_score FROM evaluations
    UNION ALL SELECT 'evaluations', trace_id, 'flat_score', flat_score FROM evaluations
    UNION ALL SELECT 'evaluations', trace_id, 'hard_gate_triggered', hard_gate_triggered FROM evaluations
    UNION ALL SELECT 'evaluations', trace_id, 'date_jst', date_jst FROM evaluations
    UNION ALL SELECT 'evaluations', trace_id, 'model_id', model_id FROM evaluations
    UNION ALL SELECT 'evaluations', trace_id, 'judge_model_id', judge_model_id FROM evaluations
    UNION ALL SELECT 'evaluations', trace_id, 'config_version', config_version FROM evaluations
    UNION ALL SELECT 'feedbacks', message_id, 'product_id', product_id FROM feedbacks
    UNION ALL SELECT 'feedbacks', message_id, 'trace_id', trace_id FROM feedbacks
    UNION ALL SELECT 'feedbacks', message_id, 'rating', rating FROM feedbacks
    UNION ALL SELECT 'feedbacks', message_id, 'comment', comment FROM feedbacks
    UNION ALL SELECT 'feedbacks', message_id, 'category', category FROM feedbacks
    UNION ALL SELECT 'feedbacks', message_id, 'timestamp_utc', timestamp_utc FROM feedbacks
    UNION ALL SELECT 'feedbacks', message_id, 'date_jst', date_jst FROM feedbacks
)
SELECT
    e.no, e.table_name, e.key, e.col,
    e.value AS expected_value,
    a.value AS actual_value,
    -- 行が無いときも値は空になるので、行があることも条件にする。+ は、列の型に合わせた変換を止める
    a.table_name IS NOT NULL AND +e.value IS +a.value AS is_match
FROM temp.expected AS e
LEFT JOIN actual AS a
    ON a.table_name = e.table_name AND a.key = e.key AND a.col = e.col;

SELECT
    table_name AS "表",
    replace(key, 'product-a_chat_01KD7A0000000000000000000', '') AS "記録",
    col AS "列",
    expected_value AS "期待",
    actual_value AS "実際",
    CASE WHEN is_match THEN '一致' ELSE '不一致' END AS "判定"
FROM temp.checked
ORDER BY no;

SELECT
    count(*) AS "照合",
    count(*) FILTER (WHERE is_match) AS "一致",
    count(*) FILTER (WHERE NOT is_match) AS "不一致"
FROM temp.checked;
