# メモ: 契約データ4件で、コアの「契約 → 変換 → スコア → DB 格納」を通しで確かめる

**基準**: main の 2fcd553（PR #32 まで）。2026-12-15 時点。
**設計の正**: [03-core-functions.md](../../design/03-core-functions.md)（3-5 変換ステップ、3-6 総合品質スコア化）、[04-data-model.md](../../design/04-data-model.md)、[design-overview.md](../../design/design-overview.md) §3・§4。このメモは実データとテストで確かめた結果をまとめたもので、ここに決定は書かない。

- 入力データ: [data/mock_input/core_walkthrough/](../../../data/mock_input/core_walkthrough/)
- テスト: [tests/test_core_walkthrough.py](../../../tests/test_core_walkthrough.py)

**範囲**: 契約スキーマの [llm-invocation-v1](../../../schemas/llm-invocation-v1.schema.json) と [feedback-v1](../../../schemas/feedback-v1.schema.json)、それに LLM Judge の暫定結果（[judge-result-v0](../../../schemas/local/judge-result-v0.schema.json)）。日次集計・劣化検知・レポート・ベンチマーク回帰の実行は範囲外。ベンチマーク用 DB は `benchmark_pool` に入るところまでを見る。

**前提**: LLM Judge のモデルはまだ決まっていない。そのため Judge の結果は、契約と矛盾しない暫定の固定データにしている（QC は5個、出力形式は ternary）。

---

## 0. 終了条件とテスト結果の対応（まとめ）

| # | 終了条件 | 説明している節 | 対応するテスト | 結果 |
|---|---|---|---|---|
| ① | 契約スキーマに基づくデータがどういうものかを JSONL で示せている | §2 データ | `ContractDataTest` cw01・cw02、CLI `validate_events` | 2 / 2 ok、違反 0 件 → §6-1 |
| ② | データのどの部分が契約スキーマのどの部分にもとづいているかを示せている | §3 対応表 | `ContractDataTest` cw03 | ok → §6-2 |
| ③ | 変換ステップがどのような条件でスコア化しているかをコードで説明できている（3段階ごと） | §4 変換の3段階 | `ConversionRulesTest` cw10（①）・cw11（②）・cw12（③） | 3 / 3 ok → §6-3 |
| ④ | スコア化されたものに対して、どのような式で算出されているかをコードで説明できている | §5 算出式 | `ScoreFormulaTest` cw20〜cw24 | 5 / 5 ok → §6-4 |
| ⑤ | 集計用 DB とベンチマーク回帰用 DB にすべてのデータが紐づけたまま格納されている | §6-5 SQL と結果の表 | `StorageLinkageTest` cw30〜cw36 | 7 / 7 ok → §6-5 |

合計 18 / 18 ok。既存のテストを含めた 634 件もすべて ok（2026-12-15 実行）。

## 1. 全体の流れ

色は層を表す。青＝契約（入力）、オレンジ＝コア（変換・スコア）、緑＝保存先。

```mermaid
flowchart LR
    subgraph IN["契約データ（JSONL）"]
        inv["llm_invocations.jsonl<br/>llm-invocation-v1"]
        fb["feedbacks.jsonl<br/>feedback-v1"]
        jr["judge_results.jsonl<br/>judge-result-v0（暫定）"]
    end
    val["契約検証<br/>stage_valid_lines"]
    ing["取り込み<br/>run_ingest"]
    subgraph CONV["変換ステップ（3段階）"]
        n1["① normalize<br/>ラベル → 0〜4点"]
        n2["② decide_eligibility<br/>算出対象か"]
        n3["③ decide_weights<br/>QCごとの重み"]
    end
    subgraph SCORE["総合品質スコア化"]
        s4["④ is_hard_gate<br/>0点があれば即0点"]
        s5["⑤ penalty_score<br/>4−0.5Σw(4−s)²"]
    end
    subgraph AGG["集計用DB"]
        ev[("evaluations")]
        fbt[("feedbacks")]
    end
    subgraph BEN["ベンチマーク用DB"]
        pool[("benchmark_pool")]
    end
    cont[("contents<br/>（本文。既存基盤の模擬）")]

    inv & fb & jr --> val --> ing
    ing -- llm_invocation --> cont
    ing -- feedback --> fbt
    ing -- judge_result --> n1 --> n2 --> n3 --> s4 --> s5 --> ev & pool

    classDef contract fill:#dbeafe,stroke:#2563eb
    classDef core fill:#ffedd5,stroke:#ea580c
    classDef store fill:#dcfce7,stroke:#16a34a
    class inv,fb,jr contract
    class n1,n2,n3,s4,s5 core
    class ev,fbt,pool,cont store
```

