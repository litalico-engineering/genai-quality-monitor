# コア処理の主要な単体テストケース一覧

設計 [3章 コアの純粋関数](../design/03-core-functions.md) の29関数について、主なケースを **前提・入力・期待値** の形で1か所に並べる。5つの文書にある524ケースから、関数ごとに1〜7件を選んだ（計121件）。398ケースの全体と DoD との対応は [README](README.md) を見る。

* 値は出典の文書から写したもの。食い違いがあれば **出典の文書が正しい**。
* ケースID は出典の文書と同じ。区分・検証目的・入力・期待値の文言も同じにしている。「前提」の列だけ、出典の「共通の前提（フィクスチャ）」と節の頭の説明から、そのケースに効く分を書き出した。

---

## 0. 全体像

```mermaid
flowchart LR
  subgraph C1["1. Config の検証"]
    VS["validate_scoring_config<br/>7件"]
    VD["validate_detection_config<br/>6件"]
  end
  subgraph C2["2. 変換"]
    RP["resolve_product_config<br/>3件"]
    NM["normalize 4件"]
    DE["decide_eligibility 1件<br/>decide_weights 1件"]
  end
  subgraph C3["3. スコア化"]
    SO["score_one<br/>7件 + 評価軸の追加 2件"]
    TS["compute_total_score<br/>7件"]
    IH["is_hard_gate 4件<br/>penalty_score 4件"]
  end
  subgraph C4["4. 日次集計"]
    AG["aggregate_daily 5件"]
    DS["discover_products 2件<br/>daily_stats 4件<br/>window_stats 3件"]
  end
  subgraph C5["5. 劣化検知"]
    DT["detect 3件<br/>①〜④ 4・4・3・5件"]
  end
  subgraph C6["6〜8. ベンチマーク・キャリブレーション・レポート"]
    CB["compare_with_baseline 4件<br/>is_degraded 3件<br/>summarize_runs 5件"]
    TD["build_thumbs_down_rows 6件"]
    RE["build_daily_report 5件"]
  end
  VS --> RP --> SO
  SO --> NM & DE
  SO --> TS --> IH
  SO -->|"ScoredJudgement"| AG --> DS
  AG --> DT --> RE
  SO --> CB --> RE
  TD --> RE
```

9章の5関数（`round_for_compare`・`diff_for_compare`・`purge_cutoffs`・`compute_idempotency_key`・`target_date_jst`）は、上の関数から呼ばれるか、取り込み・削除で使う。

---

## 選び方

各関数で、次の観点から選んだ。

| 観点 | 選んだもの | 例 |
|---|---|---|
| 正常系 | 仕様の中心の一文（式・並び・まとめ方）を確かめるもの | N-03 減点の合算、WS-01 平均は「合計 ÷ 件数」 |
| 境界値 | 閾値の **含む側と含まない側をペアで**。丸めが効く値（.xx5）があればそれも | DT-01／DT-02／DT-03、DG-01／DG-02 |
| 異常系 | 設計で誤りを決めている関数（13関数）は、値で返すエラー（`ScoringError`）か例外（`ConfigError`・`CoreInputError` など）の代表 | NM-09、SE-10、DS-12 |

即0点（ハードゲート）は、即0点になる側とならない側（算出対象外・0.1）を両方入れた。

