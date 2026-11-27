# 4. データモデル

[← 目次](README.md) ｜ 前: [3. コアの純粋関数](03-core-functions.md) ｜ 次: [5. 1件のスコア化](05-scoring.md)

> **状態: 章立てのみ（未執筆）。** 中身は [設計検討メモ](design-notes.md) などに散らばっている。下の「材料」から集めて書く。

## 書く予定の節

| 節 | 置く図・表 | 材料 |
|---|---|---|
| 4-1. データ型の全体図 | `core/models.py` のクラス図（Mermaid classDiagram） | コード `core/models.py` |
| 4-2. 2層DB（集計用DB・ベンチマーク用DB） | テーブルの ER 図と、既存基盤が持つデータとの境界 | `adapters/mock/schema.sql`・要件定義 前準備③ |
| 4-3. 保持期間 | 1年／90日のタイムライン図 | 設計検討メモ 6-3・ADR S6 |
| 4-4. 日時と基準日 | UTC と JST 基準日の変換 | コード `core/timeutil.py` |
