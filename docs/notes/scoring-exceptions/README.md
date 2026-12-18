# メモ: 変換ステップ・総合品質スコア化・DB 格納の例外ケース、その処理と理由

**基準**: `feat/ingest-design-gaps` の `acc7e71`。2026-12-15 時点。
**設計の正**: [03-core-functions.md](../../design/03-core-functions.md) の 3-4・3-5・3-6・3-13-3・3-15、[design-notes.md](../../design/design-notes.md) の D-10・D-24・D-38・D-47・D-48・D-61・D-62・D-92・D-98、F3。このメモに決定は書かない（本人の判断は §4 に「直す方針」として残す）。
**前のメモ**: [ingest-exceptions](../ingest-exceptions/README.md)（契約検証と取り込み）。このメモはその続きで、ID も 5-x・6-x・7-x と続ける。

- 入力データ: [data/mock_input/core_walkthrough/](../../../data/mock_input/core_walkthrough/) の4件と [config/mock/scoring.yaml](../../../config/mock/scoring.yaml)。例外ケースは、この4件の行か Config を1か所だけ変えた形で表す
- **例外の定義**: 想定している形式・流れ以外のすべて。異常系・例外系の分岐（エラーを返す・投げる・止める・黙って変える）から抽象した
- **本番の経路で起きるか**: 契約検証（judge-result-v0 のスキーマ）と Config の検証を通った後でも起きるかを「経路」の列に書く。○＝起きる、—＝前の段で防がれる（関数としての守り）

---

## 0. 終了条件を満たしているか（まとめ）

| # | 終了条件 | 答えている節 | 判定 | 根拠 |
|---|---|---|---|---|
| ① | 変換ステップの例外ケースを一覧で示せている | §2-1 | ✅ 満たす | 6件＋境界3件。独立レビューと照合した（§5） |
| ② | 総合品質スコア化の例外ケースを一覧で示せている | §2-2 | ✅ 満たす | 5件＋例外でないもの4件 |
| ③ | DB 格納の例外ケースを一覧で示せている | §2-3 | ✅ 満たす | 7件 |
| ④ | 変換の例外に、なぜ・どのようにをコードをもとに書けている | §3-1 | ✅ 満たす | 全件に処理・コード行・理由（決定番号）・テスト名 |
| ⑤ | スコア化の例外に、なぜ・どのようにをコードをもとに書けている | §3-2 | ✅ 満たす | 同上。6-e だけテストが無い（D-48 で「挙動を決めない」ため） |
| ⑥ | DB 格納の例外に、なぜ・どのようにをコードをもとに書けている | §3-3 | ✅ 満たす（理由）／🟡 テストは一部 | 理由がコードから読めなかった 7-c・7-d・7-f は本人に聞いた（§4）。G3 は理由が読めず、判断待ち。動かして確かめたのは全件（§6）。取り込み全体で通すテストは 7-a だけ |

## 1. 流れと、例外が起きる場所

色は段階を表す。橙＝変換、赤＝スコア化、緑＝DB 格納、灰＝対象外（前のメモの範囲）。

```mermaid
flowchart LR
    in["紐付けを通った<br/>judge_result<br/>（前のメモ）"] --> p["parse_judge_result<br/>RawJudgeResult に詰め替え"]
    p --> c1["resolve_product_config<br/>既定値＋上書き"]
    c1 --> c2["normalize ①<br/>ラベル → 0.0〜4.0"]
    c2 -- "形式・未定義の QC・ラベル" --> e1["ScoringError<br/>5-a〜5-c"]
    c2 --> s1["score_one<br/>② 算出対象 ③ 重み"]
    s1 -- "product_id 違い" --> x1["CoreInputError<br/>6-a（投げる）"]
    s1 -- "算出対象なし・欠け" --> e2["ScoringError<br/>6-b・6-c"]
    s1 --> s2["compute_total_score<br/>④ 即0点 ⑤ 減点合算"]
    s2 --> d1["EvaluationRecord を作る<br/>None の QC を落とす 7-f"]
    e1 & e2 --> d0["scoring_errors に記録<br/>保存しない・台帳に載せない 7-a"]
    d1 --> d2["evaluations.save"]
    d2 --> d3["benchmark_pool.save"]
    d3 --> d4["ledger.mark_ingested"]
    d2 & d3 -- "CHECK 違反・DB の誤り" --> x2["取り込み全体が止まる<br/>7-c・7-d"]
    d4 -. "保存の後・台帳の前に止まる" .-> x3["再実行での扱い 7-e"]
    classDef cx fill:#f3f4f6,stroke:#9ca3af
    classDef c5 fill:#ffedd5,stroke:#ea580c
    classDef c6 fill:#fee2e2,stroke:#dc2626
    classDef c7 fill:#dcfce7,stroke:#16a34a
    class in,p cx
    class c1,c2,e1 c5
    class s1,s2,x1,e2 c6
    class d0,d1,d2,d3,d4,x2,x3 c7
```

