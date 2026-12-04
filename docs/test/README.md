# 単体テスト要件（コアの純粋関数）

設計ドキュメント [3章 コアの純粋関数](../design/03-core-functions.md) の関数ごとに、単体テストのケース（正常系・境界値・異常系）を並べた文書の入口。ここでは「どの文書に何があるか」と「DoD のどこをどのケースが保証しているか」をまとめる。ケースそのものは各文書に書く。

---

## 1. 文書と件数

| 文書 | 対象（3章の節） | 件数 | 正常系 | 境界値 | 異常系 | ハードゲート |
|---|---|---|---|---|---|---|
| [unit_test_conversion_config.md](unit_test_conversion_config.md) | Config の検証（3-4）、変換ステップ（3-5）、`score_one` のエラー（3-6）、評価軸の追加 | 131 | 37 | 34 | 60 | — |
| [unit_test_scoring.md](unit_test_scoring.md) | 総合品質スコア化の正常系・ハードゲート（3-6） | 42 | 16 | 17 | — | 9 |
| [unit_test_penalty_flat.md](unit_test_penalty_flat.md) | 減点合算・フラットスコア（3-6） | 31 | 23 | 7 | — | 1 |
| [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md) | 日次集計（3-7）、劣化検知（3-8） | 62 | 18 | 42 | 2 | — |
| [unit_test_benchmark_report.md](unit_test_benchmark_report.md) | ベンチマーク検証（3-9）、キャリブレーション（3-10）、レポート生成（3-11）、その他（3-12） | 120 | 74 | 29 | 17 | — |
| **合計** | | **386** | 168 | 129 | 79 | 10 |

「ハードゲート」は即0点になるかどうかを見るケースで、即0点にならない側（「ハードゲート（非該当）」）も含む。

---

## 2. 洗い出しが終わったと言える条件

次の5つがそろっていれば、テスト対象の DoD・正常系・異常系・境界条件の洗い出しが終わっているとみなす。

| # | 条件 | 確かめる場所 |
|---|---|---|
| ① | すべての DoD が、単体テストのケースか、結合・シナリオのテストのどちらかに振り分けられている | 3章（この文書） |
| ② | 3章の関数地図にあるすべての関数に、テスト要件がある | 4章（この文書） |
| ③ | 各関数で、正常系・境界値・異常系のそれぞれに「ケースがある」か「対象外とした理由がある」 | 4章（この文書）と各文書の「対象外」 |
| ④ | ケースが最新の設計の決定（D-xx）に合っている | 各文書の冒頭の「関連」と6章の決定の表 |
| ⑤ | 境界値は、含む側と含まない側をペアにしている | 各文書の「ペア」の列 |

### 観点

3章 3-2 の「全関数に共通する約束」（P1〜P8）を、ケースを洗い出す観点にしている。

| 区分 | 観点 | このコードでの例 |
|---|---|---|
| 正常系 | 仕様の一文ごとに、それが成り立つこと | 減点合算の式、移動平均の割り算、表の並び順 |
| 正常系 | 規則同士の組み合わせ | 重み × 算出対象外、複数のアラートの同時発火、プロダクト別のまとめ |
| 正常系 | 不変条件（引数を書き換えない P2、同じ入力なら同じ出力・同じ並び P3） | 並び順を決めるケース、評価軸を足しても既存のスコアが変わらない（AX-08） |
| 境界値 | 閾値の「含む・含まない」 | ① `< 3.2`、②③ `<= −0.3`、④ `> 3%`、デグレ `<= −0.3` |
| 境界値 | 丸めと差の取り方（P6・D-32） | 3.195 → 3.20、`Decimal` で取る −0.295 |
| 境界値 | 件数0（P7） | 窓が空なら `None`・`SKIPPED`、0件の日の行 |
| 境界値 | 値・日付の端 | スコア 0.0 / 0.1 / 4.0、重み 0.1、JST の切り替わり、窓の両端、保持期間 |
| 異常系 | 1件の失敗は値で返す（P4） | `ScoringError` の種類ごとに1ケース |
| 異常系 | 前提の誤りは例外（P5・P8） | `ConfigError` の `problems`、`CoreInputError` のコード・値・文言 |

---

## 3. DoD との対応

DoD は [設計概要 7章](../design/design-overview.md) のもの。DoD-1-b・5-a・5-b・6-a-2 は、[D-46](../design/design-notes.md) で「単体テストを設計するときに期待値を書く」と決めたもの。