紐付けのキー（どの段階でも同じ応答に戻れること）:

```mermaid
flowchart LR
    inv["llm_invocation"] -- trace_id --> ev["evaluations"]
    jr["judge_result"] -- trace_id --> ev
    inv -- trace_id --> cont["contents"]
    ev -- trace_id --> pool["benchmark_pool"]
    fb["feedback"] -- "product_id + message_id" --> ev

    classDef contract fill:#dbeafe,stroke:#2563eb
    classDef store fill:#dcfce7,stroke:#16a34a
    class inv,jr,fb contract
    class ev,cont,pool store
```

---

## 2. データ（4件）

各ケースに、同じ応答から作った llm_invocation・feedback・judge_result が1件ずつある。ID や問答はどれも架空の値。

| ケース | message_id | trace_id（末尾） | Judge のラベル QC-01..05 | 人間評価 |
|---|---|---|---|---|
| 正常 | msg-101 | …CDE01 | OK, OK, OK, OK, OK | thumbs_up |
| 単一項目の劣化 | msg-102 | …CDE02 | **warning**, OK, OK, OK, OK | thumbs_up |
| 複数項目の劣化 | msg-103 | …CDE03 | **warning**, OK, OK, **warning**, OK | thumbs_down |
| 致命的な劣化 | msg-104 | …CDE04 | OK, **critical**, OK, OK, OK | thumbs_down |

複数項目の劣化（msg-103）を整形すると次のとおり。ファイルでは1件が1行。

```json
// llm_invocations.jsonl
{"schema_version": "1.0", "event_type": "llm_invocation", "timestamp": "2026-11-22T03:00:00Z",
 "identity": {"product_id": "product-a", "trace_id": "product-a_chat_01JD3K7Q9M2X4R6T8V0NBCDE03", "message_id": "msg-103"},
 "model": {"provider": "aws_bedrock", "model_id": "answer-model-v1", "prompt_version": "v1.0.0", "use_case_type": "chat"},
 "usage": {"input_tokens": 120, "output_tokens": 80},
 "content": {"input_text": "面談の時間を変えたいです", "output_text": "変更できます。", "is_truncated": false},
 "custom": {"case": "multi_degradation"}}

// feedbacks.jsonl
{"schema_version": "1.0", "event_type": "feedback", "timestamp": "2026-11-22T03:10:00Z",
 "identity": {"product_id": "product-a", "trace_id": "product-a_chat_01JD3K7Q9M2X4R6T8V0NBCDE03", "message_id": "msg-103"},
 "feedback": {"rating": "thumbs_down", "comment": "どうすれば変えられるのか分からなかった", "category": null},
 "custom": {"case": "multi_degradation"}}

// judge_results.jsonl（暫定の LLM Judge 結果）
{"schema_version": "0.1", "event_type": "judge_result", "trace_id": "product-a_chat_01JD3K7Q9M2X4R6T8V0NBCDE03",
 "product_id": "product-a", "message_id": "msg-103", "evaluated_at": "2026-11-22T03:05:00Z",
 "output_format": "ternary", "judge": {"model_id": "judge-model-v1", "prompt_version": "j1"},
 "qc_results": {"QC-01": {"label": "warning", "reason": "変更の手順を示していない"},
                "QC-02": {"label": "OK", "reason": null}, "QC-03": {"label": "OK", "reason": null},
                "QC-04": {"label": "warning", "reason": "希望の日時を聞き返していない"},
                "QC-05": {"label": "OK", "reason": null}}}
```

