-- 架空データ（data/mock_input/）を、空の DB に既定の設定で流したときの期待値と、その理由。
-- 値は手計算と入力ファイルから直接書く。採点コードで計算すると、バグがあっても一致してしまうため。
-- 1行＝1つの値。key は行を選ぶ値（feedbacks は message_id、ほかは trace_id）で、行数のときは空。

DROP TABLE IF EXISTS temp.expected;
CREATE TEMP TABLE expected (
    no          INTEGER PRIMARY KEY,
    table_name  TEXT NOT NULL,
    key         TEXT NOT NULL,
    col         TEXT NOT NULL,
    value,                       -- 型を付けない。数値と文字を、書いたまま比べる
    reason      TEXT NOT NULL
);

-- 行数。入力10行のうち、違反1・対象外1・再送2 は行にならない
INSERT INTO temp.expected (table_name, key, col, value, reason) VALUES
    ('contents', '', '行数', 4, 'A・B・C・E。D は content が無い'),
    ('llm_invocations', '', '行数', 5, 'A〜E。4行目は A の再送、5行目の F は時差の無い timestamp で契約違反'),
    ('evaluations', '', '行数', 3, 'A・B・C。D は入出力がそろわない。E は Judge の結果が無い'),
    ('feedbacks', '', '行数', 1, '10行目は9行目の再送。8行目の agent_step は対象外');

-- LLM呼び出し記録
INSERT INTO temp.expected (table_name, key, col, value, reason) VALUES
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'product_id', 'product-a', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'message_id', 'msg-001', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'model_id', 'answer-model-v1', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'prompt_version', 'prompt-v2', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'input_tokens', 100, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'output_tokens', 10, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'content_ref', 'product-a_chat_01KD7A0000000000000000000A', 'contents の行を指す'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'timestamp_utc', '2026-12-22T15:30:00+00:00', '入力の Z を +00:00 と書く'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000A', 'date_jst', '2026-12-23', 'UTC 12-22 15:30 は JST 12-23 00:30'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'product_id', 'product-a', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'message_id', 'msg-002', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'model_id', 'answer-model-v1', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'prompt_version', 'prompt-v2', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'input_tokens', 200, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'output_tokens', 20, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'content_ref', 'product-a_chat_01KD7A0000000000000000000B', 'contents の行を指す'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'timestamp_utc', '2026-12-23T01:00:00+00:00', '入力の Z を +00:00 と書く'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000B', 'date_jst', '2026-12-23', 'JST でも同じ日'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'product_id', 'product-a', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'message_id', 'msg-003', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'model_id', 'answer-model-v1', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'prompt_version', 'prompt-v2', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'input_tokens', 300, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'output_tokens', 30, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'content_ref', 'product-a_chat_01KD7A0000000000000000000C', 'contents の行を指す'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'timestamp_utc', '2026-12-23T02:00:00+00:00', '入力の Z を +00:00 と書く'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000C', 'date_jst', '2026-12-23', 'JST でも同じ日'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'product_id', 'product-a', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'message_id', 'msg-004', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'model_id', 'answer-model-v1', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'prompt_version', 'prompt-v2', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'input_tokens', 400, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'output_tokens', 40, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'content_ref', NULL, 'content が無いので空'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'timestamp_utc', '2026-12-23T04:00:00+00:00', '入力の Z を +00:00 と書く'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000D', 'date_jst', '2026-12-23', 'JST でも同じ日'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'product_id', 'product-a', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'message_id', 'msg-005', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'model_id', 'answer-model-v1', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'prompt_version', 'prompt-v2', '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'input_tokens', 500, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'output_tokens', 50, '入力の値のまま'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'content_ref', 'product-a_chat_01KD7A0000000000000000000E', 'contents の行を指す'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'timestamp_utc', '2026-12-23T05:00:00+00:00', '入力の Z を +00:00 と書く'),
    ('llm_invocations', 'product-a_chat_01KD7A0000000000000000000E', 'date_jst', '2026-12-23', 'JST でも同じ日');