**異常系のケースが無い関数（16関数）** は、その関数の節に「異常系のケースは無い」として、関数の中で確かめないと決めた誤りと、その前提を **どこが保証しているか（そのケース）** を書いた（[D-48](../design/design-notes.md)。[README 4章](README.md#4-関数とテスト要件の対応)）。前提を保証する場所は次の2つにまとまる。

| 保証する場所 | 何を保証するか | 頼っている関数 |
|---|---|---|
| Config の検証（起動時に1回） | 重み・算出対象フラグが全 QC にある。マッピングの値・重み・閾値が有限の数で範囲内（`nan`・`inf` も弾く: VS-48・VS-49・VD-31） | `resolve_product_config`、`decide_*`、スコア化の3関数、検知、`is_degraded`、丸め・差、`purge_cutoffs`（日数・年数） |
| コアの木の根（3-13-7） | `score_one` が算出対象の有無とスコアの欠けを先に返す。`aggregate_daily` が正しい窓だけを作る | `is_hard_gate`・`penalty_score`・`compute_total_score`、`window_stats` |

| 区分 | 件数 |
|---|---|
| 正常系 | 40 |
| 境界値 | 53 |
| 異常系 | 21 |
| ハードゲート | 3 |
| **合計** | **117** |

---

## 前提（フィクスチャ）の早見表

「前提」の列に出てくる名前の中身。詳しくは各文書の3章「共通の前提」を見る。

| 名前 | 中身 | 出典 |
|---|---|---|
| YAML-S（三値） | `config_version: "v1"`、`ternary`、`{OK: 4.0, warning: 2.0, critical: 0.0}`、QC-01〜QC-05 すべて算出対象・重み 1.0、`products.product_a`: QC-04 算出対象外・QC-03 の重み 2.0 | [Config・変換](unit_test_conversion_config.md) |
| YAML-D | `floor` 3.2、`gradual_threshold`・`sudden_threshold`・`degrade_threshold` −0.3、`hard_gate_rate_threshold` 0.03、`window_days` 7、`benchmark_report_days`・`pool_retention_days` 90、`retention_years` 1、`timezone` Asia/Tokyo | 同上 |
| Config-B／Config-A | YAML-S を検証して `product_b`（上書きなし）／`product_a`（上書きあり）用にしたもの | 同上 |
| Config-N | `product_c`、全 QC 算出対象外の `ProductScoringConfig` を検証を通さずに作ったもの | 同上 |
| Raw-B | `trace_id` t-001、`product_id` product_b、`ternary`、QC-01〜QC-05 すべて `"OK"` | 同上 |
| MISSING 文言 | `{qc_id} は算出対象ですが、生評価にありません（…）` | 同上 |
| Config T | `ternary`、`OK`=4.0 / `warning`=2.0 / `critical`=0.0 | [スコア化](unit_test_scoring.md) |
| 5軸の既定 | QC-01〜QC-05、全 QC 算出対象・重み 1.0、書いていない QC は 4.0 | [スコア化](unit_test_scoring.md)・[減点合算](unit_test_penalty_flat.md) |
| `fb(key, day, rating)` | 人間評価1件（`idempotency_key` = key、日付 = day） | [集計・検知](unit_test_aggregation_detection.md) |
| [A]〜[D] | 基準日 11/26 で [A] 11/26、[B] 11/20〜11/26、[C] 11/19〜11/25、[D] 11/13〜11/19 | 同上 |
| `entry`／`scored` | テストセットの1件（t-001、`product_a`、基準 3.5、フラット 3.6、v1）／新スコア（t-001、新 3.0、フラット 3.4、v2） | [ベンチマーク・レポート](unit_test_benchmark_report.md) |
| `ctx_config`／`ctx_judge` | run-1・`config_change`・新 v2・Judge の版なし／run-2・`judge_change`・新 v1・judge-x・p2 | 同上 |
| `det` | `DetectionConfig` の既定値（YAML-D と同じ値） | 同上 |

---

## 1. Config の検証

設計 3章 3-4。

### `validate_scoring_config`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| VS-01 | 正常系 | 正しい三値の Config が型になる | —（YAML-S そのまま） | YAML-S | `ScoringConfig`（`config_version`="v1"、`judge_output_format`="ternary"、`qc_ids`=QC-01〜QC-05、`normalization`={"OK": 4.0, "warning": 2.0, "critical": 0.0}、`product_overrides` に product_a） |
| VS-09 | 境界値 | マッピングの値の上限 4.0 は通る | YAML-S のうち入力値の所だけ変える | `OK: 4.0` | `ScoringConfig` |
| VS-10 | 境界値 | 4.0 を超える値は弾く | YAML-S のうち入力値の所だけ変える | `OK: 4.1` | `ConfigError`、problems = [(`normalization.OK`, `0.0〜4.0 で指定してください（値: 4.1）`)] |
| VS-14 | 境界値 | 小数第2位がある値は弾く（D-22） | YAML-S のうち入力値の所だけ変える | `warning: 2.05` | `ConfigError`、problems = [(`normalization.warning`, `小数第1位までで指定してください（値: 2.05）`)] |
| VS-26 | 異常系 | 問題が複数あれば1つの `ConfigError` にまとめ（最初の1つで止めない）、`str(e)` は path の昇順でつなぐ | YAML-S のうち入力値の所だけ変える | `config_version: ""` かつ `defaults.weights.QC-01: 0.0` | problems = [(`config_version`, `空にはできません`), (`defaults.weights.QC-01`, `正の数を指定してください（値: 0.0）`)]、`str(e)` = `Config が不正です（2件）: config_version: 空にはできません / defaults.weights.QC-01: 正の数を指定してください（値: 0.0）` |
| VS-38 | 異常系 | 既定値で算出対象の QC が1つも無ければ弾く | YAML-S のうち入力値の所だけ変える | `defaults.eligible` を QC-01〜QC-05 すべて `false`、`products` を消す | `ConfigError`、problems = [(`defaults.eligible`, `算出対象の QC がありません`)] |
| VS-48 | 異常系 | マッピングの値に `.nan` は受け付けない。YAML では float になるが、比較がすべて偽になり範囲の確かめをすり抜けうるので「数でない」として弾く（D-47） | YAML-S のうち入力値の所だけ変える | `warning: .nan` | `ConfigError`、problems = [(`normalization.warning`, `数を指定してください（値: nan）`)] |

### `validate_detection_config`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| VD-01 | 正常系 | 正しい異常検知 Config が型になる | —（YAML-D そのまま） | YAML-D | `DetectionConfig`（各項目が YAML-D と同じ値） |
| VD-06 | 境界値 | 差分の閾値は 0 なら通る（0 以下） | YAML-D のうち入力値の所だけ変える | `gradual_threshold: 0.0` | `DetectionConfig` |
| VD-07 | 境界値 | 差分の閾値が正なら弾く | YAML-D のうち入力値の所だけ変える | `gradual_threshold: 0.1` | `ConfigError`、problems = [(`gradual_threshold`, `0 以下で指定してください（値: 0.1）`)] |
| VD-22 | 境界値 | 小数第3位がある閾値は弾く（D-24） | YAML-D のうち入力値の所だけ変える | `floor: 3.255` | `ConfigError`、problems = [(`floor`, `小数第2位までで指定してください（値: 3.255）`)] |
| VD-20 | 異常系 | `timezone` は `Asia/Tokyo` だけ | YAML-D のうち入力値の所だけ変える | `timezone: UTC` | `ConfigError`、problems = [(`timezone`, `Asia/Tokyo だけ指定できます（値: 'UTC'）`)] |
| VD-31 | 異常系 | 閾値に `.nan` は受け付けない。「0 以下か」の確かめをすり抜けうるので「数でない」として弾く（D-47） | YAML-D のうち入力値の所だけ変える | `gradual_threshold: .nan` | `ConfigError`、problems = [(`gradual_threshold`, `数を指定してください（値: nan）`)] |

## 2. 変換（正規化・算出対象・重み）

設計 3章 3-5。

### `resolve_product_config`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

**異常系のケースは無い**: 誤りにしない（3-5）。受け取るのは検証済みの Config だけで、上書きの無いプロダクト（打ち間違いを含む）は既定値で動く（RP-01・RP-07）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| RP-01 | 正常系 | 上書きの無いプロダクトは既定値そのまま | YAML-S を検証した `ScoringConfig` | YAML-S の `ScoringConfig`、`product_b` | 全 QC 算出対象 `true`、重み 1.0 |
| RP-02 | 正常系 | 上書きの算出対象フラグは、書いた QC だけに効く | YAML-S を検証した `ScoringConfig` | YAML-S の `ScoringConfig`、`product_a` | QC-04 = `false`、他の QC は `true` |
| RP-07 | 正常系 | プロダクト名は大文字・小文字を区別し、打ち間違えた上書きは効かずに既定値で動く（D-38 K13） | YAML-S の `products.product_a` を `Product_A` に打ち間違えて検証した `ScoringConfig`（VS-47） | VS-47 の `ScoringConfig`、`product_a` | 全 QC が算出対象・重み 1.0（QC-04 = `true`、QC-03 = 1.0） |

### `normalize`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| NM-01 | 正常系 | 三値のラベルがマッピングどおりのスコアになる | Config-B（三値・上書きなし）、Raw-B（全 QC `"OK"`） | Config-B、Raw-B のうち QC-02 = `"warning"`、QC-03 = `"critical"` | QC-01 = 4.0、QC-02 = 2.0、QC-03 = 0.0、QC-04 = 4.0、QC-05 = 4.0 |
| NM-05 | 正常系 | 生評価にキーが無い QC は `None` になる（エラーにしない）。欠けて困るかどうかは「算出対象か」で決まり、`normalize` は算出対象を見ない（3-5）。算出対象の QC が欠けていれば `score_one` が `MISSING_QC` を返し（SE-04）、算出対象外なら欠けていても通る（SE-03）。ここで止めると、上書きで算出対象外にした QC や、算出対象外で足した QC（AX-03）が無い正当な生評価まで止まる | Config-B（三値・上書きなし）、Raw-B（全 QC `"OK"`） | Config-B、Raw-B から QC-05 を消す | QC-05 = `None`、他は 4.0 |
| NM-09 | 異常系 | 出力形式が Config と違えば `FORMAT_MISMATCH` | Config-B（三値・上書きなし）、Raw-B（全 QC `"OK"`） | Config-B、`output_format: "five_level"` | `ScoringError(FORMAT_MISMATCH, qc_id=None)`、`detail` = `出力形式が Config と一致しません（生評価: five_level, Config: ternary）` |
| NM-11 | 異常系 | Config に無い QC があれば `UNKNOWN_QC` | Config-B（三値・上書きなし）、Raw-B（全 QC `"OK"`） | Config-B、QC-06 = `"OK"` を足す | `ScoringError(UNKNOWN_QC, qc_id="QC-06")`、`detail` = `QC-06 は Config に定義がありません` |

### `decide_eligibility`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

**異常系のケースは無い**: 誤りにしない（3-5）。全 QC のフラグを持つことは Config 検証が保証する（VS-15・VS-36）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DE-01 | 正常系 | 全 QC の算出対象フラグを返す | Config-A（QC-04 算出対象外、QC-03 の重み 2.0） | Config-A | QC-01〜QC-03・QC-05 = `true`、QC-04 = `false` |

### `decide_weights`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

**異常系のケースは無い**: 誤りにしない（3-5）。全 QC の重みを持つことは Config 検証が保証する（VS-15・VS-36）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DW-01 | 正常系 | 全 QC の重みを返す | Config-A（QC-04 算出対象外、QC-03 の重み 2.0） | Config-A | QC-03 = 2.0、他は 1.0 |

## 3. スコア化

設計 3章 3-6。

### `is_hard_gate`

出典: [unit_test_scoring.md](unit_test_scoring.md)

**異常系のケースは無い**: 確かめない。スコアが有限の数であることは Config 検証（VS-48・VS-49）、算出対象のスコアがそろうことは `score_one`（SE-04・SE-05）が保証する。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| IH-01 | ハードゲート | `is_hard_gate`: 算出対象の 0.0 で true | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 0.0 | true |
| IH-02 | 境界値 | `is_hard_gate`: 0.1 では false | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 0.1 | false |
| IH-03 | 境界値 | `is_hard_gate`: 算出対象外の 0.0 では false | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 0.0（算出対象外） | false |
| IH-05 | 境界値 | `is_hard_gate`: 0.005 は四捨五入で 0.01 になり false | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 0.005 | false |

### `penalty_score`

出典: [unit_test_penalty_flat.md](unit_test_penalty_flat.md)。期待値は `penalty_score` の戻り値（下限で止めない値）。

**異常系のケースは無い**: 確かめない。算出対象が1つ以上でスコアがそろうことは `score_one`（SE-07・SE-04）、スコア・重みが有限の数であることは Config 検証（VS-48・VS-49）が保証する。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| PN-01 | 正常系 | 減点が無ければ 4.0 | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | 全 QC = 4.0 | 4.0 |
| PN-03 | 正常系 | 減点幅が2倍（2.0）なら減点は4倍（2.0）になる（2乗が効く） | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 2.0 | 2.0 |
| PN-06 | 境界値 | 下限で止めずに負の値を返す | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01・QC-02 = 1.0 | −5.0 |
| PN-13 | 正常系 | 算出対象外の QC は、重みが大きくても式に入らない | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 2.0（算出対象外）、QC-01 の重み = 3.0 | 4.0 |

### `compute_total_score`

出典: [unit_test_scoring.md](unit_test_scoring.md)。期待値は `adjusted` / `flat` / `hard_gate` / `adjusted_unclamped` / `flat_unclamped` の順。

**異常系のケースは無い**: 確かめない。算出対象が1つ以上でスコアがそろうことは `score_one`（SE-07・SE-04・SE-05）、スコア・重みが有限の数であることは Config 検証（VS-48・VS-49）が保証する。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| HG-01 | ハードゲート | 算出対象の QC が 0.0 なら即0点になる | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 0.0 | 0.0 / 0.0 / true / None / None |
| HG-02 | 境界値 | 0.0 の次に小さい 0.1 では即0点にならず、減点合算に進む（結果は下限で 0.0 だが、ハードゲートとは区別される） | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 0.1 | 0.0 / 0.0 / false / −3.605 / −3.605 |
| HG-04 | 境界値 | 同じ 0.0 でも算出対象外なら即0点にならず、減点にも入らない | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-03 = 0.0（算出対象外） | 4.0 / 4.0 / false / 4.0 / 4.0 |
| N-03 | 正常系 | 複数軸の減点が合算される | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01〜QC-03 = 3.0 | 2.5 / 2.5 / false / 2.5 / 2.5 |
| N-04 | 正常系 | 計算値が負なら 0.0 で止め、止める前の値を残す | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01・QC-02 = 1.0 | 0.0 / 0.0 / false / −5.0 / −5.0 |
| N-05 | 正常系 | 重みが調整後スコアにだけ効き、フラットスコアには効かない | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01 = 3.0、QC-01 の重み = 2.0 | 3.0 / 3.5 / false / 3.0 / 3.5 |
| B-01 | 境界値 | 計算値がちょうど 0.0 のときは止める前と同じ 0.0（ハードゲートではない） | 5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | QC-01・QC-02 = 2.0 | 0.0 / 0.0 / false / 0.0 / 0.0 |

### `score_one`

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)。SO の期待値は `result` の5項目（`compute_total_score` と同じ順）。SO は [unit_test_scoring.md](unit_test_scoring.md) にある。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| SE-01 | 正常系 | 成功すると、全 QC のスコアと算出対象フラグを持つ `ScoredJudgement` を返す | Config-B、Raw-B（入力値の所だけ変える） | Config-B、Raw-B のうち QC-02 = `"warning"` | `trace_id`="t-001"、`product_id`="product_b"、`config_version`="v1"、`result` = 2.0 / 2.0 / false / 2.0 / 2.0、`qc_scores` = QC-02 2.0・他 4.0、`qc_eligible` = 全 QC `true` |
| SE-04 | 異常系 | 算出対象の QC が生評価に無ければ `MISSING_QC` | Config-B、Raw-B（入力値の所だけ変える） | Config-B、Raw-B から QC-03 を消す | `ScoringError(MISSING_QC, qc_id="QC-03", trace_id="t-001")`、`detail` = MISSING 文言（`{qc_id}` = QC-03） |
| SE-07 | 異常系 | 算出対象の QC が1つも無ければ `NO_ELIGIBLE_QC` | Config-N（`product_c`、全 QC 算出対象外を直接作る） | Config-N、`product_id: "product_c"`、全 QC `"OK"` | `ScoringError(NO_ELIGIBLE_QC, qc_id=None)`、`detail` = `算出対象の QC がありません（product_id: product_c）` |
| SE-08 | 異常系 | 正規化のエラーは、算出対象の確認より先に返る | Config-N（`product_c`、全 QC 算出対象外を直接作る） | Config-N、`product_id: "product_c"`、QC-01 = `"good"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「good」は正規化マッピングにありません（形式: ternary）` |
| SE-10 | 異常系 | 生評価と Config の `product_id` が違えば例外（値で返さない） | Config-A（`product_a` 用） | Config-A、Raw-B（`product_id: "product_b"`） | `CoreInputError`（`ValueError` を継承）、`code` = `PRODUCT_MISMATCH`、`expected` = "product_a"、`actual` = "product_b"、`str(e)` = `product_id が Config と一致しません（生評価: product_b, Config: product_a）` |
| SO-01 | ハードゲート | 三値の `critical`（→ 0.0）で即0点になる | Config T（`OK`=4.0 / `warning`=2.0 / `critical`=0.0）、5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | Config T、QC-01 = `critical`、他は `OK` | 0.0 / 0.0 / true / None / None |
| SO-06 | 境界値 | プロダクトの上書きで算出対象外にした QC は、`critical` でも即0点にならない | Config T（`OK`=4.0 / `warning`=2.0 / `critical`=0.0）、5軸・全 QC 算出対象・重み 1.0・書いていない QC は 4.0 | Config T、QC-01 をプロダクトの上書きで算出対象外、QC-01 = `critical`、他は `OK` | 4.0 / 4.0 / false / 4.0 / 4.0 |