分類の軸は「その件が最初に止まる、または特別に扱われる段階」。1つのケースは1つの段階にだけ入れる。

## 2. 例外ケースの一覧（箇条書き）

### 2-1. 変換ステップ（終了条件①）

- 5-a Judge の出力形式（`output_format`）が Config と違う
- 5-b Config に定義の無い QC が生評価にある（値が null でも）
- 5-c ラベルが正規化マッピングに無い（前後の空白・大文字小文字の違い・形式違いの値・範囲外の数・`5.0`・`true`）。算出対象外の QC のラベルでも同じ
- 5-d 生評価に QC が無い（キーが無い・ラベルが null）
- 5-e 誤りが1件の中に複数ある
- 5-f Config の上書きのプロダクト名が、データの `product_id` と大文字・小文字で違う

**境界**（変換の入口。契約検証で先に落ちる）
- `qc_results` の値にキー `label` が無い → `parse_judge_result` が `ValueError`（前のメモの 4-i）
- `qc_results` の値が null → `parse_judge_result` が `TypeError`（§4 の気づき G1）
- どちらも `run_ingest` は捕まえないので、契約検証を通さずに取り込むと実行全体が止まる（7-c と同じ止まり方）

### 2-2. 総合品質スコア化（終了条件②）

- 6-a 渡された Config が別のプロダクトのもの
- 6-b 算出対象の QC が1つも無い
- 6-c 算出対象の QC のスコアが無い（5-d の QC が算出対象だった）
- 6-d 算出対象**外**の QC のスコアが無い
- 6-e 前提が崩れた入力（NaN・空の対応表）を `compute_total_score` などに直接渡す

### 2-3. DB 格納（終了条件③）

- 7-a 採点に失敗した（ScoringError）評価
- 7-b 保存しようとした行の主キー・一意キーが、もう DB にある
- 7-c 保存する値が DB の制約に反する（CHECK・NOT NULL）、または DB の誤り
- 7-d 評価は保存できたが、ベンチマーク用プールの保存で失敗する
- 7-e 保存の後、台帳に載る前に処理が止まる
- 7-f 算出対象外で、スコアの無い QC がある評価を保存する
- 7-g 結べる回答（llm_invocation）が無いまま保存に来る

### 2-4. 例外ではないもの（一覧の外）

業務ルールどおりの分岐。説明のときに「ここは異常系ではない」と示すために書く。