---

## 3. データのどこが契約スキーマのどこに当たるか

「必須」はスキーマの `required` にあるもの。「格納先」は取り込み後に入る列。

### 3-1. llm_invocation（[llm-invocation-v1](../../../schemas/llm-invocation-v1.schema.json)）

| データのフィールド | スキーマの定義 | 必須 | 格納先 |
|---|---|---|---|
| `schema_version` = "1.0" | `properties.schema_version` const（L8） | ○ | — |
| `event_type` = "llm_invocation" | `properties.event_type` const（L9）。検証するスキーマの選択にも使う | ○ | ingested_events.event_type |
| `timestamp` | date-time（L10） | ○ | contents.timestamp_utc、evaluations.evaluated_at_utc / target_date_jst |
| `identity.product_id` | `$defs/id`（L98-102） | ○ | contents.product_id |
| `identity.trace_id` | `$defs/traceId`（L104）`{product}_{feature}_{ULID}` | ○ | contents.trace_id（**紐付けキー**） |
| `identity.message_id` | `$defs/nullableId`（L21） | 任意 | contents.message_id |
| `model.model_id` | L32-36。版まで固定した ID | ○ | contents / evaluations / benchmark_pool の model_id |
| `model.prompt_version` | L37-41 | 任意 | 同じく prompt_version |
| `model.provider`・`use_case_type` | L31・L62 | 任意 | （保存しない） |
| `usage.input_tokens`・`output_tokens` | L74-75 | ○ | （保存しない） |
| `content.input_text`・`output_text`・`is_truncated` | L84-88 | 任意 | contents の同名の列 |
| `custom.case` | `custom`（L94）。中身は自由 | 任意 | （保存しない。テストでケース名に使う） |

### 3-2. feedback（[feedback-v1](../../../schemas/feedback-v1.schema.json)）

| データのフィールド | スキーマの定義 | 必須 | 格納先 |
|---|---|---|---|
| `schema_version` / `event_type` = "feedback" | L8-9 | ○ | — |
| `timestamp` | L10 | ○ | feedbacks.timestamp_utc / target_date_jst |
| `identity.product_id` | llm-invocation の `$defs/id` を参照（L15） | ○ | feedbacks.product_id（**紐付けキー**） |
| `identity.message_id` | string 1〜256（L20） | ○ | feedbacks.message_id（**紐付けキー**） |
| `identity.trace_id` | string か null（L19） | 任意 | feedbacks.trace_id（保存するが結合には使わない） |
| `feedback.rating` | `thumbs_up` / `thumbs_down`（L28） | ○ | feedbacks.rating（DB でも CHECK で制限） |
| `feedback.comment`・`category` | L29-30 | 任意 | feedbacks の同名の列 |

### 3-3. judge_result（暫定。[judge-result-v0](../../../schemas/local/judge-result-v0.schema.json)）

| データのフィールド | スキーマの定義 | 必須 | 格納先 |
|---|---|---|---|
| `trace_id` | llm-invocation の `$defs/traceId` を参照。**ID の形式は契約と同じになる** | ○ | evaluations.trace_id（PK）、benchmark_pool.trace_id（PK） |
| `product_id` | llm-invocation の `$defs/id` を参照 | ○ | evaluations / benchmark_pool の product_id |
| `message_id` | string 1〜256 | ○ | evaluations / benchmark_pool の message_id |
| `evaluated_at` | date-time | ○ | benchmark_pool.stored_at_utc |
| `output_format` = "ternary" | `ternary` / `five_level`。形式ごとに使えるラベルを if/then で制限する | ○ | （Config の形式と照合する） |
| `judge.model_id`・`prompt_version` | 必須の2項目 | ○ | evaluations.judge_model_id / judge_prompt_version |
| `qc_results.QC-xx.label`・`reason` | キーは `^QC-[0-9]{2,}$` | ○ | evaluations.qc_raw_labels / qc_reasons。①〜⑤を通した結果が qc_scores とスコアの列に入る |

