# 単体テスト要件（コアの純粋関数）

設計ドキュメント [3章 コアの純粋関数](../design/03-core-functions.md) の関数ごとに、単体テストのケース（正常系・境界値・異常系）を並べた文書の入口。ここでは「どの文書に何があるか」と「DoD のどこをどのケースが保証しているか」をまとめる。ケースそのものは各文書に書く。

---

## 1. 文書と件数

| 文書 | 対象（3章の節） | 件数 | 正常系 | 境界値 | 異常系 | ハードゲート |
|---|---|---|---|---|---|---|
| [unit_test_conversion_config.md](unit_test_conversion_config.md) | Config の検証（3-4）、変換ステップ（3-5）、`score_one` のエラー（3-6）、評価軸の追加、共通の前提とのつながり | 165 | 44 | 40 | 81 | — |
| [unit_test_scoring.md](unit_test_scoring.md) | 総合品質スコア化の正常系・ハードゲート（3-6） | 42 | 16 | 17 | — | 9 |
| [unit_test_penalty_flat.md](unit_test_penalty_flat.md) | 減点合算・フラットスコア（3-6） | 33 | 22 | 11 | — | — |
| [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md) | 日次集計（3-7）、劣化検知（3-8） | 91 | 26 | 61 | 4 | — |
| [unit_test_benchmark_report.md](unit_test_benchmark_report.md) | ベンチマーク検証（3-9）、キャリブレーション（3-10）、レポート生成（3-11）、その他（3-12） | 193 | 97 | 48 | 48 | — |
| **合計** | | **524** | 205 | 177 | 133 | 9 |

「ハードゲート」は即0点になるかどうかを見るケースで、即0点にならない側（「ハードゲート（非該当）」）も含む。

関数ごとの主なケースだけを前提・入力・期待値で1か所に並べたものは [key_cases.md](key_cases.md)（121件）にある。

生 JSONL からレポートまでを1本でつないだ通しテストで、止まる箇所の一覧は [e2e_stop_points.md](e2e_stop_points.md) にある。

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
| DoD-1 データ保持・拡張性 | 調整後とフラットの両方を出す（FL-01〜FL-09・CL-01〜CL-04・N-05）。**1-b** 評価軸を足しても既存の評価が通る（AX-01〜AX-08）。冪等性キー（IK-01〜IK-08）と基準日（TJ-01〜TJ-03） | 両方のスコアを保存する（`EvaluationRepository`）。集計用DBとベンチマーク用DBが分かれている（構成） |
| DoD-2 設定の分離 | 正規化マッピング・算出対象フラグ・重みを別々に検証して適用する（VS-01〜VS-61・VD-01〜VD-40・RP-01〜RP-07・DE-01・DW-01・NM-01〜NM-25・SE-02）。テストの前提が検証・合成の出力と同じこと（CF-01〜CF-03） | YAML を読み込む（cli） |
| DoD-3 スコア算出 | ハードゲート（HG-01〜HG-07・IH-01〜IH-05・SO-01〜SO-09）、減点合算の式と重み（N-01〜N-07・B-01〜B-03・PN-01〜PN-16・PS-01〜PS-03・EX-01〜EX-04）、エラーの経路（SE-01〜SE-12） | — |
| DoD-4 日次移動平均・アラート | 集計（DP・DS・WS・AG）、4つの基準を独立に判定（DT-01〜DT-26・DT-31〜DT-45）、件数0のスキップ（DT-04・DT-07・DT-08 ほか）、運用開始の直後（DT-27〜DT-30） | 昨日を起点にした日次バッチを組む（daily の main）。アラートを保存する（`AlertRepository`） |
| DoD-5 可視化 | **5-a** レポートの表の中身（RE-01〜RE-08・RE-13〜RE-22・RE-29〜RE-31・RE-34〜RE-49）、thumbs_down の一覧（TD-01〜TD-21・TD-23〜TD-27）。**5-b** 回帰の結果が日次レポートに載る（RE-09〜RE-12・RE-23・RE-24・RE-32・RE-33・RE-50） | Markdown・CSV に書き出す（`ReportWriter`）。最新の実行のアラートを選ぶ（`AlertRepository`: D-36・D-44） |
| DoD-6-a テストセットの蓄積 | **6-a-2** 削除の基準日（PC-01〜PC-12。90日は基準日 `target_date_jst` で数える） | テストセットを貯める。90日を過ぎた件を消す（`BenchmarkRepository.purge_before`）。本文を `ContentStore` から読む |
| DoD-6-b 再スコア化 | 1件のスコア化を同じ入口で呼ぶ（SE・SO）、基準と新スコアを並べる（CB-01〜CB-12） | 新しいスコアを集計用DBに混ぜない（benchmark の main。3章 3-13-8 E22） |
| DoD-6-c デグレ判定 | 差分（DF-01〜DF-08）、デグレ判定（DG-01〜DG-08・RC-01〜RC-11）、実行1回分のまとめと10件の4パターン（SR-01〜SR-25） | 前準備⑤の期待値表の10件を通しで流す（シナリオ） |

---

## 4. 関数とテスト要件の対応

3章 3-1 の関数地図の全関数。

「異常系の決め方」の列は、異常系のケースが無い関数について **どの誤りを関数の中で確かめないと決めたか** と、その前提を **どこが保証しているか（そのケース）** を書く（[D-48](../design/design-notes.md)。3章の各関数の「エラー」の行にも同じことが書いてある）。前提が守られない入力は呼び出し側の誤りで、関数の挙動は決めない（テストもしない）。

