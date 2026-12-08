# 設計ドキュメント: 品質劣化検知の仕組み（モデル非依存）プロトタイプ

この設計ドキュメントは「いまの設計の形」を章ごとにまとめる。決定の経緯は [設計検討メモ](design-notes.md) にあり、各章からはそこへリンクする。

## 章の地図

左から右へ読むと、データが入ってからレポートになるまでの順になる。2章（構成）と3章（コアの関数の仕様）は全章の土台で、4章以降は3章の関数を業務の観点から説明する。

```mermaid
flowchart LR
    c1["1. 目的と範囲"]:::todo
    c2["2. ヘキサゴナル概要"]:::done
    c3["3. コアの純粋関数<br/>仕様・呼び出しフロー"]:::done
    c4["4. データモデル"]:::wip
    c5["5. 1件のスコア化"]:::todo
    c6["6. 日次集計と劣化検知"]:::todo
    c7["7. ベンチマーク回帰"]:::todo
    c8["8. レポートと通知"]:::todo
    c9["9. 運用<br/>保持・削除・CLI・設定"]:::todo

    c1 --> c2 --> c3 --> c4
    c4 --> c5
    c5 -->|集計用DB| c6 --> c8
    c5 -->|テストセット| c7 --> c8
    c8 --> c9

    click c1 "01-purpose-and-scope.md"
    click c2 "02-hexagonal-architecture.md"
    click c3 "03-core-functions.md"
    click c4 "04-data-model.md"
    click c5 "05-scoring.md"
    click c6 "06-daily-detection.md"
    click c7 "07-benchmark.md"
    click c8 "08-report-and-alert.md"
    click c9 "09-operations.md"

    classDef done fill:#dcfce7,stroke:#16a34a,color:#1f2937
    classDef wip fill:#fef9c3,stroke:#ca8a04,color:#1f2937
    classDef todo fill:#f3f4f6,stroke:#9ca3af,color:#1f2937,stroke-dasharray:4 4
```

🟩 書き上がった章 ／ 🟨 書きかけ ／ ⬜ 章立てだけ（中身は [設計検討メモ](design-notes.md) にある）

## 章構成

| 章 | ファイル | 扱うこと | モデル図との対応 | 状態 |
|---|---|---|---|---|
| 1 | [目的と範囲](01-purpose-and-scope.md) | 何を検知したいか・プロトタイプの対象と対象外・モデル図からの読み替え | 全体 | ⬜ 章立てのみ |
| 2 | [ヘキサゴナル概要](02-hexagonal-architecture.md) | 4つの層・依存の向き・ポートとアダプタ・main ごとの流れ・置き場所の決め方 | 全体 | ✅ |
| 3 | [コアの純粋関数](03-core-functions.md) | 純粋関数の仕様（シグネチャ・入出力・規則・エラー）、データ型、main とコアからの呼び出しフロー | フェーズ2〜4 | ✅ |
| 4 | [データモデル](04-data-model.md) | データ型・テーブル・2層DB・保持期間 | フェーズ3 | 🟨 4-2（2層DB・論点）だけ |
| 5 | [1件のスコア化](05-scoring.md) | 変換ステップ①〜③・ハードゲート・減点合算・フラットスコア・エラー | フェーズ2 | ⬜ 章立てのみ |
| 6 | [日次集計と劣化検知](06-daily-detection.md) | [A]〜[D] の窓・移動平均・4つの基準・スキップ条件 | フェーズ4 前半 | ⬜ 章立てのみ |
| 7 | [ベンチマーク回帰](07-benchmark.md) | `config_change` / `judge_change`・デグレ判定・テストセットの4パターン | フェーズ3 後半 | ⬜ 章立てのみ |
| 8 | [レポートと通知](08-report-and-alert.md) | レポートの中身・原因の切り分け3パターン・アラート履歴 | フェーズ4 後半 | ⬜ 章立てのみ |
| 9 | [運用](09-operations.md) | CLI 4コマンド・Config・保持期間の削除・プロダクトの扱い | — | ⬜ 章立てのみ |

## 元資料と関連ドキュメント

```mermaid
flowchart TB
    src1["設計概要<br/>design-overview.md"]
    src2["モデル図<br/>model-diagram.drawio.html"]
    memo["手書きメモ<br/>notes/hexagonal-boundary/"]
    adr["ADR 0001<br/>構成の選定理由"]
    notes["設計検討メモ<br/>design-notes.md<br/>（書き起こし・決定ログ D-1〜D-52）"]
    design["設計ドキュメント<br/>1〜9章（この目次）"]
    req["要件定義<br/>requirements/mock_prep_requirements.md"]
    code["コード<br/>src/genai_quality_monitor/"]

    src1 & src2 & memo --> notes
    adr --> design
    notes --> design
    design --> req --> code

    classDef here fill:#dcfce7,stroke:#16a34a,color:#1f2937
    class design here
```

| 資料 | 役割 |
|---|---|
| [design-overview.md](design-overview.md) | 設計概要（元資料）。QC の定義・スコアの式・4つの検知基準 |
| [model-diagram.drawio.html](model-diagram.drawio.html) | モデル図（元資料。ブラウザで開く） |
| [design-notes.md](design-notes.md) | 設計検討メモ。モデル図の書き起こし、コアと外部の切り分けの検討、決定ログ（D-1〜D-52）、未決事項（U11・U12・U14〜） |
| [手書きメモ](../notes/hexagonal-boundary/README.md) | コア／ポート・アダプタ境界の最初の案 |
| [ADR 0001](../adr/0001-quality-monitor-architecture.md) | 構成（関数型コア＋ポート＆アダプタ）を選んだ理由 |
| [要件定義](../requirements/mock_prep_requirements.md) | プロトタイプの前準備の要件・DoD |

## 書き方の約束

* 1つの章は「いまの形」だけを書く。経緯・却下案は設計検討メモか ADR に置き、リンクする。
* 図を先に置き、文章は図の補足にする。図は Mermaid（GitHub でそのまま表示される）か `images/` の SVG。
* 層の色は全章でそろえる: 🟠 コア ／ 🟢 main ／ 🔵 ポート ／ ⚪ アダプタ ／ 🟣 cli。
* 決定を変えたら、設計検討メモに決定を足してから章を直す。