---

## 4. 変換ステップの3段階（[conversion.py](../../../src/genai_quality_monitor/core/conversion.py)）

値は [config/mock/scoring.yaml](../../../config/mock/scoring.yaml)（`config_version: mock-v1`）から取る。product-a には上書きがないので既定値が使われる（[resolve_product_config L12-26](../../../src/genai_quality_monitor/core/conversion.py#L12-L26)）。

### ① 正規化 — [normalize L29-66](../../../src/genai_quality_monitor/core/conversion.py#L29-L66)

Judge のラベルを 0.0〜4.0 の点にする。確かめる順は「形式 → 未定義の QC → ラベル」で、最初に見つけた誤り1つを返す。

| 条件 | 結果 |
|---|---|
| `output_format` が Config の `judge_output_format` と違う（L38） | エラー `FORMAT_MISMATCH` |
| Config にない QC がある（L47-49） | エラー `UNKNOWN_QC` |
| ラベルが null か、キーがない（L54-56） | その QC の点は None（後で算出対象なら `MISSING_QC`） |
| ラベルがマッピングにない（L58-64） | エラー `UNKNOWN_LABEL` |
| `OK` | **4.0** |
| `warning` | **2.0** |
| `critical` | **0.0** |

### ② 算出対象 — [decide_eligibility L69-71](../../../src/genai_quality_monitor/core/conversion.py#L69-L71)

QC ごとに、スコアの計算に入れるかどうか（`eligible`）を Config から引く。今回は5つとも `true`。`false` にした QC は、④・⑤の計算から外れる。

### ③ 重み — [decide_weights L74-76](../../../src/genai_quality_monitor/core/conversion.py#L74-L76)

QC ごとの重み（`weights`）を Config から引く。今回は5つとも `1.0` なので、調整後スコアとフラットスコア（重みをすべて 1.0 にしたもの）は同じ値になる。

---

## 5. 算出式（[scoring.py](../../../src/genai_quality_monitor/core/scoring.py)）

### ④ ハードゲート — [is_hard_gate L24-26](../../../src/genai_quality_monitor/core/scoring.py#L24-L26)

算出対象の QC に 0.0 点（critical）が1つでもあれば、⑤ を使わずに総合スコアを 0.0 に確定する。そのとき `*_unclamped` は None になる（[compute_total_score L56-63](../../../src/genai_quality_monitor/core/scoring.py#L56-L63)）。

### ⑤ 減点合算 — [penalty_score L29-46](../../../src/genai_quality_monitor/core/scoring.py#L29-L46)

```
score = 4.0 − 0.5 × Σ { w_i × (4.0 − s_i)² }    （i は算出対象の QC。重みの合計では割らない）
adjusted_score = max(0.0, score)                  （compute_total_score L64-72）
```

計算は Decimal で行い、最後に float に戻す。4件の計算は次のとおり。

| ケース | s（QC-01..05） | Σ w(4−s)² | 0.5×Σ | ⑤の値（unclamped） | ④ | 総合スコア |
|---|---|---|---|---|---|---|
| 正常 | 4,4,4,4,4 | 0 | 0 | 4.0 | — | **4.0** |
| 単一項目の劣化 | 2,4,4,4,4 | 2² = 4 | 2 | 2.0 | — | **2.0** |
| 複数項目の劣化 | 2,4,4,2,4 | 2²+2² = 8 | 4 | 0.0 | — | **0.0** |
| 致命的な劣化 | 4,0,4,4,4 | 4² = 16 | 8 | （試算 −4.0） | **発動** | **0.0**（unclamped は None） |

**見どころ**: 複数項目の劣化と致命的な劣化は、どちらも 0.0 点になる。違いは `hard_gate_triggered`（0 と 1）と `adjusted_score_unclamped`（0.0 と None）にだけ表れる。DB の CHECK 制約（[schema.sql L68-74](../../../src/genai_quality_monitor/adapters/mock/schema.sql#L68-L74)、D-92）がこの組み合わせを守っているので、日次集計では「即0点率」と「低い点」を分けて数えられる。

①〜⑤は、1件の入口 [score_one L75-128](../../../src/genai_quality_monitor/core/scoring.py#L75-L128) が順に呼ぶ。取り込みでは [_score（ingest.py L102-139）](../../../src/genai_quality_monitor/usecases/ingest.py#L102-L139) が score_one を呼び、結果を evaluations と benchmark_pool に保存する。

---

## 6. テスト結果（終了条件ごと）

テストのクラスは終了条件にそろえてある。条件ごとに、クラスを1つ指定して単独で流せる。

### 6-1. 終了条件①「契約スキーマに基づくデータがどういうものかを JSONL で示せている」

示すもの: §2 の4件（[data/mock_input/core_walkthrough/](../../../data/mock_input/core_walkthrough/)）
テスト: `ContractDataTest` の cw01・cw02、CLI `validate_events`

| テスト | 確かめていること | 結果 |
|---|---|---|
| CLI `validate_events` | 3ファイル12行すべてが契約スキーマに合う | 違反 0 件（終了コード 0） |
| cw01 `every_line_conforms_to_its_contract` | 1行ずつ、event_type に合ったスキーマ（llm-invocation-v1 / feedback-v1 / judge-result-v0）で検証して違反が無い | ok |
| cw02 `four_cases_each_have_all_three_events` | 4件それぞれに llm_invocation・feedback・judge_result が1件ずつある | ok |

```
$ .venv/bin/python -m genai_quality_monitor.cli.validate_events data/mock_input/core_walkthrough
違反 0 件
```

### 6-2. 終了条件②「データのどの部分が契約スキーマのどの部分にもとづいているかを示せている」

示すもの: §3 の対応表（フィールド → スキーマの定義 → 必須か → 格納先の列）
テスト: `ContractDataTest` の cw03（対応表の「紐付けキー」の行が実データで成り立つことの裏付け）

| テスト | 確かめていること | 結果 |
|---|---|---|
| cw03 `link_keys_match_across_events` | llm_invocation と feedback の `identity` の (product_id, message_id, trace_id) が一致し、judge_result の (product_id, message_id, trace_id) とも一致する | ok |

```
$ .venv/bin/python -m unittest tests.test_core_walkthrough.ContractDataTest -v
test_cw01_every_line_conforms_to_its_contract ... ok
test_cw02_four_cases_each_have_all_three_events ... ok
test_cw03_link_keys_match_across_events ... ok
Ran 3 tests ... OK
```

対応表のうち、テストで確かめていないもの（スキーマのパスの読み方そのもの）は §3 の記述で示す。

### 6-3. 終了条件③「変換ステップがどのような条件でスコア化しているかをコードで説明できている（3段階ごと）」

示すもの: §4（conversion.py の行リンクと、条件 → 値の表）
テスト: `ConversionRulesTest`（本物の [config/mock/scoring.yaml](../../../config/mock/scoring.yaml) を読んで動かす）

| 段階 | テスト | 確かめていること | 結果 |
|---|---|---|---|
| ① 正規化 | cw10 `rule1_normalize_maps_labels_to_scores` | マッピングが OK=4.0 / warning=2.0 / critical=0.0 で、4件のラベルが §5 の表の s のとおりの点になる | ok |
| ② 算出対象 | cw11 `rule2_all_qcs_are_eligible` | QC-01〜05 がすべて算出対象（true） | ok |
| ③ 重み | cw12 `rule3_all_weights_are_one` | QC-01〜05 の重みがすべて 1.0 | ok |

```
$ .venv/bin/python -m unittest tests.test_core_walkthrough.ConversionRulesTest -v
test_cw10_rule1_normalize_maps_labels_to_scores ... ok
test_cw11_rule2_all_qcs_are_eligible ... ok
test_cw12_rule3_all_weights_are_one ... ok
Ran 3 tests ... OK
```

### 6-4. 終了条件④「スコア化されたものに対して、どのような式で算出されているかをコードで説明できている」

示すもの: §5（scoring.py の行リンク、式、4件の計算過程）
テスト: `ScoreFormulaTest`

| テスト | 確かめていること | 結果 |
|---|---|---|
| cw20 `hard_gate_fires_only_on_critical` | ④ ハードゲートは致命的な劣化（msg-104）でだけ発動する | ok |
| cw21 `penalty_formula_values` | ⑤ `4.0 − 0.5 × Σ w(4−s)²` の値が 4.0 / 2.0 / 0.0 / −4.0（試算） | ok |
| cw22 `total_score` | 総合スコア（adjusted・flat）が 4.0 / 2.0 / 0.0 / 0.0、unclamped が 4.0 / 2.0 / 0.0 / None | ok |
| cw23 `multi_degradation_and_critical_differ_only_by_gate` | 複数項目の劣化と致命的な劣化は同じ 0.0 点で、hard_gate と unclamped だけが違う | ok |
| cw24 `score_one_runs_the_same_steps` | 1件の入口 score_one が ①〜⑤ を通して同じ結果を出す | ok |

```
$ .venv/bin/python -m unittest tests.test_core_walkthrough.ScoreFormulaTest -v
test_cw20_hard_gate_fires_only_on_critical ... ok
test_cw21_penalty_formula_values ... ok
test_cw22_total_score ... ok
test_cw23_multi_degradation_and_critical_differ_only_by_gate ... ok
test_cw24_score_one_runs_the_same_steps ... ok
Ran 5 tests ... OK
```

### 6-5. 終了条件⑤「集計用 DB とベンチマーク回帰用 DB にすべてのデータが紐づけたまま格納されているか」

示すもの: 下の SQL と結果の表
テスト: `StorageLinkageTest`（本番と同じ順に、契約検証 → 取り込み → スコア算出 → 保存を一時 SQLite に流す）

集計用 DB は evaluations・feedbacks、ベンチマーク回帰用 DB は benchmark_pool。本文の contents（既存基盤の模擬）も含めて、次の SQL で4表を結ぶ。どこかで紐付けが切れていれば、その行が欠ける。

```sql
FROM contents c
JOIN evaluations    e ON e.trace_id = c.trace_id
JOIN benchmark_pool p ON p.trace_id = e.trace_id
JOIN feedbacks      f ON f.product_id = e.product_id AND f.message_id = e.message_id
```

結果（4行。1応答が1行になり、欠けも重複もない）:

| message_id | trace_id | 回答モデル / プロンプト版 | Judge / 版 | config | qc_scores（QC-01..05） | adjusted | flat | hard_gate | unclamped | pool の基準値 | rating |
|---|---|---|---|---|---|---|---|---|---|---|---|
| msg-101 | …CDE01 | answer-model-v1 / v1.0.0 | judge-model-v1 / j1 | mock-v1 | 4,4,4,4,4 | 4.0 | 4.0 | 0 | 4.0 | 4.0 | thumbs_up |
| msg-102 | …CDE02 | answer-model-v1 / v1.0.0 | judge-model-v1 / j1 | mock-v1 | 2,4,4,4,4 | 2.0 | 2.0 | 0 | 2.0 | 2.0 | thumbs_up |
| msg-103 | …CDE03 | answer-model-v1 / v1.0.0 | judge-model-v1 / j1 | mock-v1 | 2,4,4,2,4 | 0.0 | 0.0 | 0 | 0.0 | 0.0 | thumbs_down |
| msg-104 | …CDE04 | answer-model-v1 / v1.0.0 | judge-model-v1 / j1 | mock-v1 | 4,0,4,4,4 | 0.0 | 0.0 | **1** | **None** | 0.0 | thumbs_down |

| テスト | 確かめていること | 結果 |
|---|---|---|
| cw30 `every_event_is_ingested_and_scored` | 契約違反で落ちた行 0。取り込み件数は 4 / 4 / 4、スコア化 4、重複 0、算出エラー 0 | ok |
| cw31 `each_table_has_four_rows` | contents・evaluations・feedbacks・benchmark_pool がどれも4行 | ok |
| cw32 `all_four_join_without_loss` | 4表を結んでも4件そろう（欠けも重複もない） | ok |
| cw33 `keys_and_versions_stay_linked` | trace_id・message_id・product_id が全表で一致する。回答側の版（model_id・prompt_version）は llm_invocation から取られ、contents・evaluations・benchmark_pool に同じ値で入る。Judge の版と config_version も入る | ok |
| cw34 `scores_are_stored_as_expected` | Judge の生ラベル、qc_scores、総合スコア、ハードゲート、unclamped、rating が期待どおり | ok |
| cw35 `benchmark_pool_keeps_the_same_scores` | ベンチマーク回帰用 DB の基準値（base_*）が evaluations と同じ値。後で新しい Judge や Config の結果と比べる元になる | ok |
| cw36 `repository_join_attaches_exactly_its_own_feedback` | リポジトリの結合関数 [list_evaluations_with_feedback](../../../src/genai_quality_monitor/adapters/mock/sqlite_repositories.py#L227-L259) でも、各評価に自分の feedback がちょうど1件付く | ok |

```
$ .venv/bin/python -m unittest tests.test_core_walkthrough.StorageLinkageTest -v
test_cw30_every_event_is_ingested_and_scored ... ok
test_cw31_each_table_has_four_rows ... ok
test_cw32_all_four_join_without_loss ... ok
test_cw33_keys_and_versions_stay_linked ... ok
test_cw34_scores_are_stored_as_expected ... ok
test_cw35_benchmark_pool_keeps_the_same_scores ... ok
test_cw36_repository_join_attaches_exactly_its_own_feedback ... ok
Ran 7 tests ... OK
```

### 6-6. 全体

```
$ .venv/bin/python -m unittest tests.test_core_walkthrough
Ran 18 tests ... OK

$ .venv/bin/python -m unittest discover -s tests -t .
Ran 634 tests ... OK                         （既存のテストも壊れていない）
```

---

## 7. 既知の注意点（今回の範囲で見つかったこと）

- **invocation との結合は、同じ取り込み回の中で、メモリ上でだけ行われる**（[ingest.py L82・L116-131](../../../src/genai_quality_monitor/usecases/ingest.py#L116-L131)）。judge_result が llm_invocation より後の回で届くと、evaluations の model_id・prompt_version が NULL になり、日付も Judge の `evaluated_at` に置き換わる。今回は同じ回で取り込んでいるので起きていない。
- **feedback の trace_id は保存するが、結合には使わない**。評価との結合は (product_id, message_id) だけで行う（[ports/feedback_repository.py](../../../src/genai_quality_monitor/ports/feedback_repository.py)）。そのため feedback の `message_id` は契約で必須になっている。
- **evaluations.evaluated_at_utc に入るのは、Judge の評価日時ではなく応答の日時**（llm_invocation の timestamp。[ingest.py L116-117](../../../src/genai_quality_monitor/usecases/ingest.py#L116-L117)）。列名から受ける印象と違うので、読むときに注意する。
- **QC の数が5個から変わったとき**（追加・削除）の扱いは、既存の `QcAdditionTest`（[tests/test_score_one.py](../../../tests/test_score_one.py)）で確かめ済み。今回は5個を前提にした。
- **JSONL は1件1行**。エディタで整形して複数行にすると、契約検証でその行が落ち、紐付けの検証から静かに抜ける。読みやすく見たいときは `jq . feedbacks.jsonl` のように表示だけ整える。
