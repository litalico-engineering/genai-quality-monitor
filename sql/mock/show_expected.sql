-- 期待値と理由を表示する。先に expected.sql を実行しておく。
SELECT
    table_name AS "表",
    replace(key, 'product-a_chat_01KD7A0000000000000000000', '') AS "記録",  -- 末尾の A〜E だけにする
    col AS "列",
    value AS "期待",
    reason AS "理由"
FROM temp.expected
ORDER BY no;
