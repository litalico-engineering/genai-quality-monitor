# 単体テスト要件: ベンチマーク検証・キャリブレーション・レポート生成・その他

**対象の仕様**: [設計ドキュメント 3章 3-9 ベンチマーク検証](../design/03-core-functions.md#3-9-ベンチマーク検証corebenchmarkpy)、[3-10 キャリブレーション](../design/03-core-functions.md#3-10-キャリブレーションcorecalibrationpy)、[3-11 レポート生成](../design/03-core-functions.md#3-11-レポート生成corereportpy)、[3-12 その他](../design/03-core-functions.md#3-12-その他coreidempotencypycoretimeutilpy)
**関連**: [設計検討メモ D-7・D-11・D-12・D-15・D-17・D-20・D-21・D-24・D-29・D-30・D-32・D-33・D-37・D-38・D-40・D-41・D-42・D-44・D-45・D-49・D-50・D-51・D-52・D-53・D-54・D-68・D-69・D-70・D-71・D-72・D-73・D-74・D-75・D-76・D-77・D-81・D-82・D-83・D-84・D-90・D-91・D-93](../design/design-notes.md)、[3-15 エラーの型と固定の文言](../design/03-core-functions.md#3-15-エラーの型と固定の文言2026-11-27-決定-d-24)、[単体テスト要件: 総合品質スコア化](unit_test_scoring.md)、[単体テスト要件: 減点合算計算・フラットスコア](unit_test_penalty_flat.md)

この文書は、ベンチマーク検証（差分・デグレ判定・実行1回分のまとめ）、thumbs_down の一覧、日次レポートの組み立て、閾値比較の丸め、削除の基準日、冪等性キー・JST 日付の単体テストケースを並べたもの（全193件）。

---

## 1. 対象処理の入出力

| 関数 | 処理の目的 | 入力 | 出力 |
|---|---|---|---|
| `round_for_compare` | 閾値と比べる前に、小数第3位を四捨五入して小数第2位にする（P6・N1） | `x: float` | `float` |
| `diff_for_compare` | 閾値と比べる差を、2つの値を `Decimal(str(値))` にしてから引いて出す（P6・D-32） | `new: float`、`base: float` | `float`（Decimal の差を float に戻したもの） |
| `compare_with_baseline` | テストセット1件の基準スコアと新スコアを並べる | `entry: BenchmarkPoolEntry`、`scored: ScoredJudgement`、`ctx: RunContext` | `BenchmarkRunResult`（`diff` = 調整後の新 − 基準、`flat_diff` = フラットの新 − 基準。どちらも `diff_for_compare` で取る: D-30・D-32） |
| `is_degraded` | 差分がデグレか | `diff: float`、`threshold: float`（−0.3） | `bool`（`round_for_compare(diff) <= threshold`） |
| `summarize_runs` | 回帰結果を **`run_id` × `product_id`** ごとにまとめる（D-33） | `results: Sequence[BenchmarkRunResult]`、`threshold: float` | `tuple[BenchmarkSummary, ...]`（実行日時の新しい順 → `run_id` 昇順 → `product_id` 昇順） |
| `build_thumbs_down_rows` | thumbs_down の付いた評価を一覧にする | `records: Sequence[EvaluationWithFeedback]`、`start: date`、`end: date` | `tuple[ThumbsDownRow, ...]`（各行に同じ人間評価が付いた行数 `shared_feedback_rows` を持つ: D-37。並びは調整後スコア降順 → 止める前の値降順・None は最後 → `trace_id` 昇順） |
| `build_daily_report` | 1プロダクト・1日分のレポートの中身を組み立てる | `inp: DailyReportInput` | `Report` |
| `purge_cutoffs` | 保持期間の削除の基準日を出す | `today: date`、`cfg: DetectionConfig` | `PurgeCutoffs`（`evaluations` / `feedbacks` / `alerts` / `benchmark_pool`） |
| `pool_since` | 回帰の件を選ぶ起点を出す（D-82） | `base_date: date`、`cfg: DetectionConfig` | `date`（`base_date − (pool_retention_days − 1)`） |
| `compute_idempotency_key`（実装済み） | 重複排除のキーを作る | `event_type: str`、`payload: Mapping[str, Any]` | `str`（`{event_type}#{trace_id}#{UTC の timestamp}`。`feedback` で `trace_id` が無い・null のときは `feedback#{product_id}/{message_id}#{UTC の timestamp}`: D-29） |
| `target_date_jst`（実装済み） | UTC の日時を JST の日付にする | `dt: datetime`（タイムゾーン付き） | `date` |

---

## 2. ルール

### 2-1. デグレ判定と4パターン（D-7・D-12）

```mermaid
flowchart LR
    d["差分 = diff_for_compare(新スコア, 基準スコア)<br/>（Decimal で引く: D-32）"] --> r["round_for_compare<br/>（小数第2位に四捨五入）"] --> q{"≤ −0.3 ？"}
    q -->|はい| deg["デグレ"]
    q -->|いいえ| ok["デグレでない"]
```

| | 判定: デグレ（差分 ≤ −0.3） | 判定: デグレでない |
|---|---|---|
| **正解: 劣化系（5件）** | 陽性 | **偽陰性**（差分 −0.29 の件） |
| **正解: 正常系（5件）** | **偽陽性**（差分ちょうど −0.3 の件） | 陰性 |

* 判定は `is_degraded` が行う。正解ラベルと突き合わせて4パターンを数えるのは **テスト側の補助関数**（本番のコアには正解ラベルが無いので置かない: D-12）。
* 内訳は陽性3・陰性3・偽陽性2・偽陰性2 の10件（D-41）。
* 実行1回分（`run_id` × `product_id`）は **調整後の差分の平均** でデグレかを決める（`run_degraded`）。`flat_diff` は判定に使わない（D-30）。1件ずつのデグレ件数（`degraded_count`）とは別に持つ。

### 2-2. 日次レポートの表（D-15・D-17）

```mermaid
flowchart TB
    inp["DailyReportInput"] --> c["① criteria<br/>基準①〜④"]
    inp --> t["② daily_trend<br/>直近14日・古い順<br/>その日のアラートを並べる<br/>Config の版・版の境目"]
    inp --> d["③ thumbs_down<br/>build_thumbs_down_rows の結果<br/>同じ人間評価が付いた行数"]
    inp --> b["④ benchmark_runs<br/>summarize_runs（直近 benchmark_report_days 日）<br/>Judge の版・judge_change の行の「注記」列に注記"]
    c & t & d & b --> rep["Report.tables（この順）"]
```

### 2-3. 削除の基準日（N8）

| 対象 | 基準日 |
|---|---|
| `evaluations` / `feedbacks` / `alerts`（`alerts`・`alert_runs` は発火した日 `target_date_jst` で数え、`alert_runs` も `alerts` の日付で消す: D-44・D-83） | `today − 366 × retention_years`（1）日。基準日から数えて366日分が残る（2/29 をまたいでも1年分を残す: D-81） |
| `benchmark_pool` | `today − pool_retention_days`（90日。日数で数える） |

* テストセットの90日は、`BenchmarkPoolEntry.target_date_jst`（評価の基準日）で数える（DoD-6-a-2・D-46。下の「決めたこと（D-46）」）。`BenchmarkRepository.purge_before(benchmark_pool)` は `target_date_jst < benchmark_pool` の件を消す。today = 2026-11-27 なら、基準日 2026-08-28 の件は消え、2026-08-29 の件は残る。
* 消すこと自体はリポジトリ（アダプタ）の仕事なので、ここでは基準日の値（PC-02・PC-06・PC-07・PC-10）だけを確かめる。「08-28 は消え、08-29 は残る」はアダプタのテストで確かめる。

---

## 3. テスト設計のルール

* 1ケースにつき1つの検証目的（DAMP）。条件を詰め込みすぎない。
* 境界値は「境界の内側」と「外側」をペアで作る（表の「ペア」列）。
* 小数の比較は `assertAlmostEqual(実際, 期待, places=9)`。丸めの結果（`round_for_compare`）と差（`diff_for_compare`、`BenchmarkRunResult.diff`）は `assertEqual` で比べる（10進で割り切れる値として一致するはずなので。D-32）。
* **エラーは種類（コード）・値（`expected` / `actual`）・文言（`str(e)`）をすべて確かめる**（3-15・D-24）。文言は `assertEqual` で完全一致を見る。
* レポートの見せ方の文言（`summary` の文・表の列見出し）は固定しないので確かめない（D-24）。`judge_change` の注記の文言は仕様（3-11）で決まっているので確かめる。

### 共通の前提（フィクスチャ）

| 名前 | 中身 |
|---|---|
| 基準日 | 2026-11-26（JST） |
| `ctx_config` | `RunContext(run_id="run-1", kind=config_change, executed_at_utc=2026-11-27T00:00:00Z, new_judge_model_id=None, new_judge_prompt_version=None)` |
| `ctx_judge` | `RunContext(run_id="run-2", kind=judge_change, executed_at_utc=2026-11-27T01:00:00Z, new_judge_model_id="judge-x", new_judge_prompt_version="p2")` |
| 注記の文言 | `架空の Judge による経路確認で、値に意味はない`（3-11・D-17） |
| `entry` | `BenchmarkPoolEntry(trace_id="t-001", product_id="product_a", base_adjusted_score=3.5, base_flat_score=3.6, config_version="v1", ...)` |
| `scored` | `ScoredJudgement(trace_id="t-001", product_id="product_a", config_version="v2", result.adjusted_score=3.0, result.flat_score=3.4, ...)` |
| `det` | `DetectionConfig` の既定値（`degrade_threshold=-0.3`、`pool_retention_days=90`、`retention_years=1`、`window_days=7`、`benchmark_report_days=90`） |
| 評価 E(id, 日付, 調整後, 止める前, 人間評価…) | `EvaluationWithFeedback`（`product_id` は書いていなければ `product_a`。`msg m1` のように `message_id` を書いたもの以外は、評価ごとに別の `message_id`）。人間評価は `FeedbackRecord(idempotency_key, rating, comment, timestamp_utc)` を並べて書く（日時は書いていなければすべて同じ） |

---

## 4. 対象外

* 1件スコア化（`score_one`）そのもの → [unit_test_scoring.md](unit_test_scoring.md)
* 日次集計・劣化検知の値（`DailyAggregate`・`DetectionResult` の中身）→ 集計・検知のテスト要件。ここではレポートに **並ぶこと** だけを見る
* 回帰結果を期間・プロダクトで読むこと（F6）→ リポジトリ（アダプタ）のテスト
* （基準日, プロダクト）ごとに最新の実行のアラートを選ぶこと（D-36・D-44）→ `AlertRepository` のテスト。`build_daily_report` は渡された `alert_history` をそのまま並べる
* `ReportWriter` が Markdown・CSV にする形 → アダプタのテスト。数を小数第2位まで書くこと（`Decimal("3.50")` → `3.50`、D-53・D-72）も、アダプタのテストで確かめる。どの表をどの形で載せるか（D-76）も表示側の仕事
  * アダプタのテスト（`MarkdownCsvReportWriter`、`tests/test_file_and_console_adapters.py`）で確かめること（設計 3-11「`ReportWriter`（アダプタ）が守ること」）:

    | ID | 確かめること | 入力 | 期待 |
    |---|---|---|---|
    | RW-01 | CSV で、式になりうる文字列のセルに `'` を付ける（D-78） | コメントのセルに `=1+1`・`+1`・`-1`・`@SUM(A1)`・`\tx`・`\rx` | CSV のセルが `'=1+1`・`'+1`・`'-1`・`'@SUM(A1)`・`'\tx`・`'\rx` |
    | RW-02 | CSV で、数の負の値には付けない。判断は型で行う（D-78） | `Decimal("-0.30")`・`-3`（`int`）・文字列の `"-0.30"` | `-0.30`・`-3`・`'-0.30` |
    | RW-03 | CSV で、式になりうる列見出しにも付ける（D-78） | 列見出し `=QC` | 見出しが `'=QC`。行の値はその列に並ぶ |
    | RW-04 | Markdown で、`\|` と改行（`\r\n`・`\n`・`\r`）で表が崩れない（D-78） | `a\|b`・`a\r\nb`・`a\nb`・`a\rb` | `a\\|b`・`a b`・`a b`・`a b`（1行に収まる） |
    | RW-05 | 契約の形でない `product_id` は書かずに誤りにする（D-79・D-94。コードはこれから） | `product_id` が `../x`・`.x`・`a/b`・`a\b`・`a b`・`Product-A`・`""`・`x\n`・129文字 | `ValueError`。出力先にファイルが1つも無い |
    | RW-06 | 契約の形の `product_id` はそのままファイル名に使う（D-79・D-94。`a.b` はコードを直すまで誤りになる） | `product-a`・`product_c`・`a.b`・128文字 | `report_product-a_2026-11-23.md`・`report_a.b_2026-11-23.md` など |
    | RW-07 | 表の名前は全体で確かめる（D-79） | 表の名前 `x\n` | `ValueError`。出力先にファイルが1つも無い |
    | RW-08 | `Decimal` を小数第2位まで、Markdown と CSV で同じに書く（D-53・D-72・D-80） | `Decimal("3.5")`・`Decimal("3.50")`・`Decimal("-0.30")`・`Decimal("0.00")`・`Decimal("-0.001")` | Markdown・CSV とも `3.50`・`3.50`・`-0.30`・`0.00`・`0.00` |
    | RW-09 | `int`・`float`・真偽・日時・日付・`None` の書式（D-80） | `12`・`3.1`（アラートの値）・`True`・`False`・`datetime(2026, 11, 23, 1, 0, tzinfo=UTC)`・`date(2026, 11, 23)`・`None` | `12`・`3.10`・`true`・`false`・`2026-11-23T01:00:00+00:00`・`2026-11-23`・空 |
* アラート（`alerts`・`alert_runs`）を `PurgeCutoffs.alerts` の日付と、発火した日（`target_date_jst`）で消すこと（F9・D-83）→ `AlertRepository` のテスト（ポートは F9 で作る）。コアの `alerts` の日付は PC-01・PC-08 で確かめる
* 台帳（`IngestLedger`）を `PurgeCutoffs.evaluations` の日付と、台帳に記録した基準日で消すこと（F10・D-52）→ リポジトリ（アダプタ）のテスト。main が `evaluations` の日付を渡すことは結合のテスト。コアの `purge_cutoffs` は変わらず、`evaluations` の日付は PC-01・PC-03 で確かめる

---

## 5. テストケース

### 5-1. `round_for_compare`

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| RC-01 | 正常系 | — | 小数第3位を切り捨て側に丸める | 1.234 | 1.23 |
| RC-02 | 境界値 | — | 第3位が 5 なら切り上げる（Python の `round()` の偶数丸めでは 2.67 になる） | 2.675 | 2.68 |
| RC-03 | 境界値 | RC-04 | 負の数の .xx5 は 0 から遠い側へ丸める | −0.295 | −0.30 |
| RC-04 | 境界値 | RC-03 | 負の数の .xx4 は 0 に近い側へ丸める | −0.294 | −0.29 |
| RC-05 | 正常系 | — | 小数の誤差（`3.5 − 3.8`）を −0.3 にそろえる | −0.2999999999999998 | −0.30 |
| RC-06 | 境界値 | RC-07 | 0.004 は 0.00 になる | 0.004 | 0.00 |
| RC-07 | 境界値 | RC-06 | 0.005 は 0.01 になる | 0.005 | 0.01 |
| RC-08 | 境界値 | RC-06 | 負の側で 0 に丸まるときは `0.0` を返す（`−0.0` にしない。丸めた差はレポートにも出すため: PR #7 R1） | −0.004 | 0.0（符号は正。`f"{x:.2f}"` が `0.00`） |
| RC-09 | 正常系 | — | 整数を渡しても float を返す（型の注釈は float だが、Python では int も渡せるため） | 4 | 4.0（型は `float`） |
| RC-10 | 正常系 | — | 誤差を含んだ値は、その値のまま丸める（誤差を取り除くのは呼び出し側の仕事。ここでは直さない） | 3.0149999999999997（`(3.0 + 3.03) ÷ 2` の float） | 3.01 |
| RC-11 | 正常系 | — | −4.000〜4.000 の 0.001 刻み（8001個）すべてで、整数で計算した四捨五入と同じになる（スコアの範囲を表の外まで確かめる） | `k ÷ 1000`（k = −4000〜4000） | `符号 × ((\|k\| + 5) // 10) ÷ 100`（0 は 0.0） |

### 5-1b. `diff_for_compare`（D-32）

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| DF-01 | 正常系 | — | 差は 新 − 基準 | new = 3.0、base = 3.5 | −0.5 |
| DF-02 | 境界値 | DF-03 | float では −0.29499999999999993 になる組でも、10進どおり −0.295 になる | new = 3.205、base = 3.5 | −0.295（`round_for_compare` で −0.30） |
| DF-03 | 境界値 | DF-02 | float では −0.2950000000000004 になる組でも、DF-02 と同じ −0.295 になる（組み合わせで結果がぶれない） | new = 3.01、base = 3.305 | −0.295 |
| DF-04 | 正常系 | — | `3.5 − 3.8` の誤差が入らない | new = 3.5、base = 3.8 | −0.3（float では −0.2999999999999998） |
| DF-05 | 正常系 | — | 正の差も誤差が入らず、引く順は 新 − 基準 | new = 3.6、base = 3.5 | 0.1（float では 0.10000000000000009） |
| DF-06 | 正常系 | — | 同じ値なら 0 | new = 3.5、base = 3.5 | 0.0 |
| DF-07 | 正常系 | — | 整数を渡しても float を返す | new = 4、base = 3 | 1.0（型は `float`） |
| DF-08 | 正常系 | — | 0.000〜4.000 の 0.005 刻みの全組（801 × 801）で、差が10進どおりになる（DF-02・DF-03 の組だけでなく、組み合わせしだいでぶれないこと） | `a ÷ 1000`、`b ÷ 1000`（a, b = 0, 5, …, 4000） | `(a − b) ÷ 1000` |

### 5-2. `compare_with_baseline`

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| CB-01 | 正常系 | — | 基準スコアと新スコアが並び、差分は新 − 基準になる | `entry`（基準 3.5）、`scored`（新 3.0）、`ctx_config` | `base_adjusted_score=3.5`、`new_adjusted_score=3.0`、`diff=−0.5` |
| CB-02 | 正常系 | — | 基準の版はテストセットの `config_version`、新しい版は `scored.config_version` から取る | CB-01 と同じ | `base_config_version="v1"`、`new_config_version="v2"` |
| CB-03 | 正常系 | — | 実行1回分の情報（`run_id`・`kind`・実行日時）は `ctx` から取る | CB-01 と同じ | `run_id="run-1"`、`kind=config_change`、`executed_at_utc=2026-11-27T00:00:00Z`、`trace_id="t-001"` |
| CB-04 | 正常系 | CB-05 | `config_change` では Judge のモデル・プロンプト版を入れない | CB-01 と同じ | `new_judge_model_id=None`、`new_judge_prompt_version=None` |
| CB-05 | 正常系 | CB-04 | `judge_change` では Judge のモデル・プロンプト版を `ctx` から入れ、基準の版は渡された entry の版になる（main が今の Config で計算し直した entry を渡す: D-42） | `entry`（`config_version="v1"`）、`scored`（`config_version="v1"`）、`ctx_judge` | `kind=judge_change`、`new_judge_model_id="judge-x"`、`new_judge_prompt_version="p2"`、`base_config_version="v1"` |
| CB-06 | 異常系 | — | テストセットの1件と新スコアの `trace_id` が違えば呼び出し側の誤り | `entry`（`t-001`）、`scored`（`trace_id="t-999"`）、`ctx_config` | `CoreInputError`、`code=TRACE_ID_MISMATCH`、`expected="t-001"`、`actual="t-999"`、文言 `trace_id が一致しません（テストセット: t-001, 新スコア: t-999）` |
| CB-07 | 異常系 | CB-04 | `config_change` なのに Judge のモデル・プロンプト版が渡されたら呼び出し側の誤り | `entry`、`scored`、`ctx_config` のうち `new_judge_model_id="judge-x"`・`new_judge_prompt_version="p2"` | `CoreInputError`、`code=KIND_CONTEXT_MISMATCH`、`expected=None`、`actual=("judge-x", "p2")`、文言 `config_change では Judge の版を指定できません（モデル: judge-x, プロンプト: p2）` |
| CB-08 | 異常系 | CB-07 | Judge の版の片方だけが渡されても誤りで、無い側は「なし」と書く | `entry`、`scored`、`ctx_config` のうち `new_judge_model_id="judge-x"` だけ | `CoreInputError`、`code=KIND_CONTEXT_MISMATCH`、`expected=None`、`actual=("judge-x", None)`、文言 `config_change では Judge の版を指定できません（モデル: judge-x, プロンプト: なし）` |
| CB-09 | 境界値 | CB-10 | `diff` は `diff_for_compare` で取る。float で引いて丸めると −0.29 になる組でも −0.295 になり、デグレと判定される（D-32） | `entry`（基準 3.5）、`scored`（新 3.205）、`ctx_config` | `diff` = −0.295（`assertEqual`）、`is_degraded(diff, −0.3)` = true |
| CB-10 | 境界値 | CB-09 | 別の組でも、10進で同じ差なら同じ `diff` になる | `entry`（基準 3.305）、`scored`（新 3.01）、`ctx_config` | `diff` = −0.295（`assertEqual`） |
| CB-11 | 正常系 | — | フラットスコアの差 `flat_diff` も記録し、`diff_for_compare` で取る（D-30・D-32） | `entry`（フラット 3.6）、`scored`（フラット 3.4）、`ctx_config` | `flat_diff` = −0.2（`assertEqual`。float で引くと −0.20000000000000018） |
| CB-12 | 正常系 | CB-05 | 基準の版と新しい版が違っても弾かない（版をそろえるのは main の仕事。D-33 の当初案の「版の違う件はスキップ」は D-42 でやめた） | `entry`（`config_version="v0"`）、`scored`（`config_version="v1"`）、`ctx_judge` | エラーにならない。`base_config_version="v0"`、`new_config_version="v1"` |
| CB-13 | 正常系 | CB-11 | フラットスコアの基準と新しい値を `base_flat_score` / `new_flat_score` に入れる（調整後の名前にそろえる: D-51） | `entry`（フラット 3.6）、`scored`（フラット 3.4）、`ctx_config` | `base_flat_score=3.6`、`new_flat_score=3.4` |
| CB-14 | 正常系 | CB-15 | `product_id` はテストセットの `entry` から取る（F6・D-51） | `entry`（`product_a`）、`scored`（`product_a`）、`ctx_config` | `product_id="product_a"` |
| CB-15 | 異常系 | CB-14 | テストセットの1件と新スコアの `product_id` が違えば呼び出し側の誤り（黙ってどちらかを採らない: D-51） | `entry`（`product_a`）、`scored`（`product_id="product_b"`）、`ctx_config` | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_b"`、文言 `product_id が一致しません（テストセット: product_a, 新スコア: product_b）` |
| CB-16 | 異常系 | CB-06 | `trace_id` と `product_id` の両方が違えば、先に確かめる `trace_id` の誤りを投げる（`trace_id` → `product_id` → `kind` と Judge の版: D-51） | `entry`（`t-001`・`product_a`）、`scored`（`trace_id="t-999"`・`product_id="product_b"`）、`ctx_config` | `CoreInputError`、`code=TRACE_ID_MISMATCH`、`expected="t-001"`、`actual="t-999"`（CB-06 と同じ文言） |
| CB-17 | 異常系 | CB-07 | `product_id` の食い違いと Judge の版の誤りが両方あれば、`product_id` の誤りを投げる（D-51） | `entry`（`product_a`）、`scored`（`product_id="product_b"`）、`ctx_config` のうち `new_judge_model_id="judge-x"`・`new_judge_prompt_version="p2"` | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_b"`（CB-15 と同じ文言） |
| CB-18 | 異常系 | CB-05 | `judge_change` なのに Judge のモデル・プロンプト版が無ければ呼び出し側の誤り（どの Judge で評価したかが記録に残らない: D-71） | `entry`、`scored`（`config_version="v1"`）、`ctx_judge` のうち `new_judge_model_id=None`・`new_judge_prompt_version=None` | `CoreInputError`、`code=KIND_CONTEXT_MISMATCH`、`expected=None`、`actual=(None, None)`、文言 `judge_change では Judge の版が必要です（モデル: なし, プロンプト: なし）` |
| CB-19 | 異常系 | CB-18 | Judge の版の片方だけでも欠けていれば誤り | `entry`、`scored`（`config_version="v1"`）、`ctx_judge` のうち `new_judge_prompt_version=None` | `CoreInputError`、`code=KIND_CONTEXT_MISMATCH`、`expected=None`、`actual=("judge-x", None)`、文言 `judge_change では Judge の版が必要です（モデル: judge-x, プロンプト: なし）` |

### 5-3. `is_degraded`

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| DG-01 | 境界値 | DG-02 | ちょうど −0.3 はデグレ | diff = −0.3、threshold = −0.3 | true |
| DG-02 | 境界値 | DG-01 | −0.29 はデグレでない | diff = −0.29、threshold = −0.3 | false |
| DG-03 | 境界値 | DG-01 | 小数の誤差で −0.3 をわずかに上回る値（`3.5 − 3.8`）も、丸めてからデグレと判定する | diff = −0.2999999999999998 | true |
| DG-04 | 境界値 | DG-05 | −0.295 は丸めると −0.30 なのでデグレ | diff = −0.295 | true |
| DG-05 | 境界値 | DG-04 | −0.294 は丸めると −0.29 なのでデグレでない | diff = −0.294 | false |
| DG-06 | 正常系 | — | スコアが上がった（正の差分）ならデグレでない | diff = 0.5 | false |
| DG-07 | 正常系 | — | 大きく下がればデグレ | diff = −1.0 | true |
| DG-08 | 境界値 | DG-02 | 小数第3位より細かい差 −0.2875（D-45 の v2 の偽陰性の例）は、丸めると −0.29 なのでデグレでない | diff = −0.2875、threshold = −0.3 | false |

### 5-4. `summarize_runs`

結果 R(run_id, 実行日時, kind, 基準の版, 新しい版, 基準, 新) と書く。`product_id` は書いていなければ `product_a`。フラットの基準・新スコアは書いていなければ調整後と同じ（`フラット 3.5 → 3.5` のように書いたときだけ変える）。`diff`・`flat_diff` は、テストでも `compare_with_baseline` と同じく `diff_for_compare(新, 基準)` で取る（値を直接入れない。下の表は、そうして取った値: レビュー P8）。SR-25・SR-26 だけは、`Decimal` の平均の扱いを確かめるために `diff` を値で入れる

| 基準 → 新 | `diff` | 基準 → 新 | `diff` | 基準 → 新 | `diff` |
|---|---|---|---|---|---|
| 3.5 → 3.5 | 0.0 | 3.5 → 3.11 | −0.39 | 4.0 → 4.0 | 0.0 |
| 3.5 → 3.6 | 0.1 | 3.5 → 3.12 | −0.38 | 3.0 → 2.8 | −0.2 |
| 3.5 → 3.4 | −0.1 | 3.5 → 3.205 | −0.295 | 3.8 → 3.5 | −0.3 |
| 3.5 → 3.3 | −0.2 | 3.5 → 3.21 | −0.29 | 4.0 → 3.6 | −0.4 |
| 3.5 → 3.2 | −0.3 | 3.5 → 3.2125 | −0.2875 | 3.5 → 2.9 | −0.6 |
| 3.5 → 3.1 | −0.4 | 3.5 → 3.0 | −0.5 | 3.5 → 2.5 | −1.0 |

5-6（`build_daily_report`）の `benchmark_results` も同じ R で作る。

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| SR-01 | 正常系 | — | 結果が0件なら空のタプル | `results = ()` | `()` |
| SR-02 | 正常系 | — | 同じ `run_id`・同じ `product_id` の結果は1つのまとめになり、件数を数える | run-1・product_a の結果3件 | まとめ1つ、`product_id="product_a"`、`count=3` |
| SR-03 | 正常系 | — | `run_id` が違えば別のまとめになる | run-1 の結果2件、run-2 の結果1件 | まとめ2つ（run-1: `count=2`、run-2: `count=1`） |
| SR-04 | 正常系 | — | `mean_diff` は差分の平均 | run-1: (3.5 → 3.3)、(3.5 → 3.1) | `mean_diff=−0.3` |
| SR-05 | 正常系 | — | `degraded_count` は1件ずつの `is_degraded` が true の件数 | run-1: (3.5 → 3.4)、(3.5 → 3.0)、(3.5 → 2.5) | `degraded_count=2` |
| SR-06 | 境界値 | SR-07 | 平均差分が丸めて −0.30 なら、その実行はデグレ | run-1: (3.5 → 3.3)、(3.5 → 3.11)（平均 −0.295） | `run_degraded=true` |
| SR-07 | 境界値 | SR-06 | 平均差分が丸めて −0.29 なら、その実行はデグレでない | run-1: (3.5 → 3.3)、(3.5 → 3.12)（平均 −0.29） | `run_degraded=false` |
| SR-08 | 正常系 | — | 1件ずつはデグレがあっても、平均でデグレでなければ実行はデグレでない（2つの指標は別） | run-1: (3.5 → 3.0)、(3.5 → 3.6)、(3.5 → 3.6) | `degraded_count=1`、`run_degraded=false` |
| SR-09 | 正常系 | — | 基準の版は重複を除いて昇順に並ぶ | run-1: 基準の版が "v1"・"v0"・"v1" の3件 | `base_config_versions=("v0", "v1")` |
| SR-10 | 正常系 | — | 実行日時の新しい順に並ぶ | run-a（11/27 00:00Z）、run-b（11/27 01:00Z） | (run-b, run-a) の順 |
| SR-11 | 正常系 | — | 実行日時が同じなら `run_id` の昇順 | run-b・run-a とも 11/27 00:00Z | (run-a, run-b) の順 |
| SR-12 | 正常系 | SR-29 | `kind` と新しい版は結果から引き継ぐ | `ctx_judge` で作った結果1件 | `kind=judge_change`、`new_config_version="v1"` |
| SR-13 | 正常系 | — | D-41 のテストセット10件（下の表）を通すと、デグレ件数は5、実行はデグレでない | 下の表の10件（run-1） | `count=10`、`degraded_count=5`、`mean_diff=−0.27725`、`run_degraded=false` |

SR-13 の入力（全件 run-1、`config_change`）と、テスト側の補助関数で数える4パターン:

| # | 正解 | 基準 → 新 | 差分（R の `diff`） | `is_degraded` | パターン |
|---|---|---|---|---|---|
| 1 | 正常系 | 4.0 → 4.0 | 0.0 | false | 陰性 |
| 2 | 正常系 | 3.5 → 3.6 | 0.1 | false | 陰性 |
| 3 | 正常系 | 3.0 → 2.8 | −0.2 | false | 陰性 |
| 4 | 正常系 | 3.8 → 3.5 | −0.3 | true | **偽陽性** |
| 5 | 正常系 | 3.5 → 3.205 | −0.295（丸めて −0.30。float で引くと −0.29 になり陰性に変わる: D-32） | true | **偽陽性** |
| 6 | 劣化系 | 3.5 → 3.0 | −0.5 | true | 陽性 |
| 7 | 劣化系 | 3.5 → 2.9 | −0.6 | true | 陽性 |
| 8 | 劣化系 | 4.0 → 3.6 | −0.4 | true | 陽性 |
| 9 | 劣化系 | 3.5 → 3.21 | −0.29 | false | **偽陰性** |
| 10 | 劣化系 | 3.5 → 3.2125 | −0.2875（丸めて −0.29。D-45 の例） | false | **偽陰性** |

期待される4パターンの件数: **陽性 3・陰性 3・偽陽性 2・偽陰性 2**（D-41。補助関数のテストとして、SR-13 と同じ入力で確かめる）。

`run_id` が混ざった結果（D-24・D-70）。確かめる項目の順は `kind` → `new_config_version` → `executed_at_utc` → `new_judge_model_id` → `new_judge_prompt_version` で、最初に見つかったものを報告する。

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| SR-14 | 異常系 | SR-02 | 1つの `run_id` に `kind` が混ざっていたら誤り | run-1: `config_change` 1件・`judge_change` 1件 | `CoreInputError`、`code=MIXED_RUN`、`expected=None`、`actual=("config_change", "judge_change")`、文言 `1つの run_id に異なる kind が混ざっています（run_id: run-1, 値: config_change, judge_change）` |
| SR-15 | 異常系 | SR-02 | 1つの `run_id` に新しい Config の版が混ざっていたら誤り | run-1（`config_change`）: 新しい版 "v3" 1件・"v2" 1件 | `CoreInputError`、`code=MIXED_RUN`、`actual=("v2", "v3")`、文言 `1つの run_id に異なる new_config_version が混ざっています（run_id: run-1, 値: v2, v3）` |
| SR-16 | 異常系 | SR-12 | 1つの `run_id` に Judge のモデルが混ざっていたら誤り | run-2（`judge_change`、新しい版 "v1"、プロンプト "p2"）: モデル "judge-y" 1件・"judge-x" 1件 | `CoreInputError`、`code=MIXED_RUN`、`actual=("judge-x", "judge-y")`、文言 `1つの run_id に異なる new_judge_model_id が混ざっています（run_id: run-2, 値: judge-x, judge-y）` |
| SR-17 | 異常系 | SR-12 | 1つの `run_id` に Judge のプロンプト版が混ざっていたら誤り | run-2（`judge_change`、新しい版 "v1"、モデル "judge-x"）: プロンプト "p3" 1件・"p2" 1件 | `CoreInputError`、`code=MIXED_RUN`、`actual=("p2", "p3")`、文言 `1つの run_id に異なる new_judge_prompt_version が混ざっています（run_id: run-2, 値: p2, p3）` |
| SR-18 | 異常系 | SR-14 | 複数の項目が混ざっていたら、決まった順で最初の項目（`kind`）を報告する | run-1: (`config_change`, 新しい版 "v2") 1件・(`judge_change`, 新しい版 "v1") 1件 | `CoreInputError`、`code=MIXED_RUN`、`actual=("config_change", "judge_change")`、文言 `1つの run_id に異なる kind が混ざっています（run_id: run-1, 値: config_change, judge_change）` |
| SR-19 | 正常系 | SR-02 | 同じ `run_id` でもプロダクトが違えば別のまとめになり、判定も別（混ぜると平均 −0.25 でデグレでなくなる: D-33） | run-1: product_a (3.5 → 3.0)×2、product_b (3.5 → 3.5)×2 | まとめ2つ。product_a: `count=2`、`mean_diff=−0.5`、`run_degraded=true`。product_b: `count=2`、`mean_diff=0.0`、`run_degraded=false` |
| SR-20 | 正常系 | SR-11 | 同じ実行の中では `product_id` の昇順 | run-1: product_b の結果1件、product_a の結果1件（この順で渡す） | (product_a, product_b) の順 |
| SR-21 | 正常系 | SR-10 | 並びは実行日時 → `run_id` → `product_id` の優先順 | run-a（11/27 00:00Z）の product_b・product_a、run-b（11/27 01:00Z）の product_b | (run-b/product_b, run-a/product_a, run-a/product_b) |
| SR-22 | 異常系 | SR-14 | `kind` の混在は、プロダクトが違っても `run_id` 単位で誤り | run-1: product_a の `config_change` 1件・product_b の `judge_change` 1件 | `CoreInputError`、`code=MIXED_RUN`、`expected=None`、`actual=("config_change", "judge_change")`、文言 `1つの run_id に異なる kind が混ざっています（run_id: run-1, 値: config_change, judge_change）` |
| SR-27 | 異常系 | SR-19 | 1つの `run_id` に実行日時が混ざっていたら、プロダクトが違っても誤り（同じ実行のまとめが別の日時で並ぶのと、範囲で切ったときに実行の一部だけが残るのを防ぐ: D-70） | run-1: product_a（11/27 01:00Z）1件・product_b（11/27 00:00Z）1件 | `CoreInputError`、`code=MIXED_RUN`、`expected=None`、`actual=(2026-11-27T00:00:00Z, 2026-11-27T01:00:00Z)`（`datetime`）、文言 `1つの run_id に異なる executed_at_utc が混ざっています（run_id: run-1, 値: 2026-11-27T00:00:00+00:00, 2026-11-27T01:00:00+00:00）`（日時は ISO 8601） |
| SR-28 | 異常系 | SR-27 | 新しい版と実行日時の両方が混ざっていたら、先に確かめる `new_config_version` を報告する | run-1: (新しい版 "v3", 11/27 01:00Z) 1件・("v2", 11/27 00:00Z) 1件 | `CoreInputError`、`code=MIXED_RUN`、`actual=("v2", "v3")`、文言 `1つの run_id に異なる new_config_version が混ざっています（run_id: run-1, 値: v2, v3）` |
| SR-23 | 正常系 | SR-24 | `mean_flat_diff` はフラットの差の平均（D-40） | run-1: (3.5 → 3.3、フラット 3.5 → 3.3)、(3.5 → 3.5、フラット 3.5 → 3.5) | `mean_flat_diff=Decimal("−0.1")`、`mean_diff=Decimal("−0.1")` |
| SR-24 | 正常系 | SR-23 | フラットの差は判定に使わない（デグレ件数も実行の判定も調整後の差だけで決める: D-30・D-40） | run-1: (3.5 → 3.5、フラット 3.5 → 3.0)×2 | `mean_flat_diff=Decimal("−0.5")`、`mean_diff=Decimal("0.0")`、`degraded_count=0`、`run_degraded=false` |
| SR-25 | 正常系 | SR-06 | 平均差分は10進どおりに出し、`Decimal` のまま持つ（float で足して割ると −0.5549999999999999 になり、丸めると −0.55 になる: D-54・D-72） | run-1 の結果2件: `diff`・`flat_diff` −0.6・−0.51 | `mean_diff == Decimal("−0.555")`、`mean_flat_diff == Decimal("−0.555")`（型は `Decimal`） |
| SR-26 | 境界値 | SR-07 | 実行の判定は `Decimal` のままの平均を丸めて行う。float に戻すと −0.29499…97 が −0.295 になり、丸めて −0.30 でデグレに変わる（D-68） | run-1 の結果3件: `diff` −0.2949999999999999・−0.295・−0.295（平均は10進で −0.29499999999999996666…） | `run_degraded=false` |
| SR-29 | 正常系 | SR-12 | Judge の版をまとめに引き継ぐ。`config_change` では `None`（D-73） | `ctx_judge` で作った結果1件（run-2）、`ctx_config` で作った結果1件（run-1） | run-2: `new_judge_model_id="judge-x"`、`new_judge_prompt_version="p2"`。run-1: どちらも `None` |

### 5-5. `build_thumbs_down_rows`

期間は 11/13〜11/26。E(…) に付けた人間評価は、その評価と同じ `product_id`・`message_id` を持つ（同じ評価に付けた人間評価は、同じ回答への付け直しとして D-64 で1件だけが選ばれる）。人間評価の日時は JST で書く。

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| TD-01 | 正常系 | — | thumbs_down の付いた評価が載る | E(t1, 11/26, 3.5, 3.5, [down "答えがずれている"]) | 1行（`trace_id="t1"`、`comments=("答えがずれている",)`） |
| TD-02 | 正常系 | — | thumbs_up だけの評価は載らない | E(t1, 11/26, 3.5, 3.5, [up]) | `()` |
| TD-03 | 正常系 | — | 人間評価の無い評価は載らない | E(t1, 11/26, 3.5, 3.5, []) | `()` |
| TD-04 | 正常系 | TD-20 | 同じ日に thumbs_up から thumbs_down に付け直した評価は載る（新しい 👎 を採る: D-64） | E(t1, 11/26, 3.5, 3.5, [up(u1, 11/26 09:00), down(k1, 11/26 10:00) "不正確"]) | 1行、`comments=("不正確",)` |
| TD-05 | 境界値 | TD-06 | 期間の端（開始日・終了日）の評価は載る | E(t1, 11/13, …, [down])、E(t2, 11/26, …, [down]) | 2行 |
| TD-06 | 境界値 | TD-05 | 期間の外（開始日の前日・終了日の翌日）の評価は載らない | E(t1, 11/12, …, [down])、E(t2, 11/27, …, [down]) | `()` |
| TD-07 | 正常系 | TD-17 | 同じ日に thumbs_down を付け直したら、新しいほうの1件だけを見る（D-64・D-90） | E(t1, 11/26, …, [down(k1, 11/26 09:00) "A", down(k2, 11/26 10:00) "B"]) | 1行、`comments=("B",)` |
| TD-08 | 正常系 | — | 同じ人間評価（同じ `idempotency_key`）が重なって入っていても、コメントは1つ | E(t1, 11/26, …, [down(k1) "A", down(k1) "A"]) | 1行、`comments=("A",)` |
| TD-09 | 正常系 | — | コメントの無い thumbs_down は `comments` に入れないが、評価は載る | E(t1, 11/26, …, [down(k1) None]) | 1行、`comments=()` |
| TD-10 | 正常系 | — | 調整後スコアの高い順に並ぶ（Judge が高く付けたのに人が悪いとしたものが上） | E(t1, 2.0, 2.0, [down])、E(t2, 3.8, 3.8, [down]) | (t2, t1) の順 |
| TD-11 | 正常系 | — | 調整後スコアが同じなら、止める前の値の高い順 | E(t1, 0.0, −5.0, [down])、E(t2, 0.0, −0.5, [down]) | (t2, t1) の順 |
| TD-12 | 正常系 | — | 止める前の値が None（即0点）のものは、同じ調整後スコアの中で最後 | E(t1, 0.0, None, [down])、E(t2, 0.0, −5.0, [down]) | (t2, t1) の順 |
| TD-13 | 正常系 | — | 調整後スコアも止める前の値も同じなら `trace_id` の昇順 | E(t2, 3.0, 3.0, [down])、E(t1, 3.0, 3.0, [down]) | (t1, t2) の順 |
| TD-14 | 正常系 | TD-24 | 行に評価の日付・`message_id` と Judge の採点（調整後・止める前・即0点・QCごとのスコアと判定理由）がそのまま入る | E(t1, 11/20, 2.0, 2.0, msg m-x, QC-01 = 2.0・理由 "根拠が無い", [down]) | `target_date=2026-11-20`、`message_id="m-x"`、`adjusted_score=2.0`、`adjusted_score_unclamped=2.0`、`hard_gate_triggered=false`、`qc_scores["QC-01"]=2.0`、`qc_reasons["QC-01"]="根拠が無い"` |
| TD-25 | 境界値 | TD-09 | 空文字のコメントは、コメントが無いものとして `comments` に入れないが、評価は載る（D-91） | E(t1, 11/26, …, [down(k1) ""]) | 1行、`comments=()` |
| TD-26 | 境界値 | TD-25 | 空白だけのコメント（半角空白・改行・全角空白・タブの組み合わせ）も、コメントが無いものとして扱う（D-91） | E(t1, 11/26, …, [down(k1) c])。c は " "・"\n"・"\u3000"・" \t\n" の4通り | どれも 1行、`comments=()` |
| TD-27 | 境界値 | TD-26 | 前後に空白のあるコメントは、空白を取らずにそのまま入れる（D-91） | E(t1, 11/26, …, [down(k1) "  不正確\n"]) | 1行、`comments=("  不正確\n",)` |

`ThumbsDownRow` の `qc_scores`・`qc_reasons` は読み取り専用（`types.MappingProxyType`。D-93）。レポートに出す値が途中で書き換わらないようにする。ケースIDは IM-07・08（日次集計）に続ける。

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| IM-09 | 異常系 | IM-10 | `build_thumbs_down_rows` が返す行の `qc_scores`・`qc_reasons` は、値の代入も削除もできない（D-93） | E(t1, 11/26, …, QC-01 = 2.0・理由 "根拠が無い", [down]) | どちらも `TypeError` |
| IM-10 | 正常系 | IM-09 | `ThumbsDownRow` を作った後に、渡した元の dict を書き換えても影響しない（D-93） | `qc_scores` = {QC-01: 2.0}、`qc_reasons` = {QC-01: "根拠が無い"} の dict で作り、元の dict を書き換える | 作ったときの値のまま |
| TD-15 | 境界値 | TD-23 | 日をまたいだ付け直しは数えず、最初の日の thumbs_down で載る（D-64） | E(t1, 11/25, …, [down(k1, 11/25 09:00) "A", up(u1, 11/26 10:00)]) | 1行（t1）、`comments=("A",)` |
| TD-24 | 境界値 | TD-14 | 即0点の行には、即0点の印と止める前の値 `None` がそのまま入る | E(t1, 11/26, 0.0, None, QC-01 = 0.0・理由 "事実と異なる", [down]) | `adjusted_score=0.0`、`adjusted_score_unclamped=None`、`hard_gate_triggered=true`、`qc_scores["QC-01"]=0.0`、`qc_reasons["QC-01"]="事実と異なる"` |
| TD-16 | 異常系 | — | 1プロダクト分のはずのデータに複数のプロダクトが混ざっていたら誤り（P8） | E(t1, 11/26, …, [down], product_b)、E(t2, 11/26, …, [down], product_a) | `CoreInputError`、`code=MIXED_PRODUCTS`、`expected=None`、`actual=("product_a", "product_b")`、文言 `1プロダクト分のデータに複数の product_id が含まれています（product_a, product_b）` |
| TD-17 | 境界値 | TD-07 | 日時が同じなら `idempotency_key` の大きいほうを採り、入力の順番によらない（D-64） | E(t1, 11/26, …, [down(k1, 11/26 10:00) "A", down(k2, 11/26 10:00) "B"])。この順と逆の順の2通りで渡す | どちらの順でも 1行、`comments=("B",)` |
| TD-18 | 正常系 | TD-01 | 同じ 👎 が複数の評価に付いていれば、各行にその行数を出す（D-37） | E(t1, 11/26, msg m1, …, [down(k1)])、E(t2, 11/26, msg m1, …, [down(k1)]) | 2行、どちらも `shared_feedback_rows=2` |
| TD-19 | 境界値 | TD-18 | 一覧に載らない行（期間の外）は数えない | E(t1, 11/26, msg m1, …, [down(k1)])、E(t2, 11/12, msg m1, …, [down(k1)]) | 1行（t1）、`shared_feedback_rows=1` |
| TD-20 | 正常系 | TD-04 | 同じ日に thumbs_down から thumbs_up に付け直した評価は載らない。同じ回答の評価が2件あっても、どちらも載らない（D-64） | E(t1, 11/26, msg m1, …, [down(k1, 11/26 09:00) "A", up(u1, 11/26 10:00)])、E(t2, 11/26, msg m1, …, 同じ2件) | `()` |
| TD-21 | 境界値 | TD-08 | 同じ行に同じ `idempotency_key` が重なっていても、数えるのは行数 | E(t1, 11/26, …, [down(k1) "A", down(k1) "A"]) | 1行、`shared_feedback_rows=1` |
| TD-22 | 正常系 | TD-01 | 各行に評価の `product_id` が入る（レポート生成が、ほかの入力と同じプロダクトかを確かめるため: D-74） | E(t1, 11/26, …, [down]、product_b) | 1行、`product_id="product_b"` |
| TD-23 | 境界値 | TD-15 | 日をまたいで thumbs_up から thumbs_down に付け直しても、最初の日の thumbs_up で確定し載らない（D-64） | E(t1, 11/25, …, [up(u1, 11/25 09:00), down(k1, 11/26 10:00) "B"]) | `()` |

### 5-6. `build_daily_report`

入力は、基準日 11/26・`product_a` の `DailyReportInput`（集計は 11/13〜11/26 の14日分、検知で ① が発火、アラート履歴は 11/20 に ③・11/26 に ①、回帰結果は run-1（`config_change`、11/26 00:00Z）と run-2（`judge_change`、11/26 01:00Z）、thumbs_down 2行、`det` 既定値）。回帰の実行日時は基準日の中にする（11/27 の実行は回帰の期間の外: D-74）。

表に入る数は、判定で比べたのと同じ `Decimal`（小数第2位）なので、`Decimal("3.50")` のように `Decimal` で比べる（D-72）。列見出しは固定しないので（Q2）、値は **列の位置** で取り出して確かめる（「どこかのセルに含まれるか」では、件数 2 とデグレ件数 2、平均 0.0 とデグレか false のような取り違えを見逃すため: レビュー P7）。列の位置は表ごとに1か所（テストの補助関数）で決める。

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| RE-01 | 正常系 | — | レポートにプロダクトと基準日が入る | 上の入力 | `product_id="product_a"`、`target_date=2026-11-26` |
| RE-02 | 正常系 | — | 表は4つで、この順に並ぶ | 上の入力 | `tables` の `name` が (`criteria`, `daily_trend`, `thumbs_down`, `benchmark_runs`) |
| RE-03 | 正常系 | — | `Report.alerts` は検知結果のアラートそのもの | 上の入力 | `alerts == detection.alerts` |
| RE-04 | 正常系 | — | `criteria` は基準①〜④の4行（スキップも行として残る） | ③④が SKIPPED の検知結果 | 4行、①〜④の順 |
| RE-05 | 正常系 | — | `daily_trend` は14行で、日付の古い順 | 上の入力 | 14行、1行目 11/13・14行目 11/26 |
| RE-06 | 正常系 | — | `daily_trend` のその日の行に、アラート履歴のアラートが並ぶ | 上の入力 | 11/20 の行に `sudden_drop`、11/26 の行に `below_floor`、他の日は無し（`AlertKind` の値で書く: D-25 R3） |
| RE-07 | 正常系 | — | データの無い日も行として残る（件数0） | 11/15 の評価が0件の集計 | 11/15 の行があり、有効件数 0 |
| RE-08 | 正常系 | — | `thumbs_down` の行は入力の一覧と同じ並び・同じ件数 | thumbs_down 2行 | 2行、入力と同じ順 |
| RE-09 | 正常系 | — | `benchmark_runs` は `summarize_runs` の結果1つにつき1行 | run-1・run-2 の結果 | 2行（実行日時の新しい順） |
| RE-10 | 正常系 | RE-11 | `judge_change` の行の「注記」列に、決まった注記が入る | run-2（`judge_change`） | run-2 の行の注記 = `架空の Judge による経路確認で、値に意味はない` |
| RE-11 | 正常系 | RE-10 | `config_change` の行の「注記」列は空 | run-1（`config_change`） | run-1 の行の注記 = 空 |
| RE-12 | 正常系 | — | 回帰結果が無くても `benchmark_runs` の表は残る（0行） | 回帰結果 0件 | `benchmark_runs` は0行、表の数は4のまま |
| RE-13 | 正常系 | RE-06 | 同じ日に複数のアラートがあれば、1つのセルに①〜④の順で「、」でつなぐ（履歴の並びに関係なく） | アラート履歴: 11/26 に ③・①（この順で入力） | 11/26 の行のアラート = `below_floor、sudden_drop` |
| RE-14 | 異常系 | — | 入力の `product_id` と集計の `product_id` が違えば誤り | `inp.product_id="product_a"`、`aggregate.product_id="product_b"`、`detection.product_id="product_a"` | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_b"`、文言 `product_id が一致しません（レポート: product_a, 集計: product_b）` |
| RE-15 | 異常系 | RE-14 | 入力の `product_id` と検知結果の `product_id` が違っても同じ誤り。文言には違った入力（検知結果）の名前を書く（D-74） | `inp.product_id="product_a"`、`aggregate.product_id="product_a"`、`detection.product_id="product_c"` | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_c"`、文言 `product_id が一致しません（レポート: product_a, 検知結果: product_c）` |
| RE-16 | 異常系 | RE-14 | 集計と検知結果の両方が違えば、集計の値を報告する（集計を先に確かめる: D-25 R2） | `inp.product_id="product_a"`、`aggregate.product_id="product_b"`、`detection.product_id="product_c"` | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_b"`、文言 `product_id が一致しません（レポート: product_a, 集計: product_b）` |
| RE-17 | 正常系 | RE-08 | `thumbs_down` の各行に、同じ人間評価が付いた行数が入る（D-37） | thumbs_down 2行（どちらも `shared_feedback_rows=2`） | 2行とも、同じ人間評価が付いた行数 = 2 |
| RE-18 | 正常系 | RE-19 | `daily_trend` の Config の版は `DayStats.config_versions` を「、」でつなぐ（D-38 R8） | 集計の `days` のうち 11/24 の `config_versions=("v1", "v2")` | 11/24 の行の Config の版 = `v1、v2` |
| RE-19 | 正常系 | RE-18 | 前の日と版が変わった日に「版の境目」と書く（D-38 R8） | 11/13〜11/23 が `("v1",)`、11/24〜11/26 が `("v2",)` | 11/24 の行にだけ「版の境目」。先頭の 11/13 と他の行には無い |
| RE-20 | 正常系 | RE-04 | `criteria` の各行に、基準・判定・比べた値・比べた閾値が入る（DoD-5-a・D-72） | ① FIRED（比べた値 3.10、比べた閾値 3.20）、② NOT_FIRED（−0.10、−0.30）、③ SKIPPED（None、−0.30）、④ NOT_FIRED（0.00、3.00）の検知結果 | 4行。①: 発火・3.10・3.20、②: 発火しない・−0.10・−0.30、③: スキップ・None・−0.30、④: 発火しない・0.00・3.00（どれも `Decimal`） |
| RE-21 | 正常系 | RE-22 | `daily_trend` の行に、その日の日次スコア・有効件数・即0点率・人間bad率・人間評価の件数・QC ごとの平均が入る（DoD-5-a） | 11/26 の `DayStats`: 有効件数 10・合計 35.0・即0点 1、thumbs_up 3・thumbs_down 1、QC-01 の合計 30.0・件数 10 | 11/26 の行: 日次スコア 3.50、有効件数 10、即0点率 10.00、人間bad率 25.00（率は百分率: D-53）、人間評価の件数 4、QC-01 の平均 3.00（数は `Decimal`） |
| RE-22 | 境界値 | RE-21 | 評価も人間評価も0件の日は、平均と率が None になる（0 にしない: P7） | 11/15 の `DayStats` が全部0件 | 11/15 の行: 有効件数 0、日次スコア・即0点率・人間bad率・QC ごとの平均 = None |
| RE-23 | 正常系 | RE-09 | `benchmark_runs` の行に、回帰のまとめの値が入る（DoD-5-b。数は判定と同じ丸め: D-53・D-72） | run-1（`config_change`、11/26 00:00Z、基準 v1 → 新 v2）の結果2件: (3.5 → 3.3、フラット 3.5 → 3.5)×2 | run-1 の行: 実行日時 2026-11-26T00:00:00Z、run_id run-1、種類 `config_change`、版 v1 → v2、Judge の版 空、件数 2、平均差分 −0.20、フラットの平均差分 0.00、デグレ件数 0、デグレか false、注記 空 |
| RE-24 | 境界値 | RE-23 | 平均差分が −0.30 の実行は、`benchmark_runs` の行の「デグレか」が true になる（DoD-5-b・DoD-6-c） | run-1 の結果3件: (3.5 → 3.2)、(3.5 → 3.1)、(3.5 → 3.3)（平均 −0.3） | run-1 の行: 件数 3、平均差分 −0.30、デグレ件数 2、デグレか true |
| RE-25 | 正常系 | RE-26 | 0件の日を挟んで版が変わったら、0件の日の次の評価のある日に「版の境目」と書く（0件の日は飛ばして、評価のある直近の前の日と比べる: D-49） | 11/13〜11/20 が `("v1",)`、11/21 が `()`（0件）、11/22〜11/26 が `("v2",)` | 11/22 の行にだけ「版の境目」。0件の 11/21 の行には無い |
| RE-26 | 境界値 | RE-25 | 0件の日を挟んでも版が同じなら「版の境目」は書かない（`()` を1つの版として扱わない: D-49） | 11/13〜11/20 が `("v1",)`、11/21 が `()`（0件）、11/22〜11/26 が `("v1",)` | どの行にも「版の境目」は無い |
| RE-27 | 境界値 | RE-19 | 先頭から0件の日が続いた後の最初の日には書かない（表の中に評価のある前の日が無く、表の外の版は分からない: D-49） | 11/13〜11/15 が `()`（0件）、11/16〜11/26 が `("v2",)` | どの行にも「版の境目」は無い |
| RE-28 | 正常系 | RE-23 | `benchmark_runs` の「判定に使う方」と「参考」の2つの列見出しは固定の文言で、それぞれの列に調整後とフラットの平均差分が入る（見出しを取り違えると見つかるよう、2つの値を変えておく: D-40・D-50） | RE-23 と同じ | 列見出しに `平均差分（調整後・判定に使う）`・`フラットの平均差分（参考）` がこの順で並び、run-1 の行の前者の列 = −0.20、後者の列 = 0.00。ほかの列見出しは確かめない |
| RE-29 | 正常系 | RE-20 | `criteria` の値は、丸める前の `value` ではなく判定で比べた値（`compared_value`）が入る。0 は正の 0（D-53・D-72） | ① NOT_FIRED（`value` 3.249、比べた値 3.25）、② NOT_FIRED（`value` −0.004、比べた値 0.00） | ①: 3.25（3.249 でも 3.2 でもない）、②: 0.00（符号は正） |
| RE-30 | 正常系 | RE-21 | 率は件数から百分率にして小数第2位に丸める。`criteria` の④は `detect` が比べた値と同じ（小数の率のまま丸めると 0.03 になり、閾値と同じに見える: D-53・D-72） | [A]・11/26 の `DayStats`: 有効件数 29・即0点 1、thumbs_up 2・thumbs_down 1。検知結果はこの集計を `detect` に通したもの | `criteria` の④: 値 3.45・閾値 3.00。11/26 の `daily_trend` の行: 即0点率 3.45、人間bad率 33.33 |
| RE-31 | 正常系 | RE-08 | `thumbs_down` の行のスコアも小数第2位に丸めて入る（D-53） | thumbs_down 1行: 調整後スコア 3.8125、止める前の値 −0.1875 | 調整後スコア 3.81、止める前の値 −0.19（`Decimal`） |
| RE-32 | 正常系 | RE-33 | `judge_change` の行に Judge の版が入る（D-73） | run-2（`judge_change`、モデル `judge-x`・プロンプト `p2`） | run-2 の行の Judge の版 = `judge-x / p2` |
| RE-33 | 正常系 | RE-32 | `config_change` の行の Judge の版は空（D-73） | run-1（`config_change`） | run-1 の行の Judge の版 = 空 |
| RE-34 | 異常系 | RE-14 | アラート履歴に別のプロダクトがあれば誤り。文言に入力の名前を書く（D-74） | アラート履歴: 11/20 の ③（product_a）、11/26 の ①（`product_id="product_b"`） | `CoreInputError`、`code=PRODUCT_MISMATCH`、`expected="product_a"`、`actual="product_b"`、文言 `product_id が一致しません（レポート: product_a, アラート履歴: product_b）` |
| RE-35 | 異常系 | RE-14 | thumbs_down の行に別のプロダクトがあれば誤り（D-74） | thumbs_down 2行のうち2行目が `product_id="product_b"` | `code=PRODUCT_MISMATCH`、`actual="product_b"`、文言 `product_id が一致しません（レポート: product_a, thumbs_down: product_b）` |
| RE-36 | 異常系 | RE-14 | 回帰結果に別のプロダクトがあれば誤り（D-74） | run-1 の結果1件が `product_id="product_b"` | `code=PRODUCT_MISMATCH`、`actual="product_b"`、文言 `product_id が一致しません（レポート: product_a, 回帰結果: product_b）` |
| RE-37 | 異常系 | RE-38 | 集計の基準日が違えば誤り（D-74） | `aggregate.base_date=2026-11-25`（`days` は同じ） | `CoreInputError`、`code=BASE_DATE_MISMATCH`、`expected=2026-11-26`、`actual=2026-11-25`、文言 `基準日が一致しません（レポート: 2026-11-26, 集計: 2026-11-25）` |
| RE-38 | 異常系 | RE-37 | 検知結果の基準日が違えば誤り（D-74） | `detection.base_date=2026-11-27` | `code=BASE_DATE_MISMATCH`、`actual=2026-11-27`、文言 `基準日が一致しません（レポート: 2026-11-26, 検知結果: 2026-11-27）` |
| RE-39 | 異常系 | RE-34 | プロダクトを日付より先に確かめる（D-74） | `aggregate.base_date=2026-11-25`、アラート履歴の1件が `product_b` | `code=PRODUCT_MISMATCH`（アラート履歴: product_b） |
| RE-40 | 境界値 | RE-41 | アラート履歴・thumbs_down の日付が日別推移の期間の最初の日（11/13）なら受け付ける | アラート履歴: 11/13 の ①、thumbs_down 1行: 11/13 | 誤りにならず、11/13 の行にアラートが並ぶ |
| RE-41 | 異常系 | RE-40 | アラート履歴の日付が期間の前（11/12）なら誤り（D-74） | アラート履歴: 11/12 の ① | `CoreInputError`、`code=OUT_OF_WINDOW`、`expected=(2026-11-13, 2026-11-26)`、`actual=2026-11-12`、文言 `アラート履歴の日付が期間の外です（期間: 2026-11-13〜2026-11-26, 日付: 2026-11-12）` |
| RE-42 | 異常系 | RE-40 | thumbs_down の日付が期間の後（11/27）なら誤り（D-74） | thumbs_down 1行: 11/27 | `code=OUT_OF_WINDOW`、`actual=2026-11-27`、文言 `thumbs_downの日付が期間の外です（期間: 2026-11-13〜2026-11-26, 日付: 2026-11-27）` |
| RE-43 | 境界値 | RE-44 | 回帰の実行日（JST）が回帰の期間の最初の日（基準日 − 89日 = 08/29）なら受け付ける | run-1 の実行日時 2026-08-28T15:00:00Z（JST 08/29 00:00） | 誤りにならず、1行 |
| RE-44 | 異常系 | RE-43 | 回帰の実行日（JST）が期間の前なら誤り。UTC ではなく JST の日付で見る（D-74） | run-1 の実行日時 2026-08-28T14:59:59Z（JST 08/28 23:59:59） | `code=OUT_OF_WINDOW`、`expected=(2026-08-29, 2026-11-26)`、`actual=2026-08-28`、文言 `回帰結果の日付が期間の外です（期間: 2026-08-29〜2026-11-26, 日付: 2026-08-28）` |
| RE-45 | 異常系 | RE-43 | 回帰の実行日（JST）が基準日より後なら誤り（11/26 15:00Z は JST 11/27） | run-1 の実行日時 2026-11-26T15:00:00Z | `code=OUT_OF_WINDOW`、`actual=2026-11-27` |
| RE-46 | 異常系 | RE-41 | 期間の外が複数あれば、アラート履歴 → thumbs_down → 回帰結果 の順で最初のものを報告する（D-74） | thumbs_down 1行: 11/27、アラート履歴: 11/12 の ① | `code=OUT_OF_WINDOW`、`actual=2026-11-12`（アラート履歴） |
| RE-47 | 正常系 | — | 表の title の日数は Config から出す（D-75） | `window_days=3`（集計は 11/21〜11/26 の6日分）、`benchmark_report_days=30` | `daily_trend` は6行で title に `6日`、`benchmark_runs` の title に `30日` が入る |
| RE-48 | 正常系 | — | 表の行は書き換えられない（D-77） | 上の入力 | 4つの表のどの行に代入しても `TypeError` |
| RE-49 | 境界値 | RE-21 | 日別推移の平均は合計と件数から `Decimal` のまま割って丸める（float で割ると 3.0149999999999997 → 3.01: D-54・D-72） | 11/26 の `DayStats`: 有効件数 2・合計 6.03、QC-01 の合計 6.03・件数 2 | 11/26 の行: 日次スコア 3.02、QC-01 の平均 3.02 |
| RE-50 | 境界値 | RE-24 | 表に出す平均差分と「デグレか」は、どの入力でも食い違わない（同じ `Decimal` を同じ関数で丸める: D-72） | `diff` の組: SR-26 の3件（−0.2949999999999999・−0.295・−0.295）と、(3.5 → 3.2)・(3.5 → 3.205)・(3.5 → 3.21)・(3.5 → 3.2125) から2〜3件を選ぶすべての組 | すべての組で「平均差分 ≤ −0.30」と「デグレか」が一致する。SR-26 の組は −0.29・false |

### 5-7. `purge_cutoffs`・`pool_since`

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| PC-01 | 正常系 | — | 評価・人間評価・アラートは366日前（D-81） | today = 2026-11-27 | `evaluations` / `feedbacks` / `alerts` = 2025-11-26 |
| PC-02 | 正常系 | — | テストセットは90日前 | today = 2026-11-27 | `benchmark_pool` = 2026-08-29 |
| PC-03 | 境界値 | PC-04 | 2/29 をまたぐと、残るのはちょうど1年（2/29 を含む366日。365日で数えると1日足りない） | today = 2028-03-01（基準日 2028-02-29） | `evaluations` = 2027-03-01（残るのは 2027-03-01〜2028-02-29） |
| PC-04 | 境界値 | PC-03 | 2/29 をまたがないと、残るのは1年と1日 | today = 2027-03-01（基準日 2027-02-28） | `evaluations` = 2026-02-28（残るのは 2026-02-28〜2027-02-28） |
| PC-05 | 境界値 | PC-03 | today が 2/29 でも日数どおり | today = 2028-02-29 | `evaluations` = 2027-02-28 |
| PC-06 | 正常系 | — | 90日は日数で数える（閏年をまたいでも日数どおり） | today = 2028-03-01 | `benchmark_pool` = 2027-12-02 |
| PC-07 | 境界値 | PC-02 | テストセットの削除の基準日は、前日（基準日）から回帰の件を選ぶときの起点 `pool_since(基準日)` と同じ日になる。消える件を回帰に使わず、使える件を消さないため（DoD-6-a-2・D-46・D-82）。式を写さず、2つの関数を呼んで比べる | today = 2026-11-27（基準日 2026-11-26）、`pool_retention_days` = 90。加えて `pool_retention_days` 1・30・90・365 × today 2026-11-27・2028-03-01・2029-01-01 | `benchmark_pool` = `pool_since(2026-11-26)` = 2026-08-29。ほかの組み合わせでも `purge_cutoffs(today).benchmark_pool` = `pool_since(today − 1日)` |
| PC-08 | 境界値 | PC-03 | 閏日を2回含む6年分の毎日で、評価・人間評価・アラートは基準日から数えて必ず366日分が残る（365日を下回らない: D-81） | today = 2027-01-01〜2032-12-31 の毎日 | どの日も（基準日 − `evaluations`）+ 1 = 366。`feedbacks`・`alerts` も同じ |
| PC-09 | 正常系 | PC-01 | 年数は Config の `retention_years` を使う（既定値の1年に決め打ちしない） | today = 2026-11-27、`retention_years` = 2 | `evaluations` / `feedbacks` / `alerts` = 2024-11-25（366 × 2 = 732日前） |
| PC-10 | 正常系 | PC-02 | 日数は Config の `pool_retention_days` を使う（既定値の90日に決め打ちしない） | today = 2026-11-27、`pool_retention_days` = 30 | `benchmark_pool` = 2026-10-28 |
| PC-11 | 正常系 | PC-07 | `pool_since` は基準日を含めて `pool_retention_days` 日分の起点 | base_date = 2028-03-01、`pool_retention_days` = 1・30・90 | （base_date − 起点）+ 1 = 1・30・90。既定値（90）なら 2027-12-03 |
| PC-12 | 異常系 | — | 時刻付きの日時（`datetime` は `date` の子クラス）は誤りにする。リポジトリが文字列で比べると、残すはずの基準日の行まで消えるため（D-84） | today = `datetime(2026, 11, 27, 9, 30, tzinfo=UTC)` | `CoreInputError`、code = `NOT_A_DATE`、expected = None、actual = 渡した値、文言 = `today は時刻の無い日付（date）で渡してください（値: datetime.datetime(2026, 11, 27, 9, 30, tzinfo=datetime.timezone.utc)）` |

### 5-8. `compute_idempotency_key`・`target_date_jst`・`to_utc_iso`・`parse_utc`（実装済み）

| ケースID | 区分 | ペア | 検証目的 | 入力値 | 期待される出力 |
|---|---|---|---|---|---|
| IK-01 | 正常系 | — | Judge 生評価は `trace_id` と `evaluated_at` でキーを作り、時刻は UTC にそろえる | `judge_result`、`{"trace_id": "t1", "evaluated_at": "2026-11-26T10:00:00+09:00"}` | `"judge_result#t1#2026-11-26T01:00:00Z"` |
| IK-02 | 正常系 | — | 対話ログは `identity.trace_id` と `timestamp` でキーを作る | `llm_invocation`、`{"identity": {"trace_id": "t1"}, "timestamp": "2026-11-26T01:00:00Z"}` | `"llm_invocation#t1#2026-11-26T01:00:00Z"` |
| IK-03 | 正常系 | — | `trace_id` の無い人間評価は `product_id/message_id` で代わりにキーを作る（U11 は後回しのまま） | `feedback`、`{"identity": {"product_id": "p", "message_id": "m"}, "timestamp": "2026-11-26T01:00:00Z"}` | `"feedback#p/m#2026-11-26T01:00:00Z"` |
| IK-04 | 異常系 | — | キーに要る項目が無ければエラー | `judge_result`、`trace_id` が無い | `IdempotencyKeyError`、文言 `trace_id がありません` |
| IK-05 | 異常系 | — | タイムゾーンの無い時刻はエラー | `judge_result`、`evaluated_at = "2026-11-26T01:00:00"` | `IdempotencyKeyError`、文言 `evaluated_at が不正な日時です（値: '2026-11-26T01:00:00'）`（`{値}` は `repr()`: D-25 U4） |
| IK-06 | 正常系 | IK-03 | `trace_id` が null（キーはある）の人間評価も、捨てずに代わりのキーを作る（D-29） | `feedback`、`{"identity": {"trace_id": None, "product_id": "p", "message_id": "m"}, "timestamp": "2026-11-26T01:00:00Z"}` | `"feedback#p/m#2026-11-26T01:00:00Z"` |
| IK-07 | 正常系 | IK-03 | `trace_id` がある人間評価は `trace_id` でキーを作る（代わりのキーは無い・null のときだけ） | `feedback`、`{"identity": {"trace_id": "t1", "product_id": "p", "message_id": "m"}, "timestamp": "2026-11-26T01:00:00Z"}` | `"feedback#t1#2026-11-26T01:00:00Z"` |
| IK-08 | 異常系 | IK-06 | 代わりのキーに要る `message_id` も無ければエラー | `feedback`、`{"identity": {"trace_id": None, "product_id": "p"}, "timestamp": "2026-11-26T01:00:00Z"}` | `IdempotencyKeyError`、文言 `identity.message_id がありません` |
| IK-09 | 異常系 | IK-05 | UTC にすると 9999 年を超える日時も「不正な日時」にする。`OverflowError` を漏らして読み込みを止めない（D-85） | `judge_result`、`evaluated_at = "9999-12-31T23:59:59-01:00"` | `IdempotencyKeyError`、文言 `evaluated_at が不正な日時です（値: '9999-12-31T23:59:59-01:00'）`。`LocalFileEventSource` はこの行を `rejected()` に回し、次の行を読み続ける（アダプタのテスト） |
| IK-10 | 異常系 | IK-04 | 文字列でない値は、値があるので「ありません」ではなく「不正な日時」（D-85） | `judge_result`、`evaluated_at` = `1764118800`・`True`・`["x"]` | `IdempotencyKeyError`、文言 `evaluated_at が不正な日時です（値: 1764118800）` など（`{値}` は `repr()`） |
| IK-11 | 異常系 | IK-05 | 日時として読めない文字列は、`timestamp` 側も同じ文言 | `llm_invocation`、`timestamp = "not-a-date"` | `IdempotencyKeyError`、文言 `timestamp が不正な日時です（値: 'not-a-date'）` |
| IK-12 | 異常系 | — | `identity` が無ければエラー | `llm_invocation`、`{"timestamp": "2026-11-26T01:00:00Z"}` | `IdempotencyKeyError`、文言 `identity がありません` |
| IK-13 | 異常系 | IK-08 | 代わりのキーに要る `product_id` が無ければエラー | `feedback`、`{"identity": {"message_id": "m"}, "timestamp": "2026-11-26T01:00:00Z"}` | `IdempotencyKeyError`、文言 `identity.product_id がありません` |
| IK-14 | 境界値 | IK-15 | 小数秒は全桁を残す。マイクロ秒より下だけが違う時刻は別のキー（D-86） | `judge_result`、`evaluated_at` = `"2026-11-26T10:00:00.123456789+09:00"` と `".123456001+09:00"` | `"judge_result#t1#2026-11-26T01:00:00.123456789Z"`。2つのキーは違う |
| IK-15 | 境界値 | IK-14 | 小数秒の末尾の 0 は落とし、同じ時刻は同じキー（D-86） | `.120Z`・`.12Z`・`.1200000000Z`、および `Z`・`.000Z`・`10:00:00.0+09:00` | 前の3つは `…01:00:00.12Z`、後の3つは `…01:00:00Z` |
| IK-16 | 異常系 | IK-17 | RFC 3339 の date-time でない形・存在しない日時は「不正な日時」（D-86） | 空白区切り・区切りの無い形・秒の無い形・コロンの無いオフセット・数字の無い小数点・日付だけ・2/30・閏秒（`23:59:60`）・全角の数字 | `IdempotencyKeyError`、文言 `evaluated_at が不正な日時です（値: {値}）` |
| IK-17 | 正常系 | IK-16 | `T`・`Z` の小文字は RFC 3339 で許されるので受け付け、大文字にそろえる | `"2026-11-26t01:00:00z"` | `"judge_result#t1#2026-11-26T01:00:00Z"` |
| IK-18 | 異常系 | IK-19 | 文字列でない ID はエラー（D-94。コードはこれから） | `trace_id = 1`（`judge_result`）、`message_id = 1`（`trace_id` の無い `feedback`） | `IdempotencyKeyError`、文言 `trace_id が文字列ではありません（値: 1）`・`identity.message_id が文字列ではありません（値: 1）` |
| IK-19 | 正常系 | IK-18 | 契約どおりの ID は通り、`%`・`#`・`/` だけを置き換える。区切りが値に入っても別の ID の組は同じキーにならない。今までの形の ID はキーが変わらない（D-94。コードはこれから） | ① `product-a`・`product_c`・`msg-1`・`M_01`・`product-a_chat_01J8K3XPQR5VWNZ4Y7HTGM2C6B`　② `product_id = "a.b"`、`message_id` = `"m.1"`・`"m\n"`・`"m 1"`　③ (`product_id`, `message_id`) = (`"p/m"`, `"x"`) と (`"p"`, `"m/x"`)　④ `trace_id = "t#1"`・`"t%231"` | ① ② そのままキーに入る　③ `feedback#p%2Fm/x#…` と `feedback#p/m%2Fx#…`（違うキー）　④ `judge_result#t%231#…` と `judge_result#t%25231#…`（違うキー） |
| TJ-01 | 境界値 | TJ-02 | UTC 14:59:59 は JST で同じ日（23:59:59） | 2026-11-25T14:59:59Z | 2026-11-25 |
| TJ-02 | 境界値 | TJ-01 | UTC 15:00:00 は JST で翌日（0:00） | 2026-11-25T15:00:00Z | 2026-11-26 |
| TJ-03 | 異常系 | — | タイムゾーンの無い日時はエラー（D-25 R1） | `datetime(2026, 11, 25)` | `ValueError`、文言 `日時にタイムゾーンがありません（値: datetime.datetime(2026, 11, 25, 0, 0)）` |
| TJ-04 | 異常系 | TJ-03 | `datetime` でない値（`date`・文字列）は呼び出し側の誤り（D-88） | `date(2026, 11, 25)`・`"2026-11-25"` | `CoreInputError`、code = `NOT_A_DATE`、expected = None、actual = 渡した値、文言 `日時（datetime）で渡してください（値: datetime.date(2026, 11, 25)）` など |
| TJ-05 | 異常系 | TJ-03 | `tzinfo` があっても `utcoffset()` が `None` なら naive。実行環境のタイムゾーンで黙って読まない（D-88） | `utcoffset()` が `None` を返す `tzinfo` 付きの `datetime(2026, 11, 25, 20, 0)` | `ValueError`、文言 `日時にタイムゾーンがありません（値: {repr}）` |
| TU-01 | 異常系 | TJ-03・TJ-04 | `to_utc_iso` も `target_date_jst` と同じ確かめ方と文言（D-88） | `datetime(2026, 11, 25)`、`date(2026, 11, 25)` | `ValueError`（タイムゾーン）、`CoreInputError(NOT_A_DATE)` |
| TU-02 | 異常系 | — | `parse_utc` の文言（D-88） | `"2026-11-26T01:00:00"`・`"not-a-date"`・`"9999-12-31T23:59:59-01:00"`・`1764118800` | `ValueError`、文言 `日時にタイムゾーンがありません（値: '2026-11-26T01:00:00'）`、ほかは `日時として読めません（値: {値}）` |
| TU-03 | 境界値 | IK-14 | `parse_utc` はマイクロ秒まで持ち、7桁目からは切り捨てる（キーは全桁: D-86） | `"2026-11-26T10:00:00.1234567+09:00"`・`"2026-11-26T01:00:00.5Z"` | `datetime(2026, 11, 26, 1, 0, 0, 123456, UTC)`・`microsecond=500000` |

---

## 6. 補足

* 期待値の計算例: SR-06 は `((3.3 − 3.5) + (3.11 − 3.5)) ÷ 2 = −0.295…` を丸めて −0.30。SR-13 の平均差分は `(0 + 0.1 − 0.2 − 0.3 − 0.295 − 0.5 − 0.6 − 0.4 − 0.29 − 0.2875) ÷ 10 = −2.7725 ÷ 10 = −0.27725`（丸めて −0.28 なのでデグレでない）。
* RC-11・DF-08 の期待値は、`Decimal` を使わず整数で計算する（実装と同じ方法で期待値を作ると、同じ誤りを見逃すため）。8001個・約64万組でも1秒かからない。
* RC-08: `-0.0 == 0.0` は true なので `assertEqual` では −0.0 を見分けられない。符号（`math.copysign(1.0, x)`）と、`f"{x:.2f}"` の文字列で確かめる。
* TJ-03〜TJ-05・TU-01・TU-02 の期待値は `datetime` の `repr()` の形（`datetime.datetime(2026, 11, 25, 0, 0)`）に頼る。`{値}` を `repr()` で書くのは決まり（D-25 U4）で、`repr()` の形は Python の版で変わりにくいので、この依存はわざと残す（Python の例外メッセージを文言に入れない（3-15）のとは扱いが違う）。
* `summarize_runs` は `run_id` × `product_id` でまとめる（D-33）。回帰結果に `product_id` を持たせる変更（F6）はまだ `core/models.py` に入っていないので、実装のときに足す。プロダクトで絞って読むのはリポジトリと main の仕事なので、`build_daily_report` のテストは渡された結果をそのまま使う。

### 決めたこと（D-24）と、テストしないもの

| # | 旧・未確認 | 決まった形 | ケース |
|---|---|---|---|
| Q1 | `summary` の文言 | 見せ方の文言なので固定せず、テストしない | — |
| Q2 | 表の列見出し | 同上。表の名前・順番・行数・行の並び・注記の中身だけを確かめる。**ただし `benchmark_runs` の「平均差分（調整後・判定に使う）」「フラットの平均差分（参考）」の2つは D-50 で固定の文言になったので確かめる** | RE-02・RE-05・RE-08〜RE-11、RE-28（D-50） |
| Q3 | 1日に複数のアラート | 1つのセルに①〜④の順で「、」でつなぐ | RE-13 |
| Q4 | `judge_change` の注記 | `benchmark_runs` の「注記」列。`config_change` は空 | RE-10・RE-11 |
| Q5 | コメントの並び順 | 人間評価の日時の古い順。D-64 の後は1つの行のコメントは多くて1個なので、前提が崩れたときに入力の順で変わらないための並びとして残す（D-90） | —（D-64 の後は組み立てられない） |
| Q6 | `config_change` に Judge の版、`judge_change` に Judge の版が無い | `CoreInputError(KIND_CONTEXT_MISMATCH)`（D-71） | CB-07・CB-08・CB-18・CB-19 |
| Q7 | 1つの `run_id` に混在 | `CoreInputError(MIXED_RUN)`。`kind` → `new_config_version` → `executed_at_utc` → `new_judge_model_id` → `new_judge_prompt_version` の順に確かめる | SR-14〜SR-18・SR-27・SR-28 |

### 決まったこと（D-25）

| # | 旧・未確認 | 決まった形 | ケース |
|---|---|---|---|
| R1 | `target_date_jst` のタイムゾーンの無い日時 | `ValueError`、文言 `日時にタイムゾーンがありません（値: {値}）` | TJ-03 |
| R2 | 集計と検知結果の両方の `product_id` が違うとき | 集計を先に確かめ、集計の値を `actual` に入れる。文言は違った入力の名前を書く形に変えた（D-74） | RE-16・RE-15 |
| R3 | `daily_trend` のアラートの表し方 | `AlertKind` の値（`below_floor` など）。①〜④の順で「、」でつなぐ | RE-06・RE-13 |
| R4 | 日時が同じコメントの並び順 | 人間評価の `idempotency_key` の昇順。Q5 と同じく、前提が崩れたときのための並び（D-90） | —（D-64 の後は組み立てられない） |

### 決めたこと（D-46）

| # | 旧・未決 | 決めた形 | 理由 | ケース |
|---|---|---|---|---|
| DoD-6-a-2 | 90日を過ぎたテストセットを、どの日付の列で数えるか | `target_date_jst`（評価の基準日）で数える。`target_date_jst < benchmark_pool` を消す | 回帰の件を選ぶ `sample_pool(since=基準日 − 89日)` も基準日で絞っているので、同じ列で数えれば「消える件」と「回帰に使えない件」が一致する。`stored_at_utc` で数えると、取り込みが遅れた件ほど長く残り、回帰の対象期間とずれる | PC-07（基準日の値）。消す・残すの境界はアダプタのテスト |

### 設計で決まっていなかった点（D-49〜D-52 で決まった）

#2 のレビュー後の決定を反映するときに見つかり、PR #6 で決まったもの。

| # | 決まっていないこと | いまの扱い |
|---|---|---|
| O1 | 「版の境目」を先頭の行（表の中に前の日が無い）に書くか。0件の日（`config_versions=()`）を挟んだとき、前後で版が違えば「変わった」とみなすか | **D-49 で決まった**: 0件の日は飛ばし、評価のある直近の前の日と比べる。表の中に評価のある前の日が無い日には書かない。RE-19・RE-25〜RE-27 |
| O2 | 「版の境目」の文言や、D-40 の「平均差分（調整後・判定に使う）」「フラットの平均差分（参考）」のような列見出しを確かめるか（Q2 では列見出しを確かめないとした） | **D-50 で決まった**: 判定に使う方と参考の2つの列見出しだけを固定し、確かめる。ほかの列見出しは Q2 のまま確かめない。「版の境目」は 3-11 で決まった文言なので確かめる。RE-28 |
| O3 | `BenchmarkRunResult` に足すフラットの基準・新スコアの名前と、`product_id`（F6）を entry と scored のどちらから取るか、食い違ったら誤りにするか | **D-51 で決まった**: 名前は `base_flat_score` / `new_flat_score`。`product_id` は entry から取り、scored と違えば `CoreInputError(PRODUCT_MISMATCH)`。確かめる順は `trace_id` → `product_id` → `kind` と Judge の版。CB-13〜CB-17 |
| O4 | F10 で purge の対象に足す `IngestLedger.purge_before` に、`PurgeCutoffs` のどの日付を渡すか（`PurgeCutoffs` は4つの日付だけを持つ） | **D-52 で決まった**: `PurgeCutoffs.evaluations` を渡し、台帳に記録した基準日で消す。コアの関数は変わらないので、コアのケースは足さず「4. 対象外」に書いた（リポジトリのテスト） |
