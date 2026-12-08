# 単体テスト要件: Config の検証・変換ステップ・1件スコア化のエラー

**対象の仕様**: [設計ドキュメント 3章 3-4 Config の検証](../design/03-core-functions.md#3-4-config-の検証coreconfig_validationpy)、[3-5 変換ステップ](../design/03-core-functions.md#3-5-変換ステップcoreconversionpy)、[3-6 `score_one`](../design/03-core-functions.md#3-6-総合品質スコア化corescoringpy)、[3-15 エラーの型と固定の文言](../design/03-core-functions.md)、[設計検討メモ D-10・D-14・D-20・D-22・D-23・D-24・D-47・D-55〜D-59](../design/design-notes.md)
**関連**: [単体テスト要件: 総合品質スコア化（正常系・ハードゲート）](unit_test_scoring.md)、[単体テスト要件: 減点合算計算・フラットスコア](unit_test_penalty_flat.md)、[要件定義 前準備④ 設定ファイル](../requirements/mock_prep_requirements.md)

この文書は、総合品質スコア化に **入る前** の処理（Config の検証、プロダクト用 Config の合成、正規化）と、`score_one` が返す **エラー** の単体テストケースを並べたもの（全165件）。即0点・減点合算・フラットスコアの計算は、上の関連文書で扱う。5-7 は、評価軸（QC）を足しても既存の評価が通ること（DoD-1-b。D-46 で単体テストの設計のときに書くと決めたもの）を確かめる。

---

## 1. 対象処理の入出力

| 関数 | 処理の目的 | 入力 | 出力 |
|---|---|---|---|
| `validate_scoring_config` | 変換ステップ Config（YAML を読み込んだ中身）を検証して型にする | `raw: Mapping[str, Any]`（キー構造は 3 の「共通の前提」） | `ScoringConfig`。不正なら `ConfigError`（`problems` に問題を全部入れる） |
| `validate_detection_config` | 異常検知 Config を検証して型にする | `raw: Mapping[str, Any]` | `DetectionConfig`。不正なら `ConfigError` |
| `resolve_product_config` | 既定値にプロダクトの上書きを重ね、1プロダクト用の Config を作る | `config: ScoringConfig`、`product_id: str` | `ProductScoringConfig`（全 QC 分の算出対象フラグと重みがそろう） |
| `normalize`（①） | Judge 生評価のラベルを 0.0〜4.0 のスコアにする | `raw: RawJudgeResult`、`config: ProductScoringConfig` | `Mapping[str, float \| None]`（Config の全 QC。生評価に無い QC は `None`）または `ScoringError` |
| `decide_eligibility`（②）／ `decide_weights`（③） | 全 QC の算出対象フラグ・重みを取り出す | `config: ProductScoringConfig` | `Mapping[str, bool]`／`Mapping[str, float]` |
| `score_one` | 変換ステップ → 総合品質スコア化を順に呼ぶ（ここではエラーの経路と、成功時に返す値の形だけを見る） | `raw: RawJudgeResult`、`config: ProductScoringConfig` | `ScoredJudgement` または `ScoringError`。`product_id` が合わなければ `CoreInputError(PRODUCT_MISMATCH)` |

---

## 2. 処理の流れとエラーの出る場所

```mermaid
flowchart TD
    y["YAML の中身（cli が読む）"] --> vs["validate_scoring_config"]
    yd["YAML の中身（cli が読む）"] --> vd["validate_detection_config"]
    vs -->|不正| ce1(["ConfigError<br/>problems: (path, reason)"])
    vd -->|不正| ce2(["ConfigError<br/>problems: (path, reason)"])
    vs -->|ScoringConfig| rp["resolve_product_config<br/>既定値＋プロダクトの上書き"]
    rp --> so["score_one"]
    raw["RawJudgeResult"] --> so
    so --> pm{"product_id が<br/>一致する？"}
    pm -->|いいえ| ve(["CoreInputError<br/>PRODUCT_MISMATCH"])
    pm -->|はい| nm["normalize ①<br/>形式 → 未定義の QC → ラベル"]
    nm -->|誤り| se1(["FORMAT_MISMATCH /<br/>UNKNOWN_QC / UNKNOWN_LABEL"])
    nm -->|全 QC のスコア<br/>無い QC は None| el["decide_eligibility ②<br/>decide_weights ③"]
    el --> z{"算出対象の QC が<br/>1つでもある？"}
    z -->|いいえ| se2(["NO_ELIGIBLE_QC"])
    z -->|はい| m{"算出対象の QC に<br/>None がある？"}
    m -->|はい| se3(["MISSING_QC"])
    m -->|いいえ| ok(["ScoredJudgement<br/>（計算は関連文書で確認）"])

    classDef err fill:#fee2e2,stroke:#dc2626,color:#1f2937
    classDef ok fill:#dcfce7,stroke:#16a34a,color:#1f2937
    class ce1,ce2,ve,se1,se2,se3 err
    class ok ok
```

| ルール | 中身 |
|---|---|
| Config の不正は例外 | 起動時に1回だけ検証し、不正なら `ConfigError`。問題を全部 `problems` に入れてから投げる（P5） |
| 1件の失敗は値 | `normalize`・`score_one` の失敗は `ScoringError` を返す（例外にしない: P4）。ただし `product_id` の不一致は呼び出し側の誤りなので `CoreInputError` |
| 欠けた QC | `normalize` は止めずに `None` にする。算出対象なのに `None` なら `score_one` が `MISSING_QC`（D-20 N2） |
| 誤りは1つだけ返す | 決まった順番（形式 → 未定義の QC → ラベル、各段階の中は QC ID の **文字列の** 昇順。`QC-10` が `QC-2` より先に来るので、QC ID は2桁にそろえる: D-39 K16）で、最初に見つかった1つを返す |
| ラベルの引き方 | `None` かどうかを先に見てから `str(label)` にしてマッピングを引く（`5` と `"5"` は同じ。`5.0` → `"5.0"`、`True` → `"True"` は別物: D-20 N4） |
| 未定義の QC | 値が null でもキーがあれば `UNKNOWN_QC`（D-24） |
| 桁数 | マッピングの値と重みは小数第1位まで（D-22）。異常検知の閾値は小数第2位まで（D-24） |
| 整数と真偽値 | 変換ステップ Config の数値は整数も受け付けて float にする（`4` → 4.0）。`true` / `false` は数として受け付けない（D-24） |
| 文言 | エラーの文言はすべて固定（3-15）。テストで完全一致を確かめる |

---

## 3. テスト設計のルール

* 1ケースにつき1つの検証目的（DAMP）。条件を詰め込みすぎない。
* 「通る値」と「弾かれる値」の境界は必ずペアで作る（表の「ペア」列）。
* `ConfigError` のケースは `problems` を `(path, reason)` の組で **完全一致** で確かめる（件数も含む）。`str(e)` の形（`Config が不正です（{件数}件）: {path}: {reason} / …`、path の昇順）は VS-26 で確かめる。
* `ScoringError` のケースは `kind`・`qc_id`・`trace_id`・`detail`（3-15 の文言と完全一致）を確かめる。
* `CoreInputError` のケースは `code`・`expected`・`actual`・`str(e)`（3-15 の文言と完全一致）を確かめる。`ValueError` を継承していることも確かめる。
* 文言の `{値}` は、値を Python の `repr()` にした形で書いている（例: `-1.0`、`True`、`'yes'`。D-25 U4）。
* 小数の比較は `assertAlmostEqual(実際, 期待, places=9)`。`None` は `assertIsNone`。
* 異常系のケースは、共通の前提から **1か所だけ** 変えて作る（入力値の列には変えた所だけを書く）。

### 共通の前提（フィクスチャ）

| 名前 | 中身 |
|---|---|
| YAML-S（三値） | `config_version: "v1"`、`judge_output_format: ternary`、`normalization: {OK: 4.0, warning: 2.0, critical: 0.0}`、`defaults.eligible`: QC-01〜QC-05 すべて `true`、`defaults.weights`: QC-01〜QC-05 すべて 1.0、`products.product_a`: `eligible: {QC-04: false}`、`weights: {QC-03: 2.0}` |
| YAML-S5（五段階） | YAML-S のうち `judge_output_format: five_level`、`normalization: {5: 4.0, 4: 3.0, 3: 2.0, 2: 1.0, 1: 0.0}`（キーは YAML の整数） |
| YAML-D | `floor: 3.2`、`gradual_threshold: -0.3`、`sudden_threshold: -0.3`、`hard_gate_rate_threshold: 0.03`、`degrade_threshold: -0.3`、`window_days: 7`、`benchmark_report_days: 90`、`pool_retention_days: 90`、`retention_years: 1`、`timezone: Asia/Tokyo` |
| ScoringConfig-S | `ScoringConfig` を **値で作ったもの**: `config_version` "v1"、`judge_output_format` "ternary"、`normalization` {"OK": 4.0, "warning": 2.0, "critical": 0.0}、`qc_ids` = QC-01〜QC-05、`default_eligible` 全 QC `true`、`default_weights` 全 QC 1.0、`product_overrides` = {"product_a": `eligible` {QC-04: `false`}・`weights` {QC-03: 2.0}}。YAML-S を検証した結果と同じ値であることは CF-01 で確かめる |
| Config-B | `ProductScoringConfig` を **値で作ったもの**: `product_id` "product_b"、`config_version` "v1"、三値のマッピング（YAML-S と同じ）、`qc_ids` = QC-01〜QC-05、全 QC 算出対象・重み 1.0。YAML-S を検証・合成した結果と同じ値であることは CF-02 で確かめる |
| Config-A | Config-B のうち `product_id` "product_a"、QC-04 を算出対象外、QC-03 の重み 2.0。同じく CF-02 で確かめる |
| Config-B5 | Config-B のうち `judge_output_format` "five_level"、マッピング {"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0}（キーは文字列）。YAML-S5 を検証・合成した結果と同じ値であることは CF-03 で確かめる |
| Config-N | `ProductScoringConfig` を **直接作ったもの**（`product_id: "product_c"`、YAML-S と同じマッピング、全 QC 算出対象外）。算出対象が無い上書きは Config 検証で弾かれる（VS-39）ため、検証を通さずに作る |
| Config-K | `ProductScoringConfig` を **直接作ったもの**（`product_id: "product_b"`、`config_version: "v1"`、YAML-S と同じ三値のマッピング、`qc_ids` = (`QC-10`, `QC-2`)、両方とも算出対象・重み 1.0）。桁のそろっていない QC ID は運用ルール（2桁にそろえる: D-39 K16）に反するので、検証を通さずに作る |
| Raw-B | `trace_id: "t-001"`、`product_id: "product_b"`、`output_format: "ternary"`、QC-01〜QC-05 すべて `"OK"`（ケースで変えた所だけ書く） |
| MISSING 文言 | `{qc_id} は算出対象ですが、生評価にありません（Judge の出力が欠けていないか、プロダクトの上書きで算出対象外にし忘れていないかを確認してください）` |

---

## 4. 対象外

* 即0点（ハードゲート）と、ラベルから即0点に届くか → [unit_test_scoring.md](unit_test_scoring.md) 5-1・5-5（SO-01〜SO-08）
* 減点合算・フラットスコアの計算 → [unit_test_penalty_flat.md](unit_test_penalty_flat.md)
* YAML ファイルの読み込み（cli の仕事）

---

## 5. テストケース

### 5-1. `validate_scoring_config`

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| VS-01 | 正常系 | — | 正しい三値の Config が型になる | YAML-S | `ScoringConfig`（`config_version`="v1"、`judge_output_format`="ternary"、`qc_ids`=QC-01〜QC-05、`normalization`={"OK": 4.0, "warning": 2.0, "critical": 0.0}、`product_overrides` に product_a） |
| VS-02 | 正常系 | — | 五段階の正規化マッピングのキー（YAML の整数）が文字列にそろう | YAML-S5 | `normalization`={"5": 4.0, "4": 3.0, "3": 2.0, "2": 1.0, "1": 0.0} |
| VS-03 | 正常系 | — | QC の一覧は `defaults.eligible` のキーから決まる | YAML-S | `qc_ids` = QC-01〜QC-05 |
| VS-04 | 異常系 | — | `config_version` が空なら弾く | `config_version: ""` | `ConfigError`、problems = [(`config_version`, `空にはできません`)] |
| VS-05 | 異常系 | — | 知らない出力形式は弾き、マッピングのキーは確かめない（照らし合わせる形式が決まらないため: D-25 U1） | `judge_output_format: binary`（マッピングは YAML-S のまま） | `ConfigError`、problems = [(`judge_output_format`, `ternary か five_level を指定してください（値: 'binary'）`)] |
| VS-06 | 異常系 | — | 三値なのにマッピングのキーが足りなければ弾く | `normalization` から `critical` を消す | `ConfigError`、problems = [(`normalization`, `ternary のラベルと一致しません（足りない: critical, 余分: なし）`)] |
| VS-07 | 異常系 | — | 三値なのにマッピングに余分なキーがあれば弾く | `normalization` に `good: 3.0` を足す | `ConfigError`、problems = [(`normalization`, `ternary のラベルと一致しません（足りない: なし, 余分: good）`)] |
| VS-08 | 異常系 | — | 五段階なのに三値のキーなら弾く | YAML-S のうち `judge_output_format: five_level` だけ変える | `ConfigError`、problems = [(`normalization`, `five_level のラベルと一致しません（足りない: 1, 2, 3, 4, 5, 余分: OK, critical, warning）`)] |
| VS-09 | 境界値 | VS-10 | マッピングの値の上限 4.0 は通る | `OK: 4.0` | `ScoringConfig` |
| VS-10 | 境界値 | VS-09 | 4.0 を超える値は弾く | `OK: 4.1` | `ConfigError`、problems = [(`normalization.OK`, `0.0〜4.0 で指定してください（値: 4.1）`)] |
| VS-11 | 境界値 | VS-12 | マッピングの値の下限 0.0 は通る | `critical: 0.0` | `ScoringConfig` |
| VS-12 | 境界値 | VS-11 | 0.0 を下回る値は弾く | `critical: -0.1` | `ConfigError`、problems = [(`normalization.critical`, `0.0〜4.0 で指定してください（値: -0.1）`)] |
| VS-13 | 境界値 | VS-14 | マッピングの値は小数第1位までなら通る | `warning: 2.1` | `ScoringConfig` |
| VS-14 | 境界値 | VS-13 | 小数第2位がある値は弾く（D-22） | `warning: 2.05` | `ConfigError`、problems = [(`normalization.warning`, `小数第1位までで指定してください（値: 2.05）`)] |
| VS-15 | 異常系 | — | `defaults.weights` に重みの無い QC があれば弾く | `defaults.weights` から QC-05 を消す | `ConfigError`、problems = [(`defaults.weights.QC-05`, `必須の項目がありません`)] |
| VS-16 | 境界値 | VS-17 | 重みの最小 0.1 は通る | `defaults.weights.QC-01: 0.1` | `ScoringConfig` |
| VS-17 | 境界値 | VS-16 | 重み 0.0 は弾く（正の数でない） | `defaults.weights.QC-01: 0.0` | `ConfigError`、problems = [(`defaults.weights.QC-01`, `正の数を指定してください（値: 0.0）`)] |
| VS-18 | 異常系 | — | 負の重みは弾く | `defaults.weights.QC-01: -1.0` | `ConfigError`、problems = [(`defaults.weights.QC-01`, `正の数を指定してください（値: -1.0）`)] |
| VS-19 | 境界値 | VS-20 | 重みは小数第1位までなら通る | `defaults.weights.QC-01: 1.2` | `ScoringConfig` |
| VS-20 | 境界値 | VS-19 | 小数第2位がある重みは弾く（D-22） | `defaults.weights.QC-01: 1.25` | `ConfigError`、problems = [(`defaults.weights.QC-01`, `小数第1位までで指定してください（値: 1.25）`)] |
| VS-21 | 異常系 | — | プロダクトの上書きの重みに知らない QC があれば弾く | `products.product_a.weights: {QC-06: 2.0}` | `ConfigError`、problems = [(`products.product_a.weights.QC-06`, `defaults.eligible に無い QC です`)] |
| VS-22 | 異常系 | — | プロダクトの上書きの算出対象フラグに知らない QC があれば弾く | `products.product_a.eligible: {QC-06: false}` | `ConfigError`、problems = [(`products.product_a.eligible.QC-06`, `defaults.eligible に無い QC です`)] |
| VS-23 | 境界値 | VS-24 | 上書きの重みも最小 0.1 は通る | `products.product_a.weights.QC-03: 0.1` | `ScoringConfig` |
| VS-24 | 境界値 | VS-23 | 上書きの重み 0.0 は弾く | `products.product_a.weights.QC-03: 0.0` | `ConfigError`、problems = [(`products.product_a.weights.QC-03`, `正の数を指定してください（値: 0.0）`)] |
| VS-25 | 異常系 | — | 上書きの重みも小数第2位があれば弾く | `products.product_a.weights.QC-03: 0.15` | `ConfigError`、problems = [(`products.product_a.weights.QC-03`, `小数第1位までで指定してください（値: 0.15）`)] |
| VS-26 | 異常系 | — | 問題が複数あれば1つの `ConfigError` にまとめ（最初の1つで止めない）、`str(e)` は path の昇順でつなぐ | `config_version: ""` かつ `defaults.weights.QC-01: 0.0` | problems = [(`config_version`, `空にはできません`), (`defaults.weights.QC-01`, `正の数を指定してください（値: 0.0）`)]、`str(e)` = `Config が不正です（2件）: config_version: 空にはできません / defaults.weights.QC-01: 正の数を指定してください（値: 0.0）` |
| VS-27 | 正常系 | — | `products` キーが無くても通る（全プロダクトが既定値で動く） | `products` を消す | `ScoringConfig`（`product_overrides` が空） |
| VS-28 | 異常系 | — | 必須のキー `config_version` が無ければ弾く（空とは別の文言） | `config_version` を消す | `ConfigError`、problems = [(`config_version`, `必須の項目がありません`)] |
| VS-29 | 異常系 | — | 必須のキー `normalization` が無ければ弾く | `normalization` を消す | `ConfigError`、problems = [(`normalization`, `必須の項目がありません`)] |
| VS-30 | 正常系 | — | マッピングの値は整数でも受け付け、float になる | `OK: 4`（整数） | `normalization["OK"]` = 4.0（型は float） |
| VS-31 | 正常系 | — | 重みも整数で受け付け、float になる | `defaults.weights.QC-01: 2`（整数） | 重み QC-01 = 2.0（型は float） |
| VS-32 | 異常系 | — | マッピングの値に真偽値は受け付けない（Python では数として扱えてしまうため） | `OK: true` | `ConfigError`、problems = [(`normalization.OK`, `数を指定してください（値: True）`)] |
| VS-33 | 異常系 | — | 重みに真偽値は受け付けない | `defaults.weights.QC-01: false` | `ConfigError`、problems = [(`defaults.weights.QC-01`, `数を指定してください（値: False）`)] |
| VS-34 | 異常系 | VS-35 | 算出対象フラグが真偽値でない文字列なら弾く | `defaults.eligible.QC-01: "yes"` | `ConfigError`、problems = [(`defaults.eligible.QC-01`, `true か false を指定してください（値: 'yes'）`)] |
| VS-35 | 異常系 | VS-34 | 算出対象フラグが整数（`1`）でも弾く（真偽値だけ） | `defaults.eligible.QC-01: 1` | `ConfigError`、problems = [(`defaults.eligible.QC-01`, `true か false を指定してください（値: 1）`)] |
| VS-36 | 異常系 | — | `defaults.weights` にだけある QC（`defaults.eligible` に無い）は弾く | `defaults.weights.QC-06: 1.0` を足す | `ConfigError`、problems = [(`defaults.weights.QC-06`, `defaults.eligible に無い QC です`)] |
| VS-37 | 異常系 | — | 必須のキー `defaults.weights` が丸ごと無ければ弾く | `defaults.weights` を消す | `ConfigError`、problems = [(`defaults.weights`, `必須の項目がありません`)] |
| VS-38 | 異常系 | — | 既定値で算出対象の QC が1つも無ければ弾く | `defaults.eligible` を QC-01〜QC-05 すべて `false`、`products` を消す | `ConfigError`、problems = [(`defaults.eligible`, `算出対象の QC がありません`)] |
| VS-39 | 境界値 | VS-40 | 上書きを重ねた結果、算出対象の QC が1つも無いプロダクトがあれば弾く | `products.product_c.eligible`: QC-01〜QC-05 すべて `false` を足す | `ConfigError`、problems = [(`products.product_c.eligible`, `算出対象の QC がありません`)] |
| VS-40 | 境界値 | VS-39 | 上書きで1つでも算出対象が残れば通る | `products.product_c.eligible`: QC-01〜QC-04 を `false`（QC-05 は既定値の `true`） | `ScoringConfig` |
| VS-41 | 異常系 | — | 範囲外かつ小数第2位があるマッピング値は、範囲の問題1件だけ（D-25 U2） | `OK: 4.15` | `ConfigError`、problems = [(`normalization.OK`, `0.0〜4.0 で指定してください（値: 4.15）`)] |
| VS-42 | 異常系 | — | 0 以下かつ小数第2位がある重みは、正の数の問題1件だけ（D-25 U2） | `defaults.weights.QC-01: -0.15` | `ConfigError`、problems = [(`defaults.weights.QC-01`, `正の数を指定してください（値: -0.15）`)] |
| VS-43 | 異常系 | — | 数でない文字列のマッピング値は、数の問題1件だけで、文字列は引用符付きで書く（D-25 U2・U4） | `OK: "high"` | `ConfigError`、problems = [(`normalization.OK`, `数を指定してください（値: 'high'）`)] |
| VS-44 | 境界値 | VS-02 | 五段階のマッピングも 4.0 を超えれば弾く（D-34） | YAML-S5 のうち `5: 4.1` | `ConfigError`、problems = [(`normalization.5`, `0.0〜4.0 で指定してください（値: 4.1）`)] |
| VS-45 | 境界値 | VS-02 | 五段階のマッピングも 0.0 を下回れば弾く（D-34） | YAML-S5 のうち `1: -0.1` | `ConfigError`、problems = [(`normalization.1`, `0.0〜4.0 で指定してください（値: -0.1）`)] |
| VS-46 | 異常系 | — | 五段階のマッピングも小数第2位があれば弾く（D-34・D-22） | YAML-S5 のうち `3: 2.05` | `ConfigError`、problems = [(`normalization.3`, `小数第1位までで指定してください（値: 2.05）`)] |
| VS-47 | 正常系 | — | データに出てこない（打ち間違えた）プロダクト名の上書きもエラーにしない。コアはプロダクトの一覧を知らず、警告は main の仕事（D-38 K13） | `products.product_a` のキーを `Product_A` に変える | `ScoringConfig`（`product_overrides` のキー = `Product_A`）。`ConfigError` にならない |
| VS-48 | 異常系 | — | マッピングの値に `.nan` は受け付けない。YAML では float になるが、比較がすべて偽になり範囲の確かめをすり抜けうるので「数でない」として弾く（D-47） | `warning: .nan` | `ConfigError`、problems = [(`normalization.warning`, `数を指定してください（値: nan）`)] |
| VS-49 | 異常系 | — | 重みに `.inf` は受け付けない。重みには上限が無いので、範囲ではなく「数でない」として弾く（D-47） | `defaults.weights.QC-01: .inf` | `ConfigError`、problems = [(`defaults.weights.QC-01`, `数を指定してください（値: inf）`)] |
| VS-50 | 異常系 | — | `defaults` が空の対応表でも、`eligible`・`weights` が無いことをそれぞれ弾く。`defaults` 自体が無い（VS-37 の親）ときと違い、対応表としては読めているので中を確かめる | `defaults: {}`、`products` を消す（QC の一覧が決まらず、上書きの QC がすべて「無い QC」になるため） | `ConfigError`、problems = [(`defaults.eligible`, `必須の項目がありません`), (`defaults.weights`, `必須の項目がありません`)] |
| VS-51 | 異常系 | — | 出力形式に文字列でない値（リスト）を書いても、途中で落ちずに形式の誤りとして弾く（誤りは全部 `ConfigError` に集める: P5）。マッピングのキーは確かめない（D-25 U1） | `judge_output_format: [ternary]` | `ConfigError`、problems = [(`judge_output_format`, `ternary か five_level を指定してください（値: ['ternary']）`)] |
| VS-52 | 異常系 | — | 最上位に知らない項目名があれば弾く。`products` の打ち間違いで上書きが黙って消えないようにする（D-55） | `products` のキー名を `product` に変える | `ConfigError`、problems = [(`product`, `知らない項目です`)] |
| VS-53 | 異常系 | — | `defaults` の下に知らない項目名があれば弾く（D-55） | `defaults.weight: {QC-01: 1.0}` を足す（`defaults.weights` はそのまま） | `ConfigError`、problems = [(`defaults.weight`, `知らない項目です`)] |
| VS-54 | 異常系 | — | 上書きの下に知らない項目名があれば弾く。重みの上書きだけが黙って消えないようにする（D-55） | `products.product_a.weights` のキー名を `weight` に変える | `ConfigError`、problems = [(`products.product_a.weight`, `知らない項目です`)] |
| VS-55 | 異常系 | — | QC ID のキーが整数なら弾き、QC の一覧に入れない（重みが無いという誤りを重ねて出さない: D-56） | `defaults.eligible` に `1: true` を足す | `ConfigError`、problems = [(`defaults.eligible.1`, `キーは文字列で指定してください（値: 1）`)] |
| VS-56 | 異常系 | — | 上書きの QC ID のキーが `None`（YAML の `~:`）なら弾く（D-56） | `products.product_a.eligible` に `~: false` を足す | `ConfigError`、problems = [(`products.product_a.eligible.None`, `キーは文字列で指定してください（値: None）`)] |
| VS-57 | 異常系 | — | プロダクト名のキーが整数なら弾く（D-56） | `products` に `1: {weights: {QC-01: 2.0}}` を足す | `ConfigError`、problems = [(`products.1`, `キーは文字列で指定してください（値: 1）`)] |
| VS-58 | 異常系 | VS-02 | 三値のラベルのキーは文字列だけ。整数を文字列にそろえるのは五段階だけ（D-56） | `normalization` に `true: 3.0` を足す | `ConfigError`、problems = [(`normalization.True`, `キーは文字列で指定してください（値: True）`)] |
| VS-59 | 異常系 | VS-02 | 五段階のラベルで、整数と文字列が文字列にそろえてぶつかれば弾く（片方が黙って消えないようにする: D-56） | YAML-S5 に `"5": 3.5` を足す | `ConfigError`、problems = [(`normalization`, `ラベルが重なっています（5）`)] |
| VS-60 | 異常系 | — | Config 全体が対応表でなければ、途中で落ちずに1件だけ弾く（YAML が空のとき: D-57） | `raw` = `None` | `ConfigError`、problems = [(`（ファイル全体）`, `キーと値の組で指定してください（値: None）`)] |
| VS-61 | 正常系 | — | 検証を通った Config の対応表は書き換えられない（D-58） | YAML-S を検証し、`normalization["OK"]`・`default_eligible["QC-01"]`・`default_weights["QC-01"]`・`product_overrides["product_a"]`・`product_overrides["product_a"].weights["QC-03"]` に代入する | どれも `TypeError` |

### 5-2. `validate_detection_config`

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| VD-01 | 正常系 | — | 正しい異常検知 Config が型になる | YAML-D | `DetectionConfig`（各項目が YAML-D と同じ値） |
| VD-02 | 境界値 | VD-03 | `floor` の下限 0.0 は通る | `floor: 0.0` | `DetectionConfig` |
| VD-03 | 境界値 | VD-02 | `floor` が 0.0 を下回れば弾く | `floor: -0.1` | `ConfigError`、problems = [(`floor`, `0.0〜4.0 で指定してください（値: -0.1）`)] |
| VD-04 | 境界値 | VD-05 | `floor` の上限 4.0 は通る | `floor: 4.0` | `DetectionConfig` |
| VD-05 | 境界値 | VD-04 | `floor` が 4.0 を超えれば弾く | `floor: 4.1` | `ConfigError`、problems = [(`floor`, `0.0〜4.0 で指定してください（値: 4.1）`)] |
| VD-06 | 境界値 | VD-07 | 差分の閾値は 0 なら通る（0 以下） | `gradual_threshold: 0.0` | `DetectionConfig` |
| VD-07 | 境界値 | VD-06 | 差分の閾値が正なら弾く | `gradual_threshold: 0.1` | `ConfigError`、problems = [(`gradual_threshold`, `0 以下で指定してください（値: 0.1）`)] |
| VD-08 | 異常系 | — | `sudden_threshold` も正なら弾く | `sudden_threshold: 0.1` | `ConfigError`、problems = [(`sudden_threshold`, `0 以下で指定してください（値: 0.1）`)] |
| VD-09 | 異常系 | — | `degrade_threshold` も正なら弾く | `degrade_threshold: 0.1` | `ConfigError`、problems = [(`degrade_threshold`, `0 以下で指定してください（値: 0.1）`)] |
| VD-10 | 境界値 | VD-11 | 即0点率の閾値の下限 0 は通る | `hard_gate_rate_threshold: 0.0` | `DetectionConfig` |
| VD-11 | 境界値 | VD-10 | 即0点率の閾値が 0 を下回れば弾く | `hard_gate_rate_threshold: -0.01` | `ConfigError`、problems = [(`hard_gate_rate_threshold`, `0〜1 で指定してください（値: -0.01）`)] |
| VD-12 | 境界値 | VD-13 | 即0点率の閾値の上限 1 は通る | `hard_gate_rate_threshold: 1.0` | `DetectionConfig` |
| VD-13 | 境界値 | VD-12 | 即0点率の閾値が 1 を超えれば弾く | `hard_gate_rate_threshold: 1.01` | `ConfigError`、problems = [(`hard_gate_rate_threshold`, `0〜1 で指定してください（値: 1.01）`)] |
| VD-14 | 境界値 | VD-15 | 日数の下限 1 は通る | `window_days: 1` | `DetectionConfig` |
| VD-15 | 境界値 | VD-14 | 日数 0 は弾く | `window_days: 0` | `ConfigError`、problems = [(`window_days`, `1〜90 の整数で指定してください（値: 0）`)] |
| VD-16 | 異常系 | — | 日数が整数でなければ弾く | `window_days: 7.5` | `ConfigError`、problems = [(`window_days`, `1〜90 の整数で指定してください（値: 7.5）`)] |
| VD-17 | 異常系 | — | `benchmark_report_days` も 0 なら弾く | `benchmark_report_days: 0` | `ConfigError`、problems = [(`benchmark_report_days`, `1〜365 の整数で指定してください（値: 0）`)] |
| VD-18 | 異常系 | — | `pool_retention_days` も 0 なら弾く | `pool_retention_days: 0` | `ConfigError`、problems = [(`pool_retention_days`, `1〜365 の整数で指定してください（値: 0）`)] |
| VD-19 | 異常系 | — | `retention_years` も 0 なら弾く | `retention_years: 0` | `ConfigError`、problems = [(`retention_years`, `1〜10 の整数で指定してください（値: 0）`)] |
| VD-20 | 異常系 | — | `timezone` は `Asia/Tokyo` だけ | `timezone: UTC` | `ConfigError`、problems = [(`timezone`, `Asia/Tokyo だけ指定できます（値: 'UTC'）`)] |
| VD-21 | 境界値 | VD-22 | 閾値は小数第2位までなら通る | `floor: 3.25` | `DetectionConfig`（`floor` = 3.25） |
| VD-22 | 境界値 | VD-21 | 小数第3位がある閾値は弾く（D-24） | `floor: 3.255` | `ConfigError`、problems = [(`floor`, `小数第2位までで指定してください（値: 3.255）`)] |
| VD-23 | 境界値 | VD-30 | 率の閾値も小数第3位があれば弾く。2.5%（`0.025`）は書けず、プロトタイプでは整数パーセントにする（D-38 K14） | `hard_gate_rate_threshold: 0.025` | `ConfigError`、problems = [(`hard_gate_rate_threshold`, `小数第2位までで指定してください（値: 0.025）`)] |
| VD-31 | 異常系 | — | 閾値に `.nan` は受け付けない。「0 以下か」の確かめをすり抜けうるので「数でない」として弾く（D-47） | `gradual_threshold: .nan` | `ConfigError`、problems = [(`gradual_threshold`, `数を指定してください（値: nan）`)] |
| VD-24 | 異常系 | — | 必須のキーが無ければ弾く | `floor` を消す | `ConfigError`、problems = [(`floor`, `必須の項目がありません`)] |
| VD-25 | 異常系 | — | 年数も整数でなければ弾く | `retention_years: 1.5` | `ConfigError`、problems = [(`retention_years`, `1〜10 の整数で指定してください（値: 1.5）`)] |
| VD-26 | 正常系 | — | 閾値は整数でも受け付け、float になる（D-25 U3） | `floor: 3`（整数） | `DetectionConfig`（`floor` = 3.0、型は float） |
| VD-27 | 異常系 | — | 閾値に真偽値は受け付けない（D-25 U3） | `floor: true` | `ConfigError`、problems = [(`floor`, `数を指定してください（値: True）`)] |
| VD-28 | 異常系 | — | 日数にも真偽値は受け付けない（Python では `True` が整数 1 として扱えてしまうため: D-25 U3） | `window_days: true` | `ConfigError`、problems = [(`window_days`, `数を指定してください（値: True）`)] |
| VD-29 | 異常系 | — | 範囲外かつ小数第3位がある閾値は、範囲の問題1件だけ（D-25 U2） | `floor: 4.155` | `ConfigError`、problems = [(`floor`, `0.0〜4.0 で指定してください（値: 4.155）`)] |
| VD-30 | 境界値 | VD-23 | 整数パーセント（2% = `0.02`）の率の閾値は通る（D-38 K14） | `hard_gate_rate_threshold: 0.02` | `DetectionConfig`（`hard_gate_rate_threshold` = 0.02） |
| VD-32 | 境界値 | VD-33 | `window_days` の上限 90 は通る（D-59） | `window_days: 90` | `DetectionConfig`（`window_days` = 90） |
| VD-33 | 境界値 | VD-32 | `window_days` が 90 を超えれば弾く（D-59） | `window_days: 91` | `ConfigError`、problems = [(`window_days`, `1〜90 の整数で指定してください（値: 91）`)] |
| VD-34 | 境界値 | VD-35 | `benchmark_report_days` の上限 365 は通る（D-59） | `benchmark_report_days: 365` | `DetectionConfig`（`benchmark_report_days` = 365） |
| VD-35 | 境界値 | VD-34 | `benchmark_report_days` が 365 を超えれば弾く（D-59） | `benchmark_report_days: 366` | `ConfigError`、problems = [(`benchmark_report_days`, `1〜365 の整数で指定してください（値: 366）`)] |
| VD-36 | 異常系 | — | `pool_retention_days` も 365 を超えれば弾く（D-59） | `pool_retention_days: 366` | `ConfigError`、problems = [(`pool_retention_days`, `1〜365 の整数で指定してください（値: 366）`)] |
| VD-37 | 境界値 | VD-38 | `retention_years` の上限 10 は通る（D-59） | `retention_years: 10` | `DetectionConfig`（`retention_years` = 10） |
| VD-38 | 境界値 | VD-37 | `retention_years` が 10 を超えれば弾く（D-59） | `retention_years: 11` | `ConfigError`、problems = [(`retention_years`, `1〜10 の整数で指定してください（値: 11）`)] |
| VD-39 | 異常系 | — | 10項目のほかの名前があれば弾く（打ち間違い: D-55） | `flor: 3.2` を足す（`floor` はそのまま） | `ConfigError`、problems = [(`flor`, `知らない項目です`)] |
| VD-40 | 異常系 | — | Config 全体が対応表でなければ、途中で落ちずに1件だけ弾く（D-57） | `raw` = `None` | `ConfigError`、problems = [(`（ファイル全体）`, `キーと値の組で指定してください（値: None）`)] |

### 5-3. `resolve_product_config`

| ケースID | 区分 | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|
| RP-01 | 正常系 | 上書きの無いプロダクトは既定値そのまま | ScoringConfig-S、`product_b` | 全 QC 算出対象 `true`、重み 1.0 |
| RP-02 | 正常系 | 上書きの算出対象フラグは、書いた QC だけに効く | ScoringConfig-S、`product_a` | QC-04 = `false`、他の QC は `true` |
| RP-03 | 正常系 | 上書きの重みは、書いた QC だけに効く | ScoringConfig-S、`product_a` | QC-03 = 2.0、他の QC は 1.0 |
| RP-04 | 正常系 | あるプロダクトの上書きは、他のプロダクトに影響しない | ScoringConfig-S を `product_a` で合成した後に `product_b` で合成 | `product_b` は QC-03 = 1.0、QC-04 = `true` |
| RP-05 | 正常系 | 正規化マッピングと `config_version` は全プロダクト共通 | ScoringConfig-S を `product_a` と `product_b` で合成 | 両方とも `normalization` と `config_version`（"v1"）が同じ |
| RP-06 | 正常系 | 合成結果に `product_id` が入る | ScoringConfig-S、`product_a` | `product_id` = "product_a" |
| RP-07 | 正常系 | プロダクト名は大文字・小文字を区別し、打ち間違えた上書きは効かずに既定値で動く（D-38 K13） | ScoringConfig-S のうち `product_overrides` のキーを `Product_A` にしたもの（VS-47 の出力と同じ形）、`product_a` | 全 QC が算出対象・重み 1.0（QC-04 = `true`、QC-03 = 1.0） |

### 5-3b. 共通の前提と、検証・合成の出力のつながり

共通の前提（ScoringConfig-S・Config-A/B/B5）は値で定義しているので、他のケースは検証・合成の関数に頼らずに確かめられる。その値が、本物の Config ファイル（YAML-S・YAML-S5）を検証・合成した結果と同じであることを、ここで1回だけ確かめる。前提を値で書き写し間違えても、他のケースが誤った前提のまま通ることを防ぐ。

| ケースID | 区分 | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|
| CF-01 | 正常系 | YAML-S を検証した結果が ScoringConfig-S と同じ | YAML-S を `validate_scoring_config` | ScoringConfig-S と等しい |
| CF-02 | 正常系 | YAML-S を検証・合成した結果が Config-A・Config-B と同じ | YAML-S を検証し、`resolve_product_config(…, "product_a")`・`(…, "product_b")` | それぞれ Config-A・Config-B と等しい |
| CF-03 | 正常系 | YAML-S5 を検証・合成した結果が Config-B5 と同じ（五段階のキーが文字列になっていることも含む） | YAML-S5 を検証し、`resolve_product_config(…, "product_b")` | Config-B5 と等しい |

### 5-4. `normalize`（①）

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| NM-01 | 正常系 | — | 三値のラベルがマッピングどおりのスコアになる | Config-B、Raw-B のうち QC-02 = `"warning"`、QC-03 = `"critical"` | QC-01 = 4.0、QC-02 = 2.0、QC-03 = 0.0、QC-04 = 4.0、QC-05 = 4.0 |
| NM-02 | 正常系 | — | 五段階のラベルがマッピングどおりのスコアになる | Config-B5、`output_format: "five_level"`、QC-01 = `4`、QC-02 = `1`、他は `5` | QC-01 = 3.0、QC-02 = 0.0、他は 4.0 |
| NM-03 | 正常系 | NM-04 | 五段階のラベルが整数でもスコアになる | Config-B5、QC-01 = `5`（整数）、他は `5` | QC-01 = 4.0 |
| NM-04 | 正常系 | NM-03 | 五段階のラベルが文字列でも同じスコアになる | Config-B5、QC-01 = `"5"`（文字列）、他は `5` | QC-01 = 4.0 |
| NM-05 | 正常系 | NM-06 | 生評価にキーが無い QC は `None` になる（エラーにしない）。欠けて困るかどうかは「算出対象か」で決まり、`normalize` は算出対象を見ない（3-5）。算出対象の QC が欠けていれば `score_one` が `MISSING_QC` を返し（SE-04）、算出対象外なら欠けていても通る（SE-03）。ここで止めると、上書きで算出対象外にした QC や、算出対象外で足した QC（AX-03）が無い正当な生評価まで止まる | Config-B、Raw-B から QC-05 を消す | QC-05 = `None`、他は 4.0 |
| NM-06 | 正常系 | NM-05 | 値が null の QC も `None` になる（理由は NM-05 と同じ） | Config-B、Raw-B の QC-05 = `None` | QC-05 = `None`、他は 4.0 |
| NM-07 | 正常系 | — | 返す値には、生評価の QC 数に関係なく Config の全 QC が入る | Config-B、生評価は QC-01・QC-02 だけ（`"OK"`） | キーが QC-01〜QC-05 の5つ（QC-03〜QC-05 は `None`） |
| NM-08 | 正常系 | — | 算出対象外の QC もスコアにする（算出対象かどうかは見ない） | Config-A、`product_id: "product_a"`、QC-04 = `"warning"` | QC-04 = 2.0 |
| NM-09 | 異常系 | — | 出力形式が Config と違えば `FORMAT_MISMATCH` | Config-B、`output_format: "five_level"` | `ScoringError(FORMAT_MISMATCH, qc_id=None)`、`detail` = `出力形式が Config と一致しません（生評価: five_level, Config: ternary）` |
| NM-10 | 異常系 | — | 形式の確認は、未定義の QC の確認より先 | Config-B、`output_format: "five_level"`、QC-06 = `"OK"` を足す | `ScoringError(FORMAT_MISMATCH, qc_id=None)`、`detail` = `出力形式が Config と一致しません（生評価: five_level, Config: ternary）` |
| NM-11 | 異常系 | — | Config に無い QC があれば `UNKNOWN_QC` | Config-B、QC-06 = `"OK"` を足す | `ScoringError(UNKNOWN_QC, qc_id="QC-06")`、`detail` = `QC-06 は Config に定義がありません` |
| NM-12 | 異常系 | — | 未定義の QC が複数あれば、QC ID の昇順で最初の1つを返す | Config-B、QC-07 = `"OK"`、QC-06 = `"OK"` を足す | `ScoringError(UNKNOWN_QC, qc_id="QC-06")`、`detail` = `QC-06 は Config に定義がありません` |
| NM-13 | 異常系 | — | 未定義の QC の確認は、ラベルの確認より先（ラベルの誤りの方が QC ID が小さくても） | Config-B、QC-01 = `"good"`、QC-06 = `"OK"` を足す | `ScoringError(UNKNOWN_QC, qc_id="QC-06")`、`detail` = `QC-06 は Config に定義がありません` |
| NM-14 | 異常系 | — | マッピングに無いラベルは `UNKNOWN_LABEL` | Config-B、QC-01 = `"good"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「good」は正規化マッピングにありません（形式: ternary）` |
| NM-15 | 異常系 | — | ラベルの誤りが複数あれば、QC ID の昇順で最初の1つを返す | Config-B、QC-04 = `"bad"`、QC-02 = `"good"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-02")`、`detail` = `QC-02 のラベル「good」は正規化マッピングにありません（形式: ternary）` |
| NM-16 | 異常系 | — | ラベルの大文字・小文字は区別する | Config-B、QC-01 = `"ok"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「ok」は正規化マッピングにありません（形式: ternary）` |
| NM-17 | 境界値 | — | 五段階の範囲外の数は `UNKNOWN_LABEL` | Config-B5、`output_format: "five_level"`、QC-01 = `6` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「6」は正規化マッピングにありません（形式: five_level）` |
| NM-18 | 異常系 | NM-03 | 小数のラベル `5.0` は `"5.0"` になり、`5` とは別物。今のままエラーにし、T1 で見直す（D-38 K12・U24） | Config-B5、`output_format: "five_level"`、QC-01 = `5.0` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「5.0」は正規化マッピングにありません（形式: five_level）` |
| NM-19 | 異常系 | — | 真偽値のラベルは `"True"` になり、マッピングに無い | Config-B5、`output_format: "five_level"`、QC-01 = `True` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「True」は正規化マッピングにありません（形式: five_level）` |
| NM-20 | 異常系 | — | エラーには生評価の `trace_id` が入る | NM-14 と同じ | `ScoringError.trace_id` = "t-001" |
| NM-21 | 異常系 | NM-06 | 未定義の QC は、値が null でもキーがあれば `UNKNOWN_QC`（D-24） | Config-B、QC-06 = `None` を足す | `ScoringError(UNKNOWN_QC, qc_id="QC-06")`、`detail` = `QC-06 は Config に定義がありません` |
| NM-22 | 正常系 | NM-23 | 五段階の `1`〜`5` のすべてがマッピングどおりのスコアになる（D-34） | Config-B5、`output_format: "five_level"`、QC-01 = `1`、QC-02 = `2`、QC-03 = `3`、QC-04 = `4`、QC-05 = `5` | QC-01 = 0.0、QC-02 = 1.0、QC-03 = 2.0、QC-04 = 3.0、QC-05 = 4.0 |
| NM-23 | 境界値 | NM-22 | 五段階の下側の範囲外（`0`）も `UNKNOWN_LABEL`（上側は NM-17） | Config-B5、`output_format: "five_level"`、QC-01 = `0` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「0」は正規化マッピングにありません（形式: five_level）` |
| NM-24 | 異常系 | NM-12 | 未定義の QC の確認順は文字列の昇順で、`QC-10` が `QC-2` より先になる（D-39 K16） | Config-B、Raw-B に `QC-2` = `"OK"`、`QC-10` = `"OK"` を足す | `ScoringError(UNKNOWN_QC, qc_id="QC-10")`、`detail` = `QC-10 は Config に定義がありません` |
| NM-25 | 異常系 | NM-15 | ラベルの確認順も文字列の昇順（D-39 K16） | Config-K、`QC-2` = `"good"`、`QC-10` = `"bad"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-10")`、`detail` = `QC-10 のラベル「bad」は正規化マッピングにありません（形式: ternary）` |
| NM-26 | 異常系 | NM-16 | ラベルの前後の空白は取り除かず、そのまま引く（`"OK "`・`" OK"` は `"OK"` とは別物。D-61） | Config-B、QC-01 = `"OK "`／`" OK"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「OK 」は正規化マッピングにありません（形式: ternary）`（`" OK"` も同じ形） |

### 5-5. `decide_eligibility`（②）／ `decide_weights`（③）

| ケースID | 区分 | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|
| DE-01 | 正常系 | 全 QC の算出対象フラグを返す | Config-A | QC-01〜QC-03・QC-05 = `true`、QC-04 = `false` |
| DW-01 | 正常系 | 全 QC の重みを返す | Config-A | QC-03 = 2.0、他は 1.0 |

### 5-5b. 書き換えられないこと

`ProductScoringConfig` と、`normalize`・`decide_eligibility`・`decide_weights` が返す Mapping は読み取り専用（`types.MappingProxyType`。D-60）。`score_one` が返す `ScoredJudgement` の `qc_scores`・`qc_eligible` も同じ（D-63）。後の処理（`score_one` など）が誤って書き換えても、他の評価やプロダクトに影響しないようにする。

| ケースID | 区分 | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|
| IM-01 | 異常系 | 合成結果の `normalization`・`eligible`・`weights` は、値の代入も削除もできない | ScoringConfig-S、`product_a` | どちらも `TypeError` |
| IM-02 | 正常系 | `ProductScoringConfig` を作った後に、渡した元の dict を書き換えても影響しない | Config-B と同じ値の dict で作り、元の dict を書き換える | Config-B と等しいまま |
| IM-03 | 正常系 | 合成しても、元の `ScoringConfig` は変わらない | ScoringConfig-S を `product_a` で合成 | ScoringConfig-S と等しいまま |
| IM-04 | 異常系 | `normalize`・`decide_eligibility`・`decide_weights` が返す Mapping には代入できない | Config-B・Raw-B／Config-A | `TypeError` |
| IM-05 | 異常系 | `score_one` が返す `ScoredJudgement` の `qc_scores`・`qc_eligible` は、値の代入も削除もできない（D-63） | Config-A、`product_id: "product_a"`、QC-04 を消す、他は `"OK"` | どちらも `TypeError` |
| IM-06 | 正常系 | `ScoredJudgement` を作った後に、渡した元の dict を書き換えても影響しない（D-63） | `qc_scores` = {QC-01: 4.0, QC-02: `None`}、`qc_eligible` = {QC-01: `true`, QC-02: `false`} の dict で作り、元の dict を書き換える | 作ったときの値のまま |

### 5-6. `score_one`: 成功時の値の形とエラーの経路

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| SE-01 | 正常系 | — | 成功すると、全 QC のスコアと算出対象フラグを持つ `ScoredJudgement` を返す | Config-B、Raw-B のうち QC-02 = `"warning"` | `trace_id`="t-001"、`product_id`="product_b"、`config_version`="v1"、`result` = 2.0 / 2.0 / false / 2.0 / 2.0、`qc_scores` = QC-02 2.0・他 4.0、`qc_eligible` = 全 QC `true` |
| SE-02 | 正常系 | — | プロダクトの上書き（重み）が計算まで届く | Config-A、`product_id: "product_a"`、QC-03 = `"warning"`、他は `"OK"` | `result` = 0.0 / 2.0 / false / 0.0 / 2.0、`qc_eligible.QC-04` = `false` |
| SE-03 | 正常系 | SE-04 | 算出対象外の QC が生評価に無くても成功する | Config-A、`product_id: "product_a"`、QC-04 を消す、他は `"OK"` | `result` = 4.0 / 4.0 / false / 4.0 / 4.0、`qc_scores.QC-04` = `None` |
| SE-04 | 異常系 | SE-03 | 算出対象の QC が生評価に無ければ `MISSING_QC` | Config-B、Raw-B から QC-03 を消す | `ScoringError(MISSING_QC, qc_id="QC-03", trace_id="t-001")`、`detail` = MISSING 文言（`{qc_id}` = QC-03） |
| SE-05 | 異常系 | — | 算出対象の QC の値が null でも `MISSING_QC` | Config-B、Raw-B の QC-03 = `None` | `ScoringError(MISSING_QC, qc_id="QC-03")`、`detail` = MISSING 文言（`{qc_id}` = QC-03） |
| SE-06 | 異常系 | — | 欠けた算出対象の QC が複数あれば、QC ID の昇順で最初の1つを返す | Config-B、Raw-B から QC-05 と QC-02 を消す | `ScoringError(MISSING_QC, qc_id="QC-02")`、`detail` = MISSING 文言（`{qc_id}` = QC-02） |
| SE-07 | 異常系 | — | 算出対象の QC が1つも無ければ `NO_ELIGIBLE_QC` | Config-N、`product_id: "product_c"`、全 QC `"OK"` | `ScoringError(NO_ELIGIBLE_QC, qc_id=None)`、`detail` = `算出対象の QC がありません（product_id: product_c）` |
| SE-08 | 異常系 | — | 正規化のエラーは、算出対象の確認より先に返る | Config-N、`product_id: "product_c"`、QC-01 = `"good"` | `ScoringError(UNKNOWN_LABEL, qc_id="QC-01")`、`detail` = `QC-01 のラベル「good」は正規化マッピングにありません（形式: ternary）` |
| SE-09 | 異常系 | — | 正規化のエラーがそのまま返り、`trace_id` が入る | Config-B、`output_format: "five_level"` | `ScoringError(FORMAT_MISMATCH, trace_id="t-001")`、`detail` = `出力形式が Config と一致しません（生評価: five_level, Config: ternary）` |
| SE-10 | 異常系 | — | 生評価と Config の `product_id` が違えば例外（値で返さない） | Config-A、Raw-B（`product_id: "product_b"`） | `CoreInputError`（`ValueError` を継承）、`code` = `PRODUCT_MISMATCH`、`expected` = "product_a"、`actual` = "product_b"、`str(e)` = `product_id が Config と一致しません（生評価: product_b, Config: product_a）` |
| SE-11 | 異常系 | — | `product_id` の不一致は、正規化のエラーより先に見つかる | Config-A、Raw-B のうち `output_format: "five_level"` | `CoreInputError`、`code` = `PRODUCT_MISMATCH`、`str(e)` = `product_id が Config と一致しません（生評価: product_b, Config: product_a）` |
| SE-12 | 異常系 | SE-06 | 欠けた算出対象の QC の確認順も文字列の昇順（D-39 K16） | Config-K、生評価に QC が1つも無い（`trace_id: "t-001"`、`product_id: "product_b"`、`ternary`） | `ScoringError(MISSING_QC, qc_id="QC-10", trace_id="t-001")`、`detail` = MISSING 文言（`{qc_id}` = QC-10） |

### 5-7. 評価軸（QC）の追加: DoD-1-b

設計概要 4-3 の「評価軸は置き換えずに足していく」を、Config の検証から1件スコア化まで通して確かめる。新しい QC は、まず算出対象外で足して様子を見て（設計概要 3-2）、算出対象にするときに Config の版を上げる（3章 3-14 の N2）という運用を前提にする。

| 名前 | 中身 |
|---|---|
| YAML-S6 | YAML-S に QC-06 を足したもの。`config_version: "v1.1"`、`defaults.eligible.QC-06: false`、`defaults.weights.QC-06: 1.0`（`products.product_a` の上書きは YAML-S のまま） |
| YAML-S6e | YAML-S6 のうち `config_version: "v1.2"`、`defaults.eligible.QC-06: true`（新しい QC を算出対象にした版） |
| Config-B6 / Config-B6e | YAML-S6 / YAML-S6e を検証して `product_b` 用にしたもの |

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| AX-01 | 正常系 | — | QC を足した Config も検証を通り、QC の一覧に新しい QC が入る | YAML-S6 を `validate_scoring_config` | `ConfigError` にならない。QC の一覧 = QC-01〜QC-06 |
| AX-02 | 正常系 | — | 足した QC は全プロダクトにそろい、既存の上書きはそのまま残る | YAML-S6 を検証して `resolve_product_config(…, "product_a")` | QC-06 は算出対象外・重み 1.0。QC-04 は算出対象外、QC-03 の重みは 2.0（YAML-S と同じ） |
| AX-03 | 正常系 | — | QC を足す前の生評価（新しい QC が無い）も正規化でき、新しい QC は `None` になる | Config-B6、Raw-B（QC-01〜QC-05 が `"OK"`、QC-06 なし） | `{QC-01〜QC-05: 4.0, QC-06: None}`。エラーにならない |
| AX-04 | 正常系 | AX-05 | 新しい QC が算出対象外なら、QC を足す前の生評価も1件スコア化できる | Config-B6、Raw-B | `result` = 4.0 / 4.0 / false / 4.0 / 4.0、`config_version` = "v1.1"、`qc_scores.QC-06` = `None`、`qc_eligible.QC-06` = `false` |
| AX-05 | 異常系 | AX-04 | 新しい QC を算出対象にした版では、QC の無い生評価は `MISSING_QC` になる（だから算出対象にするときに版を上げる） | Config-B6e、Raw-B | `ScoringError(MISSING_QC, qc_id="QC-06", trace_id="t-001")`、`detail` = MISSING 文言（`{qc_id}` = QC-06） |
| AX-06 | 正常系 | — | 算出対象外の新しい QC は、0.0 でも即0点にも減点にも効かず、スコアだけは残る（様子見のデータがたまる） | Config-B6、Raw-B に QC-06 = `"critical"` を足す | `result` = 4.0 / 4.0 / false / 4.0 / 4.0、`qc_scores.QC-06` = 0.0 |
| AX-07 | 正常系 | — | 新しい QC を算出対象にすると、調整後スコアとフラットスコアの両方に効く | Config-B6e、Raw-B に QC-06 = `"warning"` を足す | `result` = 2.0 / 2.0 / false / 2.0 / 2.0（`4.0 − 0.5 × 1.0 × (4.0 − 2.0)²`） |
| AX-08 | 正常系 | SE-01 | 算出対象外の QC を足しても、既存の QC だけで出したスコアは変わらない（足す前後で比べられる） | Config-B6、Raw-B のうち QC-02 = `"warning"` | `result` = 2.0 / 2.0 / false / 2.0 / 2.0（SE-01 と同じ）。`config_version` だけが "v1.1" になる |

---

## 6. 補足

* 期待値の計算例: SE-02 は QC-03 = 2.0・重み 2.0 なので、調整後 `4.0 − 0.5 × 2.0 × 2.0² = 0.0`、フラット `4.0 − 0.5 × 1.0 × 2.0² = 2.0`。SE-03 は QC-04 が算出対象外なので減点なしの 4.0。
* SE-01〜SE-03 の `result` の値は、計算の正しさではなく「成功の経路を通ったこと」を見るために書いている。計算そのものは関連文書で確かめる。
* VS-08 の「余分」のラベルは文字列の昇順（大文字が先）なので `OK, critical, warning` になる。
* ID は他の文書（HG・N・B・IH・PS・SO・EX・PN・FL・CL など）とかぶらないようにしている。5-7 の AX は「評価軸（axis）の追加」、5-3b の CF は「共通の前提（fixture）」、5-5b の IM は「書き換えられない（immutable）」。
* 5-7 は Config の検証と1件スコア化までを見る。足した QC が日次集計の QC ごとの平均にどう出るか（算出対象外の評価やスコアが `None` の評価は数えないので、足す前の日は件数0で `None`）は、[集計・検知の文書](unit_test_aggregation_detection.md) の DS-04・DS-05 と同じ規則で決まる。
* 以前ここに挙げていた未確認11点（`ConfigError` の持ち方、weights だけにある QC、`products` が無いとき、必須キーが無いとき、整数・真偽値、算出対象フラグの型、`timezone`、閾値の桁数、算出対象が無い上書き、null の未定義 QC、`detail` の文言）は、[設計検討メモ D-24](../design/design-notes.md) と [3章 3-15](../design/03-core-functions.md) で決まり、ケースに入れた。

### 決まったこと（D-25）

| # | 旧・未確認 | 決まった形 | ケース |
|---|---|---|---|
| U1 | `judge_output_format` が不明なときのマッピングのキー | 確かめない。problems は形式の1件だけ | VS-05 |
| U2 | 1つの値が複数の規則に反するとき | 1件だけ。数か → 範囲 → 小数の桁数 の順で最初に反した規則 | VS-41〜VS-43・VD-29 |
| U3 | 異常検知 Config の整数・真偽値 | 変換ステップ Config と同じ。整数は float にし、真偽値は日数・年数でも弾く | VD-26〜VD-28 |
| U4 | 文言の `{値}` の書き方 | Python の `repr()`（文字列は引用符付き） | VS-05・VS-34・VS-43・VD-20 ほか |

### #2 のレビュー後の決定（D-34〜D-39）

| 決定 | 中身 | ケース |
|---|---|---|
| D-34 | 五段階は通しのテストに入れず、①正規化・1件スコア化・Config 検証の単体テストだけで保証する（形式が効くのは①だけ） | NM-22・NM-23・VS-44〜VS-46、[スコア化の文書](unit_test_scoring.md) の SO-09 |
| D-38 K12 | float のラベル（`5.0`）は `"5.0"` で引くので `UNKNOWN_LABEL`。今のままエラーにし、T1 で見直す（U24） | NM-18 |
| D-38 K13 | 上書きのプロダクト名を打ち間違えてもエラーにせず、そのプロダクトは既定値で動く（警告は main） | VS-47・RP-07 |
| D-38 K14 | ④の閾値は小数第2位までなので、2.5% は書けない。プロトタイプでは整数パーセントにする | VD-23・VD-30 |
| D-39 K16 | QC の確認順は文字列の昇順なので `QC-10` が `QC-2` より先に来る。QC ID は2桁にそろえる | NM-24・NM-25・SE-12（Config-K） |

### 単体テストの設計で決め、設計に反映したこと（D-47）

| # | 決めたこと | 理由 | ケース |
|---|---|---|---|
| D-47 | `.nan`・`.inf`・`-.inf`（YAML で float になる有限でない数）は、マッピングの値・重み・閾値のどれでも「数でない」として弾く（文言は `数を指定してください（値: {値}）`） | `nan` は比較がすべて偽になるので、書き方しだいで範囲・正の数・0 以下の確かめを通ってしまう。`inf` の重みには上限の確かめが無い。ここで弾けば、スコア・差・閾値はすべて有限の数になり、丸め（`round_for_compare`）や減点合算に異常な値が届かない（[README 4章](README.md#4-関数とテスト要件の対応)）。3章 3-4 の規則と 3-15 の「数でない」の行に反映した（[D-47](../design/design-notes.md)） | VS-48・VS-49・VD-31 |