- 算出対象の QC に 0.0 がある → 即0点。調整後・フラットとも 0.0、止める前の値は None（[scoring.py:56-63](../../../src/genai_quality_monitor/core/scoring.py#L56-L63)）
- 算出対象外の QC の 0.0 → 即0点にも減点にもしない（:26・:41-42）
- 減点合算が負になる → 0.0 で止め、止める前の値を残す（:64-72）
- 10進でちょうどの値が float で崩れる（2.555 → 2.5549…）→ Decimal で計算する（:38-46、D-62）
- 五段階の整数ラベル `5` と文字列 `"5"` → `str()` で同じスコア（[conversion.py:57](../../../src/genai_quality_monitor/core/conversion.py#L57)）

## 3. 処理と理由

「経路」は前書きのとおり。「テスト」は既存の自動テストのメソッド名（接頭辞）。

### 3-1. 変換ステップ（終了条件④）

| ID | 経路 | 処理（いまの実装） | 理由 | テスト |
|---|---|---|---|---|
| 5-a | ○ | `FORMAT_MISMATCH` を値で返す。最初に確かめる（[conversion.py:38-44](../../../src/genai_quality_monitor/core/conversion.py#L38-L44)） | 形式が違うとラベルの意味が違い、マッピングを引けない。Config と合わない生評価はエラーを返す（D-10）。例外にせず値で返すのは、1件の失敗で取り込み全体を止めないため（P4） | `test_conversion` nm09・nm10、`test_score_one` se08・se09 |
| 5-b | ○ | `UNKNOWN_QC` を返す。値が null でもキーがあれば対象（:46-49） | Judge と Config の QC のずれを黙って通さない（D-24）。スキーマは `QC-NN` の形なら何でも通すので、本番でも起きる | nm11・nm12・nm13・nm21・nm24 |
| 5-c | ○（五段階の `5.0` だけ） | `UNKNOWN_LABEL` を返す。空白を取らず、大文字・小文字も区別する（:57-64）。算出対象かどうかは見ないので、算出対象外の QC のラベルの誤りでも1件全体がエラーになる | マッピングにちょうど合うものだけを受ける（D-61・NM-16）。`5.0` は `"5.0"` で引くので無い（D-38 K12。U24 で見直す）。スキーマがラベルを列挙値に限り、Config の検証がマッピングに全ラベルがそろうことを求めるので、ほかは両方を通った後では起きない。ただし jsonschema は `5.0` を integer として通す（§6） | nm14〜nm19・nm23・nm26 |
| 5-d | ○ | エラーにせず、スコアを `None` にする。`str(None)` が `"None"` になるので、None かどうかを先に見る（:51-56） | プロダクトが QC を外すと Judge はその QC を出さなくなる。ここでは止めず、算出対象かどうかで判断する `score_one` に任せる（3-5）。null のラベルは 5-c と同じくスキーマで防がれる | nm05・nm06 |
| 5-e | ○ | 形式 → 未定義の QC → ラベル の順に、QC ID の昇順（文字列の順）で確かめ、最初の1つだけ返す（:38・:47・:52） | どの誤りを返すかを決まった形にする（3-5） | nm10・nm12・nm13・nm15・nm24・nm25 |
| 5-f | ○ | 上書きが効かず、既定値で採点する。何も知らせない（:17） | プロダクト名は大文字・小文字を区別する（D-38 K13）。**差**: 設計は main が「上書きにあるのにデータに出てこないプロダクト」を警告するとしている（3-13-3）が、`run_ingest` に無い | `test_conversion` rp07 |

### 3-2. 総合品質スコア化（終了条件⑤）

| ID | 経路 | 処理（いまの実装） | 理由 | テスト |
|---|---|---|---|---|
| 6-a | — | `CoreInputError(PRODUCT_MISMATCH)` を**投げる**。`normalize` より先に見る（[scoring.py:80-86](../../../src/genai_quality_monitor/core/scoring.py#L80-L86)） | データの誤りではなく呼び出し側の誤りなので、値で返さず例外にする（P5）。`run_ingest` は生評価の `product_id` で Config を作る（[ingest.py:222](../../../src/genai_quality_monitor/usecases/ingest.py#L222)）ので起きない | `test_score_one` se10・se11 |
| 6-b | — | `NO_ELIGIBLE_QC` を返す（:94-101） | 算出対象が無いとスコアの式が成り立たない。Config の検証が既定値・上書きの両方で同じことを弾く（[config_validation.py:275-276・306-309](../../../src/genai_quality_monitor/core/config_validation.py#L275-L276)）ので、ここは二重の守り | se07 |
| 6-c | ○ | `MISSING_QC` を返す。QC ID の昇順で最初の1つ（:102-112） | 欠けた QC を 0 点や満点で埋めると、スコアが黙って変わる。原因は「Judge の出力が欠けた」か「QC を外したのに上書きで算出対象外にし忘れた」なので、文言で確かめる先を示す（3-6） | se04・se05・se06・se12、`test_scoring` so08 |
| 6-d | ○ | エラーにしない。計算には算出対象の QC だけを渡す（:114-120） | スコアに使わないので、無くても困らない（3-6） | se03、so07 |
| 6-e | — | 確かめない。NaN を渡すと、調整後スコアは 0.0 になるのに即0点の印は付かず、止める前の値は NaN になる。空の対応表なら 4.0、キーが欠ければ `KeyError`、inf なら丸め（`round_for_compare`）で `decimal.InvalidOperation` | スコア・重みが有限の数であることは Config の検証が保証する（D-47）ので、関数の中では確かめず、挙動も決めない（D-48）。仮に通っても、保存のとき 7-c の CHECK で止まる（§6） | なし（D-48 により決めていない挙動） |

### 3-3. DB 格納（終了条件⑥）

| ID | 経路 | 処理（いまの実装） | 理由 | テスト |
|---|---|---|---|---|
| 7-a | ○ | `scoring_errors` に「trace_id 種類 文言」を残し、評価もプールも保存せず、台帳にも載せない（[ingest.py:223-225](../../../src/genai_quality_monitor/usecases/ingest.py#L223-L225)・[:114-116](../../../src/genai_quality_monitor/usecases/ingest.py#L114-L116)）。同じ Config で再実行すると、また採点して同じ誤りになる | Config を直して再実行すれば取り込めるようにする（F3）。前のメモの 3-g と同じ事象を、保存の側から見たもの | `test_ingest_exceptions` 3g |
| 7-b | — | `INSERT … ON CONFLICT DO NOTHING` で入れず、`save` は False を返す。呼び出し側は返り値を見ない（[sqlite_repositories.py:51-55](../../../src/genai_quality_monitor/adapters/mock/sqlite_repositories.py#L51-L55)、ingest.py:242-243） | 一意制約だけ黙って飛ばし、CHECK 違反などは例外のまま上げる（:52 の docstring）。同じキー・同じ trace_id は、台帳（重複排除）と `_check_linkage`（同じ trace_id の2件目）が先に落とすので、ここまで来ない。来るのは 7-e の再実行の人間評価だけ | `test_sqlite_repositories` duplicate_trace_id_or_hash |
| 7-c | —（バグのとき○） | 例外（`sqlite3.IntegrityError` など）がそのまま上がり、`run_ingest` は捕まえないので、**取り込み全体が止まる**。CHECK は範囲 0.0〜4.0、即0点と止める前の値の整合（D-92）、JSON の形、`rating` の値。NaN は SQLite で NULL になり NOT NULL か D-92 で止まる。止まると `IngestResult` は返らず、件数も `feedback_without_evaluation` も出ない。それまでに保存した行と台帳は残り、同じ入力なら次の実行も同じ行で止まる | CHECK を置くこと自体は D-92 の決定（止める前の値と調整後・即0点の印が食い違う行を残さない）。止めるかどうかはコードからも設計からも読めなかった → **本人判断（§4 R1）** | `test_sqlite_repositories` inconsistent_unclamped（リポジトリ単体）。取り込みで通すテストは無い |
| 7-d | —（DB の誤りのとき○） | 評価とプールは別々のトランザクション（`with conn` を1件ずつ）で保存する（ingest.py:242-248）。プールで失敗すると評価だけ残り、台帳には載らない。再実行すると「同じ trace_id の judge_result が先に届いています」で落ちて台帳に載り、**プールは埋まらない** | コードからも設計からも読めなかった → **本人判断（§4 R2）** | なし |
| 7-e | —（途中で止まったとき○） | 台帳は保存の後に載せる（F3）ので、保存した件は再実行でもう一度処理される。評価は 7-d と同じく「先に届いています」で落ちて台帳に載る。人間評価は 7-b で何も入らないが、`ingested` に数える | 保存の後に載せるのは F3（失敗した件を再実行で拾うため）。止まった件の扱いは決まっていない → §4 の気づき G2 | なし |
| 7-f | ○ | `qc_scores` から `None` の QC を落として保存する（ingest.py:228）。`qc_eligible` は全 QC、`qc_raw_labels`・`qc_reasons` は生評価にある QC だけ | コードからも設計からも読めなかった → **本人判断（§4 R3）**。設計（3-3）は `ScoredJudgement.qc_scores` を「全 QC の分（None を含みうる）」としている | なし |
| 7-g | — | 回答が無ければ評価日時で代え、`model_id`・`prompt_version` を None にする（ingest.py:227・239-240） | D-27 の名残り。D-98 から `_check_linkage` が「結べる llm_invocation がありません」で先に落とすので、この分岐は通らない | なし（通らない分岐） |

**参照**（前のメモで扱い済み。ここでは数えない）: 人間評価に対応する評価が無い → 保存して `feedback_without_evaluation` に数える（前のメモの 4-h）。

## 4. 設計と実装の差、本人の判断、気づき

### 本人の判断（2026-12-15。直すのは別のコミット・PR で行い、このメモでは実装を変えない）

| ID | いまの実装 | 本人の判断 | 関係するケース |
|---|---|---|---|
| R1 | DB の誤りで取り込み全体が止まる | 同期処理として直す（R2 と合わせて扱う） | 7-c |
| R2 | 評価とプールが別々に保存され、片方だけ残りうる。再実行でもプールは埋まらない | 評価とプールの保存を1つの処理にまとめ、片方だけ残らないようにする | 7-d |
| R3 | スコアの無い QC を `qc_scores` から落とす | スコアのある QC はそのまま残し、スコアの無い QC には「バグではなく意図して無効にした」と分かる値を入れる。値の形は未決 | 7-f |

### 設計と実装の差

| ID | 差 | 設計 |
|---|---|---|
| 5-f | 上書きにあるのにデータに出てこないプロダクトを警告しない | 3-13-3・D-38 K13 |
| 7-a | 採点の失敗を種類ごとの件数ではなく、「trace_id 種類 文言」の文字列の一覧で残す | D-10・3-13-3（`summary.errors[kind] += 1`） |
| F4 | `resolve_product_config` を1件ごとに呼ぶ（プロダクトごとに1回ではない）。純粋関数なので結果は同じで、例外ではない | 3-13-8 F4 |

### 気づき（判断はまだ。例外の扱いとして書き留める）

| ID | 内容 |
|---|---|
| G1 | `normalize` は「QC の値が null」を `None` にする（D-24）が、`parse_judge_result` は値が null だと `TypeError` で落ちる（[judge_result.py:22](../../../src/genai_quality_monitor/core/judge_result.py#L22)。`except` は `KeyError` だけ）。スキーマが null を許さないので本番の経路では起きない |
| G3 | 同じ実行の中で、採点に失敗した評価（7-a）と同じ trace_id の再評価（別のキー）が後から届くと、`judged` に先に入っている（[ingest.py:113](../../../src/genai_quality_monitor/usecases/ingest.py#L113)）ので「先に届いています」で落ちて台帳に載る。Config を直して再実行しても、戻るのは最初の1件だけ。D-98 は「取り込みに再評価は来ない」を前提にしているので起きない想定だが、採点の前に `judged` に入れる理由はコードから読めない（判断待ち） |
| G2 | 7-e で、保存済みの評価が再実行で「同じ trace_id の judge_result が先に届いています」として `linkage_rejected` に数えられる。データは正しいが、理由の文言が実際の原因（前の実行が途中で止まった）と合わない。人間評価は保存されないのに `ingested` に数えられる |

## 5. 独立レビューの結果

取り込みのメモと同じ手順で行った。私（Claude）が一覧を作った後に、別のエージェントに私の一覧を渡さずに洗い出させ、突き合わせた。重いものは私も動かして確かめた（§6）。

| 区分 | 内容 | どうしたか |
|---|---|---|
| 漏れ（私に無かった） | 五段階の `5.0` はスキーマを通るので、5-c は本番の経路でも起きる | 採用。5-c の「経路」を直した |
| 漏れ（私に無かった） | 算出対象外の QC のラベルの誤りでも1件全体が `UNKNOWN_LABEL` になる | 5-c に足した |
| 漏れ（私に無かった） | 採点に失敗した評価と同じ trace_id の再評価が、同じ実行で重複として台帳に載る | 気づき G3 にした（理由が読めないので判断待ち） |
| 漏れ（私に無かった） | 例外で止まると `IngestResult` が返らず、件数が出ない | 7-c に足した |
| 漏れ（私に無かった） | 採点の失敗を種類ごとに数えていない（D-10） | 設計との差に足した |
| 漏れ（私に無かった） | inf は丸めで `InvalidOperation`、0 割りは Decimal の例外 | 6-e に足した。0 割り（`decimal_mean`・`decimal_percent`）は日次集計で使うので対象外 |
| 漏れ（相手に無かった） | 5-e（誤りが複数のとき最初の1つ）、7-e の人間評価が `ingested` に数えられること、NaN が DB の CHECK で止まること | そのまま残した |
| 採用しない | 上書きに `qc_ids` に無い QC がある・一部の QC が欠ける（`resolve_product_config`） | Config の検証が保証する前提で、6-e と同じ扱い（D-48）。ケースにはしない |
| 採用しない | 台帳の基準日（F10・D-52）・`judge_output_format` の列（F8）が無い | 例外の扱いではなく、保存する項目の差。3-13-8 で「後で直す」とされている |
| ダブり（相手の一覧） | parse の `ValueError`（必須の欠け・未知の形式・空の `qc_results`）を3つに分けていた | どれもスキーマで先に落ち、止まり方も同じなので、境界の1つにまとめた |

最初の一覧は私が 18件（例外 18・境界 2）、独立レビューが 23件だった。合わせて、例外 18件（変換 6・スコア化 5・DB 格納 7）、境界 3件、気づき 3件にした。

## 6. 確かめた結果

| 範囲 | 確かめ方 | 結果 |
|---|---|---|
| 5-a〜5-f・6-a〜6-e | 4件の1行目（`JR[0]`）を1か所だけ変え、`normalize`・`score_one`・`compute_total_score` を直接呼んだ（2026-12-15） | §3 の「処理」のとおり |
| 5-a・6-d・7-a | 同じ行で `run_ingest` を動かした | 5-a は `scoring_errors` に入り、台帳は llm_invocation だけ、評価 0 件。6-d は `qc_scores` に QC-05 が無く `qc_eligible` に `false` で残る。7-a は同じ Config の再実行でまた `scoring_errors` に入る |
| 7-b・7-c | `SQLiteEvaluationRepository.save` に直接渡した | 同じ trace_id・同じキーは False。`adjusted_score=5.0` → `CHECK … BETWEEN 0.0 AND 4.0`、即0点の印だけ立てる → D-92 の CHECK、NaN → `NOT NULL constraint failed` |
| 7-c・7-d | プールの保存で `IntegrityError` を出すリポジトリに差し替え、4件で `run_ingest` | 1件目で取り込み全体が止まり、評価 1・プール 0 が残る。差し替えを戻して再実行すると、評価 3 件を採点、1件目は「先に届いています」で落ちる。プールは 3 件で、1件目の分は埋まらない |
| 5-c の `5.0`・G3 | `ContractValidator` に `5.0` の行を通した／同じ実行に、ラベルの誤った評価と同じ trace_id の再評価を並べた | `5.0` は違反 0 件。G3 は再評価が `linkage_rejected` に入り、再実行では2件とも重複になる |
| 7-e | `mark_ingested` を1回だけ失敗させて止め、再実行 | 人間評価: 4件を `ingested` に数え、保存は3件分だけ増える。評価: 1件目が `linkage_rejected` に入り、評価・プールは4件 |
| 既存の全テスト | `.venv/bin/python -m unittest` | 673 / 673 ok（2026-12-15） |