-- 入出力テキスト
INSERT INTO temp.expected (table_name, key, col, value, reason) VALUES
    ('contents', 'product-a_chat_01KD7A0000000000000000000A', 'input_text', '架空の質問A', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000A', 'output_text', '架空の応答A', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000B', 'input_text', '架空の質問B', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000B', 'output_text', '架空の応答B', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000C', 'input_text', '架空の質問C', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000C', 'output_text', '架空の応答C', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000E', 'input_text', '架空の質問E', '入力の値のまま'),
    ('contents', 'product-a_chat_01KD7A0000000000000000000E', 'output_text', '架空の応答E', '入力の値のまま');

-- 評価。スコア = 4.0 - 0.5 * 合計(重み * (4.0 - 点)^2)。QC-01 の重みは 0.5、ほかは 1.0
INSERT INTO temp.expected (table_name, key, col, value, reason) VALUES
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'adjusted_score', 3.0, 'QC-01 が warning（2.0点）、重み 0.5: 4.0 - 0.5 * 0.5 * (4.0 - 2.0)^2'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'flat_score', 2.0, '重みを 1.0 にする: 4.0 - 0.5 * 1.0 * (4.0 - 2.0)^2'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'hard_gate_triggered', 0, '0.0点の QC が無い'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'date_jst', '2026-12-23', '呼び出しの日。Judge が評価した日（12-24）ではない'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'model_id', 'answer-model-v1', '呼び出し記録から写す'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'judge_model_id', 'judge-model-v3', 'Judge の結果の値のまま'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000A', 'config_version', 'mock-2026-12', 'スコア設定の値のまま'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'adjusted_score', 0.0, 'QC-02 が critical（0.0点）なので即0点'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'flat_score', 0.0, '即0点なのでフラットも 0.0'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'hard_gate_triggered', 1, 'QC-02 が 0.0点'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'date_jst', '2026-12-23', '呼び出しの日。Judge が評価した日（12-24）ではない'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'model_id', 'answer-model-v1', '呼び出し記録から写す'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'judge_model_id', 'judge-model-v3', 'Judge の結果の値のまま'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000B', 'config_version', 'mock-2026-12', 'スコア設定の値のまま'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'adjusted_score', 3.75, 'QC-01 が 4（3.0点）、重み 0.5: 4.0 - 0.5 * 0.5 * (4.0 - 3.0)^2'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'flat_score', 3.5, '重みを 1.0 にする: 4.0 - 0.5 * 1.0 * (4.0 - 3.0)^2'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'hard_gate_triggered', 0, '0.0点の QC が無い'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'date_jst', '2026-12-23', '呼び出しの日。Judge が評価した日（12-24）ではない'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'model_id', 'answer-model-v1', '呼び出し記録から写す'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'judge_model_id', 'judge-model-v3', 'Judge の結果の値のまま'),
    ('evaluations', 'product-a_chat_01KD7A0000000000000000000C', 'config_version', 'mock-2026-12', 'スコア設定の値のまま');

-- 人間フィードバック
INSERT INTO temp.expected (table_name, key, col, value, reason) VALUES
    ('feedbacks', 'msg-001', 'product_id', 'product-a', '入力の値のまま'),
    ('feedbacks', 'msg-001', 'trace_id', NULL, '入力に無いので空'),
    ('feedbacks', 'msg-001', 'rating', 'thumbs_down', '入力の値のまま'),
    ('feedbacks', 'msg-001', 'comment', '架空のコメント', '入力の値のまま'),
    ('feedbacks', 'msg-001', 'category', NULL, '入力に無いので空'),
    ('feedbacks', 'msg-001', 'timestamp_utc', '2026-12-23T16:00:00+00:00', '入力の Z を +00:00 と書く'),
    ('feedbacks', 'msg-001', 'date_jst', '2026-12-24', 'UTC 12-23 16:00 は JST 12-24 01:00');