### 評価軸（QC）の追加（DoD-1-b、`score_one` を通す）

出典: [unit_test_conversion_config.md](unit_test_conversion_config.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| AX-04 | 正常系 | 新しい QC が算出対象外なら、QC を足す前の生評価も1件スコア化できる | Config-B6（YAML-S に QC-06 を算出対象外で足した v1.1 を `product_b` 用にしたもの） | Config-B6、Raw-B | `result` = 4.0 / 4.0 / false / 4.0 / 4.0、`config_version` = "v1.1"、`qc_scores.QC-06` = `None`、`qc_eligible.QC-06` = `false` |
| AX-05 | 異常系 | 新しい QC を算出対象にした版では、QC の無い生評価は `MISSING_QC` になる（だから算出対象にするときに版を上げる） | Config-B6e（QC-06 を算出対象にした v1.2 を `product_b` 用にしたもの） | Config-B6e、Raw-B | `ScoringError(MISSING_QC, qc_id="QC-06", trace_id="t-001")`、`detail` = MISSING 文言（`{qc_id}` = QC-06） |

## 4. 日次集計

設計 3章 3-7。

### `discover_products`

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 誤りにしない。受け付けない入力が無い（0件は DP-02）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DP-01 | 正常系 | 重複を除き、昇順で返す | — | 評価3件のプロダクトが `p2`・`p1`・`p2` | `("p1", "p2")` |
| DP-02 | 境界値 | データが空なら空を返す | — | 評価0件 | `()` |

### `daily_stats`

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DS-01 | 正常系 | 件数・合計・即0点件数と、日次スコア・即0点率を出す | `p1`、基準日 2026-11-26、`window_days` 7、`day` = 2026-11-26 | 11/26 に 3.0、2.5、0.0（即0点） | 件数 3、合計 5.5、即0点 1、日次スコア 1.8333333333、即0点率 0.3333333333 |
| DS-03 | 境界値 | 評価が0件の日は、日次スコア・即0点率を `None` にする（0 で割らない） | `p1`、基準日 2026-11-26、`window_days` 7、`day` = 2026-11-26 | 11/25 に 4.0 だけ | 件数 0、合計 0.0、日次スコア None、即0点率 None |
| DS-09 | 正常系 | 同じ人間評価が複数の評価に付いていても1回だけ数える（N5） | `p1`、基準日 2026-11-26、`window_days` 7、`day` = 2026-11-26 | 同じ `message_id` の評価2件（11/26）の両方に `fb("f1", 11/26, thumbs_down)` | 人間評価の件数 1、thumbs_down 1 |
| DS-12 | 異常系 | 1プロダクト分でないデータは受け付けない（P8） | `p1`、基準日 2026-11-26、`window_days` 7、`day` = 2026-11-26 | 11/26 に `p1` と `p2` の評価が1件ずつ | `CoreInputError`: code = `MIXED_PRODUCTS`、expected = None、actual = ("p1", "p2")、文言 = `1プロダクト分のデータに複数の product_id が含まれています（p1, p2）` |

### `window_stats`

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 確かめない。`start` ≤ `end` は呼び出し元の `aggregate_daily` が `window_days` ≥ 1（VD-14・VD-15）から窓を作るので保証される。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| WS-01 | 正常系 | 平均は「合計 ÷ 件数」で、日ごとの平均の平均ではない | `p1`、基準日 2026-11-26、`window_days` 7（期間は入力に書く。両端を含む） | 11/20 に 4.0 が1件、11/21 に 2.0 が3件、期間 11/20〜11/26 | 件数 4、合計 10.0、平均 2.5（日ごとの平均の平均なら 3.0 になる） |
| WS-02 | 境界値 | 期間の始まりの日は入り、その前日は入らない | `p1`、基準日 2026-11-26、`window_days` 7（期間は入力に書く。両端を含む） | 11/19 に 4.0、11/20 に 3.0、期間 11/20〜11/26 | 件数 1、平均 3.0 |
| WS-04 | 境界値 | 期間内が0件なら平均は `None` | `p1`、基準日 2026-11-26、`window_days` 7（期間は入力に書く。両端を含む） | 期間 11/20〜11/26 に評価なし | 件数 0、合計 0.0、平均 None |

### `aggregate_daily`

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| AG-02 | 境界値 | [B] に6日前（11/20）が入る | `p1`、基準日 2026-11-26、`window_days` 7（[A] 11/26、[B] 11/20〜11/26、[C] 11/19〜11/25、[D] 11/13〜11/19） | 11/20 に 3.0 だけ | [B] 件数 1 |
| AG-03 | 境界値 | [B] に7日前（11/19）は入らない | `p1`、基準日 2026-11-26、`window_days` 7（[A] 11/26、[B] 11/20〜11/26、[C] 11/19〜11/25、[D] 11/13〜11/19） | 11/19 に 3.0 だけ | [B] 件数 0 |
| AG-08 | 正常系 | `days` は14日分を古い順に並べ、データの無い日も件数0で入れる | `p1`、基準日 2026-11-26、`window_days` 7（[A] 11/26、[B] 11/20〜11/26、[C] 11/19〜11/25、[D] 11/13〜11/19） | 11/26 に 4.0 だけ | `days` が14件、最初が 11/13（件数 0）、最後が 11/26（件数 1） |
| AG-12 | 境界値 | 窓より古い評価に、窓の中の日付で付いた人間評価は数えない（D-24） | `p1`、基準日 2026-11-26、`window_days` 7（[A] 11/26、[B] 11/20〜11/26、[C] 11/19〜11/25、[D] 11/13〜11/19） | 11/12 の評価（窓の外）に `fb("f1", 11/26, thumbs_down)`、11/26 に評価 4.0 が1件（人間評価なし） | `days` の 11/26: 評価の件数 1、人間評価の件数 0、人間bad率 None |
| AG-11 | 異常系 | 1プロダクト分でないデータは受け付けない（P8） | `p1`、基準日 2026-11-26、`window_days` 7（[A] 11/26、[B] 11/20〜11/26、[C] 11/19〜11/25、[D] 11/13〜11/19） | `p2` と `p1` の評価が混ざっている（この順で渡す） | `CoreInputError`: code = `MIXED_PRODUCTS`、expected = None、actual = ("p1", "p2")（昇順）、文言 = `1プロダクト分のデータに複数の product_id が含まれています（p1, p2）` |

## 5. 劣化検知

設計 3章 3-8。

### `check_below_floor`（①）

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 誤りにしない。入力は `aggregate_daily` の出力と検証済みの異常検知 Config だけ。窓が空なら SKIPPED（境界値）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DT-01 | 境界値 | 丸めて 3.19 なら 3.2 未満で発火する | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 10・合計 31.94（平均 3.194） | FIRED、値 3.194 |
| DT-02 | 境界値 | 3.195 は四捨五入で 3.20 になり、発火しない（実質の閾値は 3.195: D-39 K15） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 10・合計 31.95（平均 3.195） | NOT_FIRED、値 3.195 |
| DT-03 | 境界値 | ちょうど 3.2 は「未満」ではないので発火しない | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 10・合計 32.0（平均 3.2） | NOT_FIRED、値 3.2 |
| DT-04 | 境界値 | [B] が0件ならスキップ | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 0 | SKIPPED、値 None |

### `check_gradual_decline`（②）

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 同上（①）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DT-05 | 境界値 | ちょうど −0.30 は「以下」なので発火する（差は `diff_for_compare` で取るので、float の `3.5 − 3.8` = −0.2999999999999998 の誤差は入らない: D-32） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 10・合計 35.0（平均 3.5）、[D] 件数 10・合計 38.0（平均 3.8） | FIRED、値 −0.3 |
| DT-06 | 境界値 | −0.29 は発火しない | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 100・合計 351.0（平均 3.51）、[D] 件数 10・合計 38.0（平均 3.8） | NOT_FIRED、値 −0.29 |
| DT-25 | 境界値 | 10進で −0.295 の差は丸めて −0.30 になり発火する（float で引くと −0.29499999999999993 → −0.29 で発火しなくなる: D-32） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 件数 200・合計 641.0（平均 3.205）、[D] 件数 10・合計 35.0（平均 3.5） | FIRED、値 −0.295 |
| DT-08 | 境界値 | [D] が0件ならスキップ | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 平均 3.5、[D] 件数 0 | SKIPPED、値 None |

### `check_sudden_drop`（③）

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 同上（①）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DT-09 | 境界値 | [A] − [C] がちょうど −0.30 で発火する（`diff_for_compare` で取るので誤差は入らない: D-32） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 日次スコア 3.2、[C] 平均 3.5 | FIRED、値 −0.3 |
| DT-10 | 境界値 | −0.29 は発火しない | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 日次スコア 3.21、[C] 平均 3.5 | NOT_FIRED、値 −0.29 |
| DT-12 | 境界値 | [C] が0件ならスキップ | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 日次スコア 3.2、[C] 件数 0 | SKIPPED、値 None |

### `check_hard_gate_spike`（④）

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 同上（①）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DT-13 | 境界値 | 1/29 = 3.448…% は 3.45% で 3% を超え、発火する（率のまま丸めると 0.03 になって発火しなくなる） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 29・即0点 1 | FIRED、値 0.0344827586 |
| DT-14 | 境界値 | ちょうど 3.00% は「超える」ではないので発火しない | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 100・即0点 3 | NOT_FIRED、値 0.03 |
| DT-23 | 境界値 | ちょうど 3.005% は四捨五入で 3.01% になり発火する（件数から `Decimal` で出す: D-24） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 20000・即0点 601 | FIRED、値 0.03005 |
| DT-24 | 境界値 | 3.0045% は 3.00% になり発火しない（float で ×100 すると 3.0044999999999997 になる値だが、件数から出すので誤差は入らない） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 200000・即0点 6009 | NOT_FIRED、値 0.030045 |
| DT-17 | 境界値 | [A] が0件ならスキップ | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 0 | SKIPPED、値 None |

### `detect`

出典: [unit_test_aggregation_detection.md](unit_test_aggregation_detection.md)

**異常系のケースは無い**: 同上（①）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DT-18 | 正常系 | 何も起きていなくても、①〜④の4つの結果をこの順で返す | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 10・平均 4.0・即0点 0、[B][C][D] 平均 4.0 | `criteria` の種別が below_floor・gradual_decline・sudden_drop・hard_gate_spike の順、すべて NOT_FIRED、`alerts` = () |
| DT-19 | 境界値 | スキップした基準も `criteria` に残し、アラートにはしない | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [A] 件数 0、[B][C][D] 平均 4.0 | ①② NOT_FIRED、③④ SKIPPED、`criteria` は4件、`alerts` = () |
| DT-20 | 正常系 | 複数の基準が独立に発火する（設計 3-8 の例） | 検知 Config 既定値（`floor` 3.2、差 −0.3、率 0.03）、`DailyAggregate` を直接作る | [B] 平均 3.15、[D] 平均 3.5、[A] 件数 0 | ① FIRED、② FIRED（値 −0.35）、③④ SKIPPED、`alerts` は①②の2件（この順） |

## 6. ベンチマーク検証

設計 3章 3-9。

### `compare_with_baseline`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| CB-01 | 正常系 | 基準スコアと新スコアが並び、差分は新 − 基準になる | `entry`（t-001、基準 3.5、v1）、`scored`（t-001、新 3.0、v2）、`ctx_config`（run-1、`config_change`）／`ctx_judge`（run-2、`judge_change`、judge-x・p2） | `entry`（基準 3.5）、`scored`（新 3.0）、`ctx_config` | `base_adjusted_score=3.5`、`new_adjusted_score=3.0`、`diff=−0.5` |
| CB-05 | 正常系 | `judge_change` では Judge のモデル・プロンプト版を `ctx` から入れ、基準の版は渡された entry の版になる（main が今の Config で計算し直した entry を渡す: D-42） | `entry`（t-001、基準 3.5、v1）、`scored`（t-001、新 3.0、v2）、`ctx_config`（run-1、`config_change`）／`ctx_judge`（run-2、`judge_change`、judge-x・p2） | `entry`（`config_version="v1"`）、`scored`（`config_version="v1"`）、`ctx_judge` | `kind=judge_change`、`new_judge_model_id="judge-x"`、`new_judge_prompt_version="p2"`、`base_config_version="v1"` |
| CB-06 | 異常系 | テストセットの1件と新スコアの `trace_id` が違えば呼び出し側の誤り | `entry`（t-001、基準 3.5、v1）、`scored`（t-001、新 3.0、v2）、`ctx_config`（run-1、`config_change`）／`ctx_judge`（run-2、`judge_change`、judge-x・p2） | `entry`（`t-001`）、`scored`（`trace_id="t-999"`）、`ctx_config` | `CoreInputError`、`code=TRACE_ID_MISMATCH`、`expected="t-001"`、`actual="t-999"`、文言 `trace_id が一致しません（テストセット: t-001, 新スコア: t-999）` |
| CB-07 | 異常系 | `config_change` なのに Judge のモデル・プロンプト版が渡されたら呼び出し側の誤り | `entry`（t-001、基準 3.5、v1）、`scored`（t-001、新 3.0、v2）、`ctx_config`（run-1、`config_change`）／`ctx_judge`（run-2、`judge_change`、judge-x・p2） | `entry`、`scored`、`ctx_config` のうち `new_judge_model_id="judge-x"`・`new_judge_prompt_version="p2"` | `CoreInputError`、`code=KIND_CONTEXT_MISMATCH`、`expected=None`、`actual=("judge-x", "p2")`、文言 `config_change では Judge の版を指定できません（モデル: judge-x, プロンプト: p2）` |

### `is_degraded`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

**異常系のケースは無い**: 誤りにしない。`diff` は `diff_for_compare` の出力、`threshold` は検証済み（正なら弾く: VD-09）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DG-01 | 境界値 | ちょうど −0.3 はデグレ | `threshold` = −0.3（`det` の既定値） | diff = −0.3、threshold = −0.3 | true |
| DG-02 | 境界値 | −0.29 はデグレでない | `threshold` = −0.3（`det` の既定値） | diff = −0.29、threshold = −0.3 | false |
| DG-03 | 境界値 | 小数の誤差で −0.3 をわずかに上回る値（`3.5 − 3.8`）も、丸めてからデグレと判定する | `threshold` = −0.3（`det` の既定値） | diff = −0.2999999999999998 | true |

### `summarize_runs`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| SR-02 | 正常系 | 同じ `run_id`・同じ `product_id` の結果は1つのまとめになり、件数を数える | `det` 既定値（`degrade_threshold` −0.3）。`product_id` は書いていなければ `product_a`。（基準 → 新）で1件の結果を書く | run-1・product_a の結果3件 | まとめ1つ、`product_id="product_a"`、`count=3` |
| SR-06 | 境界値 | 平均差分が丸めて −0.30 なら、その実行はデグレ | `det` 既定値（`degrade_threshold` −0.3）。`product_id` は書いていなければ `product_a`。（基準 → 新）で1件の結果を書く | run-1: (3.5 → 3.3)、(3.5 → 3.11)（平均 −0.295） | `run_degraded=true` |
| SR-07 | 境界値 | 平均差分が丸めて −0.29 なら、その実行はデグレでない | `det` 既定値（`degrade_threshold` −0.3）。`product_id` は書いていなければ `product_a`。（基準 → 新）で1件の結果を書く | run-1: (3.5 → 3.3)、(3.5 → 3.12)（平均 −0.29） | `run_degraded=false` |
| SR-14 | 異常系 | 1つの `run_id` に `kind` が混ざっていたら誤り | `det` 既定値（`degrade_threshold` −0.3）。`product_id` は書いていなければ `product_a`。（基準 → 新）で1件の結果を書く | run-1: `config_change` 1件・`judge_change` 1件 | `CoreInputError`、`code=MIXED_RUN`、`expected=None`、`actual=("config_change", "judge_change")`、文言 `1つの run_id に異なる kind が混ざっています（run_id: run-1, 値: config_change, judge_change）` |
| SR-19 | 正常系 | 同じ `run_id` でもプロダクトが違えば別のまとめになり、判定も別（混ぜると平均 −0.25 でデグレでなくなる: D-33） | `det` 既定値（`degrade_threshold` −0.3）。`product_id` は書いていなければ `product_a`。（基準 → 新）で1件の結果を書く | run-1: product_a (3.5 → 3.0)×2、product_b (3.5 → 3.5)×2 | まとめ2つ。product_a: `count=2`、`mean_diff=−0.5`、`run_degraded=true`。product_b: `count=2`、`mean_diff=0.0`、`run_degraded=false` |

## 7. キャリブレーション

設計 3章 3-10。

### `build_thumbs_down_rows`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| TD-01 | 正常系 | thumbs_down の付いた評価が載る | 期間 11/13〜11/26、`product_a`。E(id, 日付, 調整後, 止める前, 人間評価…) で評価1件を書く | E(t1, 11/26, 3.5, 3.5, [down "答えがずれている"]) | 1行（`trace_id="t1"`、`comments=("答えがずれている",)`） |
| TD-02 | 正常系 | thumbs_up だけの評価は載らない | 期間 11/13〜11/26、`product_a`。E(id, 日付, 調整後, 止める前, 人間評価…) で評価1件を書く | E(t1, 11/26, 3.5, 3.5, [up]) | `()` |
| TD-05 | 境界値 | 期間の端（開始日・終了日）の評価は載る | 期間 11/13〜11/26、`product_a`。E(id, 日付, 調整後, 止める前, 人間評価…) で評価1件を書く | E(t1, 11/13, …, [down])、E(t2, 11/26, …, [down]) | 2行 |
| TD-06 | 境界値 | 期間の外（開始日の前日・終了日の翌日）の評価は載らない | 期間 11/13〜11/26、`product_a`。E(id, 日付, 調整後, 止める前, 人間評価…) で評価1件を書く | E(t1, 11/12, …, [down])、E(t2, 11/27, …, [down]) | `()` |
| TD-10 | 正常系 | 調整後スコアの高い順に並ぶ（Judge が高く付けたのに人が悪いとしたものが上） | 期間 11/13〜11/26、`product_a`。E(id, 日付, 調整後, 止める前, 人間評価…) で評価1件を書く | E(t1, 2.0, 2.0, [down])、E(t2, 3.8, 3.8, [down]) | (t2, t1) の順 |
| TD-16 | 異常系 | 1プロダクト分のはずのデータに複数のプロダクトが混ざっていたら誤り（P8） | 期間 11/13〜11/26、`product_a`。E(id, 日付, 調整後, 止める前, 人間評価…) で評価1件を書く | E(t1, 11/26, …, [down], product_b)、E(t2, 11/26, …, [down], product_a) | `CoreInputError`、`code=MIXED_PRODUCTS`、`expected=None`、`actual=("product_a", "product_b")`、文言 `1プロダクト分のデータに複数の product_id が含まれています（product_a, product_b）` |

## 8. レポート生成

設計 3章 3-11。

### `build_daily_report`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)。入力値の「上の入力」は前提の `DailyReportInput` のこと。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| RE-02 | 正常系 | 表は4つで、この順に並ぶ | 基準日 11/26・`product_a` の `DailyReportInput`（集計は 11/13〜11/26 の14日分、検知で ① が発火、アラート履歴は 11/20 に ③・11/26 に ①、回帰結果は run-1・run-2、thumbs_down 2行） | 上の入力 | `tables` の `name` が (`criteria`, `daily_trend`, `thumbs_down`, `benchmark_runs`) |
| RE-05 | 正常系 | `daily_trend` は14行で、日付の古い順 | 基準日 11/26・`product_a` の `DailyReportInput`（集計は 11/13〜11/26 の14日分、検知で ① が発火、アラート履歴は 11/20 に ③・11/26 に ①、回帰結果は run-1・run-2、thumbs_down 2行） | 上の入力 | 14行、1行目 11/13・14行目 11/26 |
| RE-07 | 正常系 | データの無い日も行として残る（件数0） | 基準日 11/26・`product_a` の `DailyReportInput`（集計は 11/13〜11/26 の14日分、検知で ① が発火、アラート履歴は 11/20 に ③・11/26 に ①、回帰結果は run-1・run-2、thumbs_down 2行） | 11/15 の評価が0件の集計 | 11/15 の行があり、有効件数 0 |
| RE-14 | 異常系 | 入力の `product_id` と集計の `product_id` が違えば誤り | 基準日 11/26・`product_a` の `DailyReportInput`（集計は 11/13〜11/26 の14日分、検知で ① が発火、アラート履歴は 11/20 に ③・11/26 に ①、回帰結果は run-1・run-2、thumbs_down 2行） | `inp.product_id="product_a"`、`aggregate.product_id="product_b"`、`detection.product_id="product_a"` | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_b"`、文言 `product_id が一致しません（レポート: product_a, 集計: product_b）` |
| RE-22 | 境界値 | 評価も人間評価も0件の日は、平均と率が None になる（0 にしない: P7） | 基準日 11/26・`product_a` の `DailyReportInput`（集計は 11/13〜11/26 の14日分、検知で ① が発火、アラート履歴は 11/20 に ③・11/26 に ①、回帰結果は run-1・run-2、thumbs_down 2行） | 11/15 の `DayStats` が全部0件 | 11/15 の行: 有効件数 0、日次スコア・即0点率・人間bad率・QC ごとの平均 = None |

## 9. その他（丸め・差・削除の基準日・キー・基準日）

設計 3章 3-2・3-12。

### `round_for_compare`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

**異常系のケースは無い**: 確かめない。入力が有限の数であることは、スコアがマッピングの値からしか作られず、`nan`・`inf` を Config 検証で弾くので保証される（VS-48・VS-49・VD-31）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| RC-02 | 境界値 | 第3位が 5 なら切り上げる（Python の `round()` の偶数丸めでは 2.67 になる） | —（小数第2位へ ROUND_HALF_UP） | 2.675 | 2.68 |
| RC-03 | 境界値 | 負の数の .xx5 は 0 から遠い側へ丸める | —（小数第2位へ ROUND_HALF_UP） | −0.295 | −0.30 |
| RC-05 | 正常系 | 小数の誤差（`3.5 − 3.8`）を −0.3 にそろえる | —（小数第2位へ ROUND_HALF_UP） | −0.2999999999999998 | −0.30 |

### `diff_for_compare`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

**異常系のケースは無い**: 同上（`round_for_compare`）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| DF-01 | 正常系 | 差は 新 − 基準 | —（`Decimal` で 新 − 基準） | new = 3.0、base = 3.5 | −0.5 |
| DF-02 | 境界値 | float では −0.29499999999999993 になる組でも、10進どおり −0.295 になる | —（`Decimal` で 新 − 基準） | new = 3.205、base = 3.5 | −0.295（`round_for_compare` で −0.30） |
| DF-04 | 正常系 | `3.5 − 3.8` の誤差が入らない | —（`Decimal` で 新 − 基準） | new = 3.5、base = 3.8 | −0.3（float では −0.2999999999999998） |

### `purge_cutoffs`

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

**異常系**: `today` が `date` でなければ（時刻付きの `datetime` も）`CoreInputError(NOT_A_DATE)`（PC-12。D-48 の例外: D-84）。日数・年数は検証済みなので誤りにしない（VD-18・VD-19）。

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| PC-01 | 正常系 | 評価・人間評価・アラートは366日前（D-81） | `det` 既定値（`retention_years` 1、`pool_retention_days` 90） | today = 2026-11-27 | `evaluations` / `feedbacks` / `alerts` = 2025-11-26 |
| PC-03 | 境界値 | 2/29 をまたぐと、残るのはちょうど1年（2/29 を含む366日） | `det` 既定値（`retention_years` 1、`pool_retention_days` 90） | today = 2028-03-01（基準日 2028-02-29） | `evaluations` = 2027-03-01 |
| PC-07 | 境界値 | テストセットの削除の基準日は、前日（基準日）から回帰の件を選ぶときの起点 `pool_since(基準日)` と同じ日になる。消える件を回帰に使わず、使える件を消さないため（DoD-6-a-2・D-46・D-82） | `det` 既定値（`retention_years` 1、`pool_retention_days` 90） | today = 2026-11-27（基準日 2026-11-26）、`pool_retention_days` = 90 | `benchmark_pool` = `pool_since(2026-11-26)` = 2026-08-29 |

### `compute_idempotency_key`（実装済み）

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| IK-01 | 正常系 | Judge 生評価は `trace_id` と `evaluated_at` でキーを作り、時刻は UTC にそろえる | — | `judge_result`、`{"trace_id": "t1", "evaluated_at": "2026-11-26T10:00:00+09:00"}` | `"judge_result#t1#2026-11-26T01:00:00Z"` |
| IK-03 | 正常系 | `trace_id` の無い人間評価は `product_id/message_id` で代わりにキーを作る（U11 は後回しのまま） | — | `feedback`、`{"identity": {"product_id": "p", "message_id": "m"}, "timestamp": "2026-11-26T01:00:00Z"}` | `"feedback#p/m#2026-11-26T01:00:00Z"` |
| IK-04 | 異常系 | キーに要る項目が無ければエラー | — | `judge_result`、`trace_id` が無い | `IdempotencyKeyError`、文言 `trace_id がありません` |
| IK-09 | 異常系 | UTC にすると 9999 年を超える日時も「不正な日時」にし、読み込みを止めない（D-85） | — | `judge_result`、`evaluated_at = "9999-12-31T23:59:59-01:00"` | `IdempotencyKeyError`、文言 `evaluated_at が不正な日時です（値: '9999-12-31T23:59:59-01:00'）` |
| IK-14 | 境界値 | 小数秒は全桁を残す。マイクロ秒より下だけが違う時刻は別のキー（D-86） | — | `"2026-11-26T10:00:00.123456789+09:00"` | `"judge_result#t1#2026-11-26T01:00:00.123456789Z"` |
| IK-18 | 異常系 | ID に区切り（`#`・`/`）などがあればエラー（D-87） | — | `product_id = "p/m"` | `IdempotencyKeyError`、文言 `identity.product_id に使えない文字があります（値: 'p/m'）` |

### `target_date_jst`（実装済み）

出典: [unit_test_benchmark_report.md](unit_test_benchmark_report.md)

| ケースID | 区分 | 検証目的 | 前提 | 入力 | 期待値 |
|---|---|---|---|---|---|
| TJ-01 | 境界値 | UTC 14:59:59 は JST で同じ日（23:59:59） | — | 2026-11-25T14:59:59Z | 2026-11-25 |
| TJ-02 | 境界値 | UTC 15:00:00 は JST で翌日（0:00） | — | 2026-11-25T15:00:00Z | 2026-11-26 |
| TJ-03 | 異常系 | タイムゾーンの無い日時はエラー（D-25 R1） | — | `datetime(2026, 11, 25)` | `ValueError`、文言 `日時にタイムゾーンがありません（値: datetime.datetime(2026, 11, 25, 0, 0)）` |
| TJ-04 | 異常系 | `datetime` でない値は呼び出し側の誤り（D-88） | — | `date(2026, 11, 25)` | `CoreInputError`、code = `NOT_A_DATE`、文言 `日時（datetime）で渡してください（値: datetime.date(2026, 11, 25)）` |