| ファイル | 関数 | 文書・節 | 異常系の決め方 |
|---|---|---|---|
| `config_validation.py` | `validate_scoring_config` / `validate_detection_config` | conversion 5-1・5-2 | — |
| `conversion.py` | `resolve_product_config` | conversion 5-3 | 誤りにしない（3-5）。受け取るのは検証済みの Config だけ。上書きの無いプロダクト（打ち間違いを含む）は誤りではなく既定値で動く（RP-01・RP-07） |
| `conversion.py` | `normalize` | conversion 5-4 | — |
| `conversion.py` | `decide_eligibility` / `decide_weights` | conversion 5-5 | 誤りにしない（3-5）。プロダクト用 Config が全 QC のフラグと重みを持つことは Config 検証が保証する（VS-15・VS-36） |
| `scoring.py` | `is_hard_gate` / `penalty_score` / `compute_total_score` | scoring 5-1〜5-4、penalty_flat 5-1〜5-6 | 確かめない。前提「算出対象の QC が1つ以上あり、そのスコアがすべてある」は呼び出し元の `score_one` が保証する（`NO_ELIGIBLE_QC`: SE-07、`MISSING_QC`: SE-04・SE-05）。「スコア・重みが有限の数」は Config 検証が保証する（VS-10・VS-12・VS-48・VS-49） |
| `scoring.py` | `score_one` | scoring 5-5・5-6、conversion 5-6・5-7 | — |
| `aggregation.py` | `discover_products` / `window_stats` | aggregation 5-1・5-3 | 誤りにしない。`discover_products` は受け付けない入力が無い（0件は DP-02）。`window_stats` の前提「`start` ≤ `end`」は呼び出し元の `aggregate_daily` が `window_days` ≥ 1（VD-14・VD-15）から窓を作るので保証される。件数0は境界値（P7）で見る |
| `aggregation.py` | `daily_stats` / `aggregate_daily` | aggregation 5-2・5-4 | — |
| `detection.py` | `check_*` ×4 / `detect` | aggregation 5-5〜5-10 | 誤りにしない。入力は `aggregate_daily` の出力と検証済みの異常検知 Config だけ（閾値が有限の数であることは VD-27・VD-31）。窓が空のときは `SKIPPED` を境界値で見る |
| `benchmark.py` | `compare_with_baseline` / `is_degraded` / `summarize_runs` | benchmark 5-2〜5-4 | `is_degraded` は誤りにしない。`diff` は `diff_for_compare` の出力、`threshold` は検証済み（正なら弾く: VD-09） |
| `calibration.py` | `build_thumbs_down_rows` | benchmark 5-5 | — |
| `report.py` | `build_daily_report` | benchmark 5-6 | — |
| `rounding.py` | `round_for_compare` / `diff_for_compare` | benchmark 5-1・5-1b | 確かめない。前提「有限の数」は、スコアがマッピングの値からしか作られず、マッピング・閾値の `nan`・`inf` を Config 検証で弾くので保証される（VS-48・VS-49・VD-31） |
| その他（3-12） | `purge_cutoffs` / `pool_since` | benchmark 5-7 | `purge_cutoffs` は `today` が `date` でなければ `CoreInputError`（PC-12。D-48 の例外: D-84）。日数・年数は検証済みなので誤りにしない（VD-18・VD-19） |
| `idempotency.py` / `timeutil.py` | `compute_idempotency_key` / `target_date_jst`（実装済み） | benchmark 5-8 | — |

### コアの単体テスト要件に入れないもの

| 関数 | 理由 | どこで確かめるか |
|---|---|---|
| `parse_judge_result`（いまは `core/judge_result.py`） | Judge 固有の出力を共通の形に直す処理で、Judge が決まると形が変わるので、アダプタ側（`EventSource` の実装の中）へ移すと決めている（[2章](../design/02-hexagonal-architecture.md) R7） | アダプタのテスト。移すときに、QC の値が dict でない入力（`"OK"` や `None`）で `TypeError` が漏れる今の挙動も直す |

---

## 5. 設計で決まっていない点

いまは無い。以前ここに挙げていた O1〜O4 と K8 の文言は、PR #6 の決定で決まり、ケースに入れた。

| # | 決まったこと | ケース |
|---|---|---|
| O1 | 版の境目は、0件の日を飛ばして評価のある直近の前の日と比べる。表の中に評価のある前の日が無い日には書かない（D-49） | RE-19・RE-25〜RE-27 |
| O2 | 回帰結果の「判定に使う」「参考」の2つの列見出しだけを固定し、確かめる（D-50） | RE-28 |
| O3 | フラットのスコアは `base_flat_score` / `new_flat_score`。`product_id` は entry から取り、新スコアと違えば `PRODUCT_MISMATCH`（D-51） | CB-13〜CB-17 |
| O4 | 台帳は `PurgeCutoffs.evaluations` の日付と、台帳に記録した基準日で消す（D-52）。コアの関数は変わらない | リポジトリのテスト（[benchmark](unit_test_benchmark_report.md) の「4. 対象外」） |
| K8 | 3章 3-13-8 の文言を窓の定義に合わせて直した（[D] が空なのは7日目まで） | DT-27〜DT-30（変更なし） |