| DoD | 単体テストで確かめる部分（ケース） | 結合・シナリオ・アダプタのテストに回す部分 |
|---|---|---|
| DoD-1 データ保持・拡張性 | 調整後とフラットの両方を出す（FL-01〜FL-09・CL-01〜CL-06・N-05）。**1-b** 評価軸を足しても既存の評価が通る（AX-01〜AX-08）。冪等性キー（IK-01〜IK-08）と基準日（TJ-01〜TJ-03） | 両方のスコアを保存する（`EvaluationRepository`）。集計用DBとベンチマーク用DBが分かれている（構成） |
| DoD-2 設定の分離 | 正規化マッピング・算出対象フラグ・重みを別々に検証して適用する（VS-01〜VS-47・VD-01〜VD-30・RP-01〜RP-07・DE-01・DW-01・NM-01〜NM-25・SE-02） | YAML を読み込む（cli） |
| DoD-3 スコア算出 | ハードゲート（HG-01〜HG-07・IH-01〜IH-05・SO-01〜SO-09）、減点合算の式と重み（N-01〜N-07・B-01〜B-03・PN-01〜PN-16・PS-01〜PS-03・EX-01〜EX-04）、エラーの経路（SE-01〜SE-12） | — |
| DoD-4 日次移動平均・アラート | 集計（DP・DS・WS・AG）、4つの基準を独立に判定（DT-01〜DT-26）、件数0のスキップ（DT-04・DT-07・DT-08 ほか）、運用開始の直後（DT-27〜DT-30） | 昨日を起点にした日次バッチを組む（daily の main）。アラートを保存する（`AlertRepository`） |
| DoD-5 可視化 | **5-a** レポートの表の中身（RE-01〜RE-08・RE-13〜RE-22）、thumbs_down の一覧（TD-01〜TD-21）。**5-b** 回帰の結果が日次レポートに載る（RE-09〜RE-12・RE-23・RE-24） | Markdown・CSV に書き出す（`ReportWriter`）。最新の実行のアラートを選ぶ（`AlertRepository`: D-36・D-44） |
| DoD-6-a テストセットの蓄積 | **6-a-2** 削除の基準日（PC-01〜PC-07。90日は基準日 `target_date_jst` で数える） | テストセットを貯める。90日を過ぎた件を消す（`BenchmarkRepository.purge_before`）。本文を `ContentStore` から読む |
| DoD-6-b 再スコア化 | 1件のスコア化を同じ入口で呼ぶ（SE・SO）、基準と新スコアを並べる（CB-01〜CB-12） | 新しいスコアを集計用DBに混ぜない（benchmark の main。3章 3-13-8 E22） |
| DoD-6-c デグレ判定 | 差分（DF-01〜DF-06）、デグレ判定（DG-01〜DG-08・RC-01〜RC-07）、実行1回分のまとめと10件の4パターン（SR-01〜SR-24） | 前準備⑤の期待値表の10件を通しで流す（シナリオ） |

---

## 4. 関数とテスト要件の対応

3章 3-1 の関数地図の全関数。

| ファイル | 関数 | 文書・節 | 異常系が無い場合の理由 |
|---|---|---|---|
| `config_validation.py` | `validate_scoring_config` / `validate_detection_config` | conversion 5-1・5-2 | — |
| `conversion.py` | `resolve_product_config` | conversion 5-3 | 検証済みの Config だけを受け取るので、誤りを決めていない（3-5） |
| `conversion.py` | `normalize` | conversion 5-4 | — |
| `conversion.py` | `decide_eligibility` / `decide_weights` | conversion 5-5 | Config から取り出すだけで、誤りを決めていない（3-5） |
| `scoring.py` | `is_hard_gate` / `penalty_score` / `compute_total_score` | scoring 5-1〜5-4、penalty_flat 5-1〜5-5 | 入力は Config の検証と正規化を通った値だけなので、誤りを決めていない。誤りは `score_one` で値として返す |
| `scoring.py` | `score_one` | scoring 5-5・5-6、conversion 5-6・5-7 | — |
| `aggregation.py` | `discover_products` / `window_stats` | aggregation 5-1・5-3 | 誤りを決めていない。件数0は境界値（P7）で見る |
| `aggregation.py` | `daily_stats` / `aggregate_daily` | aggregation 5-2・5-4 | — |
| `detection.py` | `check_*` ×4 / `detect` | aggregation 5-5〜5-10 | 誤りを決めていない。窓が空のときは `SKIPPED` を境界値で見る |
| `benchmark.py` | `compare_with_baseline` / `is_degraded` / `summarize_runs` | benchmark 5-2〜5-4 | `is_degraded` は誤りを決めていない |
| `calibration.py` | `build_thumbs_down_rows` | benchmark 5-5 | — |
| `report.py` | `build_daily_report` | benchmark 5-6 | — |
| `rounding.py` | `round_for_compare` / `diff_for_compare` | benchmark 5-1・5-1b | 誤りを決めていない |
| その他（3-12） | `purge_cutoffs` | benchmark 5-7 | 誤りを決めていない |
| `idempotency.py` / `timeutil.py` | `compute_idempotency_key` / `target_date_jst`（実装済み） | benchmark 5-8 | — |

### コアの単体テスト要件に入れないもの

| 関数 | 理由 | どこで確かめるか |
|---|---|---|
| `parse_judge_result`（いまは `core/judge_result.py`） | Judge 固有の出力を共通の形に直す処理で、Judge が決まると形が変わるので、アダプタ側（`EventSource` の実装の中）へ移すと決めている（[2章](../design/02-hexagonal-architecture.md) R7） | アダプタのテスト。移すときに、QC の値が dict でない入力（`"OK"` や `None`）で `TypeError` が漏れる今の挙動も直す |

---

## 5. 設計で決まっていない点

ケースにする前に設計で決める必要があるもの。決まるまで、その部分のケースは置かない。

| # | 決まっていないこと | 文書 |
|---|---|---|
| O1 | 「版の境目」を先頭の行や、0件の日を挟んだときにどう出すか | [benchmark](unit_test_benchmark_report.md) 6章 |
| O2 | 列見出しを確かめるか（D-40 の「判定に使う」「参考」の区別） | 同上 |
| O3 | `BenchmarkRunResult` に足すフラットのスコアの名前と、`product_id`（F6）の取り方 | 同上 |
| O4 | `IngestLedger.purge_before` に渡す削除の日付（F10） | 同上 |
| — | 3章 3-13-8 の K8 の文言（「13日間は [D] が空」は窓の定義と合わず、空なのは7日目まで） | [aggregation](unit_test_aggregation_detection.md) 6章 |
