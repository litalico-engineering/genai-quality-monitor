# 契約スキーマと既存モデル定義の比較

正本の契約スキーマ（`genai-quality-contracts` の `schemas/`）の項目が、取り込みで作るレコード（`core/models.py`）と保存先（`adapters/mock/schema.sql`）のどこに入るかをまとめる。あわせて、変換先レコードの必須項目と重複排除キーを書き出す。

* 読んだ正本: `litalico-engineering/genai-quality-contracts` のコミット `86b21186ce1a84faed3701844129d33591a06653`（2026-11-15）。`product_id` と `trace_id` の行だけ、G8 の解決に合わせて `c15db4cacb479df77b8ad1805f813e926f8849ab`（2026-12-11）で直した
* 読んだ実装: `core/models.py`・`core/idempotency.py`・`core/judge_result.py`・`cli/mock_smoke.py`・`adapters/mock/schema.sql`（2026-12-11 の main）
* このリポジトリにはまだ `schemas/` が無い（要件 前準備② で置くことになっている）
* **`judge-result-v0` は正本の契約ではない。** 正本にあるのは `event-v1`・`llm-invocation-v1`・`feedback-v1`（と、モックでは使わない `agent-step-v1`・`review-result-v1`）だけ。`judge-result-v0` は、このリポジトリがモック用に暫定で決めた形（理由は [1-1](#1-1-judge-result-v0-を暫定で決めた理由)）

## 1. 全体の対応

```mermaid
flowchart LR
    subgraph C["正本の契約（genai-quality-contracts）"]
        EV["event-v1<br/>（oneOf の外枠）"]
        LI["llm-invocation-v1"]
        FB["feedback-v1"]
    end
    subgraph T["モック用の暫定（このリポジトリが決めた形）"]
        JR["judge-result-v0<br/>（event-v1 の oneOf に入っていない）"]
    end
    subgraph M["core/models.py"]
        RE["RawEvent<br/>payload + idempotency_key"]
        CR["ContentRecord"]
        FR["FeedbackRecord"]
        RJ["RawJudgeResult"]
        ER["EvaluationRecord"]
    end
    subgraph D["schema.sql"]
        T1[("contents")]
        T2[("feedbacks")]
        T3[("evaluations")]
        T0[("ingested_events")]
    end
    EV --> RE
    RE -. キー .-> T0
    LI --> CR --> T1
    FB --> FR --> T2
    JR --> RJ -- "score_one" --> ER --> T3
    LI -. "model_id・prompt_version・timestamp" .-> ER
```

| 契約スキーマ | 変換先レコード | 保存先 | 詰め替える場所 |
|---|---|---|---|
| `event-v1`（`oneOf` で下の4つのどれか） | `RawEvent` | `ingested_events`（キーだけ） | `EventSource`（モック: `LocalFileEventSource`） |
| `llm-invocation-v1` | `ContentRecord` | `contents`（既存基盤の持ち物） | 取り込みの前の準備処理（モック: `mock_smoke`） |
| `feedback-v1` | `FeedbackRecord` | `feedbacks` | いまは `mock_smoke`。F1 で `EventSource` に移す |
| `judge-result-v0`（**モック用の暫定。正本に無い**） | `RawJudgeResult` → `EvaluationRecord` | `evaluations` | `parse_judge_result` → `score_one` → main |
| `agent-step-v1`・`review-result-v1` | なし | なし | 使わない（`$ref` を解決するためだけに置く） |

### 1-1. judge-result-v0 を暫定で決めた理由

1. **Judge がまだ決まっていない。** どのモデルを使い、どんな形で出力するかは T1 で決める（ADR 0001 P1、設計検討メモ「LLM-as-a-Judge: モデル非依存・未定」）。そのため、正本の契約には Judge の出力の形がまだ無い。
2. **それでもスコア化には Judge の評価が要る。** ①正規化 → ②対象外制御 → ③重み付け の入力は、Judge の QC ごとのラベルと理由。`llm_invocation` と `feedback` だけでは、取り込みから集計までを通しで動かせない。
3. **そこでモック用に最低限の形を決めた**（要件 前準備②）。置き場所を `schemas/local/` に分け、版を `v0` にし、ファイルの `description` に「正本ではない」と書くことになっている。

正本との違い:

* `event-v1` の `oneOf` に入っていないので、正本の外枠（`schema_version` `"1.0"`・`identity` など）には乗らない。`trace_id`・`product_id` を平らに持ち、サンプルの `schema_version` は `"0.1"`
* そのため重複排除キーも別の形（`identity.trace_id`・`timestamp` ではなく、`trace_id`・`evaluated_at`）

Judge が決まると、この形は差し替わる。Judge の出力を共通の形（`RawJudgeResult`）に直す `parse_judge_result` をアダプタ側に移すことになっているので（[2章 R7](../../design/02-hexagonal-architecture.md)）、直すのはアダプタだけで済み、`RawJudgeResult` から後ろ（スコア化・集計）は変わらない。**このメモの 2-3 の表は、その差し替えまでの仮の対応として読むこと。**

## 2. 項目ごとの比較表

「契約」の列: **必** = `required`、任 = 任意、null可 = `null` を許す。「レコード」の列: **必** = dataclass に既定値が無い、任 = 既定値 `None` などがある。

### 2-1. feedback-v1 → FeedbackRecord → feedbacks

| 契約の項目 | 契約 | 型・制約 | レコードの項目 | レコード | DDL | 変換 |
|---|---|---|---|---|---|---|
| `schema_version` | **必** | `"1.0"` | — | — | — | 持たない |
| `event_type` | **必** | `"feedback"` | — | — | — | キーの先頭に使う |
| `timestamp` | **必** | date-time | `timestamp_utc` | **必** | NOT NULL | `parse_utc`（UTC の datetime。小数秒は6桁まで） |
| （`timestamp` から） | — | — | `target_date_jst` | **必** | NOT NULL | JST の日付 |
| `identity.product_id` | **必** | `^[a-z0-9][a-z0-9-]{0,62}$`（`trace_id` の各部分と同じ。G8） | `product_id` | **必** | NOT NULL | そのまま |
| `identity.message_id` | **必** | 文字列 1〜256 | `message_id` | **必** | NOT NULL | そのまま（人間評価の主軸） |
| `identity.trace_id` | 任・null可 | 文字列 | `trace_id` | 任 | NULL可 | そのまま |
| `identity.tenant_id`・`user_code`・`session_id` | 任・null可 | 文字列 | — | — | — | 持たない |
| `feedback.rating` | **必** | `thumbs_up` / `thumbs_down` | `rating` | **必** | NOT NULL・CHECK | そのまま |
| `feedback.comment` | 任・null可 | 文字列 | `comment` | 任 | NULL可 | そのまま |
| `feedback.category` | 任・null可 | 文字列 | `category` | 任 | NULL可 | そのまま |
| `custom` | 任 | オブジェクト | — | — | — | 持たない |
| （計算） | — | — | `idempotency_key` | **必** | NOT NULL UNIQUE | 3章のキー |

### 2-2. llm-invocation-v1 → ContentRecord → contents（と EvaluationRecord の一部）

| 契約の項目 | 契約 | 型・制約 | レコードの項目 | レコード | DDL | 変換 |
|---|---|---|---|---|---|---|
| `timestamp` | **必** | date-time | `ContentRecord.timestamp_utc`・`target_date_jst` | **必** | NOT NULL | `parse_utc`。評価の基準日にも使う（回答日時。F2・D-27） |
| `identity.product_id` | **必** | `^[a-z0-9][a-z0-9-]{0,62}$`（`trace_id` の各部分と同じ。G8） | `product_id` | **必** | NOT NULL | そのまま |
| `identity.trace_id` | **必** | `{product_id}_{feature_id}_{ULID}` の形（feature_id は省略可）。SDK が組み立てるときの決まりで、スキーマも取り込みも `product_id` との一致は確かめない（G8） | `trace_id` | **必** | PK | そのまま |
| `identity.message_id` | 任・null可 | 文字列 1〜256 | `message_id` | 任 | NULL可 | そのまま |
| `identity.run_id`・`conversation_id`・`turn_index` ほか | 任・null可 | — | — | — | — | 持たない |
| `model.model_id` | **必** | 版まで固定した ID | `model_id`（`ContentRecord`・`EvaluationRecord`） | 任 | NULL可 | そのまま |
| `model.prompt_version` | 任 | 文字列（`default: unversioned` は注釈だけ） | `prompt_version`（同上） | 任 | NULL可 | そのまま（欠落・空・`unversioned` をそろえていない。4章 G4） |
| `model.guardrail_*`・`knowledge_version`・`temperature`・`use_case_type`・`risk_tier` ほか | 任・null可 | — | — | — | — | 持たない |
| `usage.*` | **必**（`input_tokens`・`output_tokens`） | 整数 | — | — | — | 持たない |
| `content.input_text`・`output_text` | 任・null可 | 文字列 | `input_text`・`output_text` | 任 | NULL可 | そのまま |
| `content.is_truncated` | 任 | 真偽（既定 false） | `is_truncated` | 任（既定 False） | NOT NULL 既定0 | 無ければ False |
| `content.input_s3_uri`・`output_s3_uri` | 任・null可 | 文字列 | — | — | — | 持たない |

### 2-3. judge-result-v0（モック用の暫定。正本に無い）→ RawJudgeResult → EvaluationRecord → evaluations

> この表の左側は正本の契約ではなく、Judge が決まるまでの仮の形（[1-1](#1-1-judge-result-v0-を暫定で決めた理由)）。

暫定スキーマのファイル（`schemas/local/judge-result-v0.schema.json`）はまだ無い。下の「契約」は要件 前準備② の「最低限の項目」と、サンプルデータ・`parse_judge_result` の実際の形から書いた。

| 項目（payload） | 要件 | `RawJudgeResult` | `EvaluationRecord` | DDL（`evaluations`） | 変換 |
|---|---|---|---|---|---|
| `trace_id` | 最低限 | **必** | `trace_id` **必** | PK | そのまま（評価の主軸） |
| `product_id` | 最低限 | **必** | `product_id` **必** | NOT NULL | そのまま |
| `message_id` | 最低限 | 任 | `message_id` **必**（None は可） | NULL可 | そのまま |
| `evaluated_at` | 最低限 | `evaluated_at_utc` **必** | `evaluated_at_utc` **必** | NOT NULL | **対話ログがあればその `timestamp`（回答日時）を入れる**。無いときだけ `evaluated_at`（D-27） |
| （上から） | — | — | `target_date_jst` **必** | NOT NULL | 同上の日時の JST の日付 |
| `output_format` | 最低限 | **必**（`ternary` / `five_level`） | **持たない** | **列が無い** | 4章 G2 |
| `judge_model_id` | 最低限（平らな形） | 任 | `judge_model_id` 任 | NULL可 | 実際は `judge.model_id` から読む（4章 G3） |
| `judge_prompt_version` | 最低限（平らな形） | 任 | `judge_prompt_version` 任 | NULL可 | 実際は `judge.prompt_version` から読む（4章 G3） |
| `qc_results.<QC>.label` | 最低限 | `qc_results` **必**（空はエラー） | `qc_raw_labels` **必** | NOT NULL・JSON | そのまま |
| `qc_results.<QC>.reason` | 最低限 | `QcJudgement.reason` 任 | `qc_reasons` **必**（値は None 可） | NOT NULL・JSON | そのまま |
| （score_one） | — | — | `qc_scores`・`qc_eligible`・`adjusted_score`・`flat_score`・`hard_gate_triggered`・`*_unclamped`・`config_version` | NOT NULL（`*_unclamped` は即0点のとき NULL） | Config から計算 |
| （計算） | — | — | `idempotency_key` **必** | NOT NULL UNIQUE | 3章のキー |

## 3. 変換先レコードの必須項目

dataclass で既定値が無い項目。`EvaluationRecord` の `message_id`・`*_unclamped` は既定値が無いので省略できないが、値は `None` でよい。

| レコード | 必須項目 | 任意項目 |
|---|---|---|
| `FeedbackRecord` | `idempotency_key`, `product_id`, `message_id`, `rating`, `timestamp_utc`, `target_date_jst` | `trace_id`, `comment`, `category` |
| `ContentRecord` | `trace_id`, `product_id`, `timestamp_utc`, `target_date_jst` | `message_id`, `model_id`, `prompt_version`, `input_text`, `output_text`, `is_truncated`（既定 False） |
| `RawJudgeResult` | `trace_id`, `product_id`, `output_format`, `qc_results`, `evaluated_at_utc` | `message_id`, `judge_model_id`, `judge_prompt_version` |
| `EvaluationRecord` | `trace_id`, `message_id`（None 可）, `product_id`, `idempotency_key`, `evaluated_at_utc`, `target_date_jst`, `adjusted_score`, `flat_score`, `hard_gate_triggered`, `adjusted_score_unclamped`（None 可）, `flat_score_unclamped`（None 可）, `qc_raw_labels`, `qc_scores`, `qc_reasons`, `qc_eligible`, `config_version` | `judge_model_id`, `judge_prompt_version`, `model_id`, `prompt_version` |

契約で必須なのにレコードで任意になっているもの: `llm_invocation` の `model.model_id`（契約は必須、`ContentRecord.model_id` は任意）。スキーマ検証を通った後なら実際は必ず入るので、害は無い。

## 4. 重複排除キー

```mermaid
flowchart TD
    A{event_type} -->|judge_result| J["judge_result#{trace_id}#{evaluated_at を UTC に}"]
    A -->|llm_invocation| L["llm_invocation#{identity.trace_id}#{timestamp を UTC に}"]
    A -->|feedback| F{identity.trace_id がある?}
    F -->|ある| F1["feedback#{trace_id}#{timestamp を UTC に}"]
    F -->|"無い・null・空"| F2["feedback#{product_id}/{message_id}#{timestamp を UTC に}"]
    J & L & F1 & F2 --> K[("ingested_events.idempotency_key（PK）")]
```

| 段 | 何で重複を除くか | 根拠 |
|---|---|---|
| 取り込みの台帳 | 上のキー。2回目は台帳で捨てる | ADR 0001 P9・S2、`core/idempotency.py` |
| `evaluations` | `trace_id`（PK）。キーが違っても同じ `trace_id` の2件目は `DUPLICATE_EVALUATION` として数え、保存しない | D-37 |
| `feedbacks` | `idempotency_key`（UNIQUE） | — |
| 集計 | 人間評価は `idempotency_key` で除き、同じ回答への付け直しは最初の日の最新の1件だけを数える | D-64、3章 N5 |

キーの細かい決まり:

* timestamp は RFC 3339 として読み、UTC の `Z` 付きにそろえる。小数秒は全桁を残し、末尾の 0 は落とす（D-86）
* キーに入る ID（`trace_id`・`product_id`・`message_id`）の形は確かめない（契約スキーマの検証が受け持つ）。`%`・`#`・`/` を `%25`・`%23`・`%2F` に置き換えてから入れる（D-94。D-87 の「英数字・`_`・`-` だけ」を変更。**コードはまだ D-87 のまま**）
* `feedback` で `trace_id` が無いときの代わりのキーは、基盤 ADR に定めが無い暫定のもの（ADR 0001 の確認事項、D-29）

## 5. 食い違い・確認したいこと

| # | 内容 | 影響 | 案 |
|---|---|---|---|
| G1 | 契約の `product_id` は `.` を許す（`^[a-z0-9][a-z0-9._-]{0,127}$`。**c15db4c で `.` は使えなくなった: G8**）が、キーの ID は `.` を許さない（D-87）。`feedback` の `message_id` も契約は1〜256文字なら何でもよいが、`trace_id` が無いときのキーでは英数字・`_`・`-` だけ | `trace_id` の無い 👎 のうち、`product_id` に `.` を含むもの・`message_id` に記号を含むものが、スキーマ違反ではないのに `rejected()` になる（`trace_id` がある場合は `trace_id` しか確かめないので通る）。また D-79 により、`.` を含む `product_id` はレポートのファイル名で `ValueError` になる | **設計は D-94 で決めた（契約を優先）。** 形を確かめるのは契約スキーマの検証だけにし、キーでは区切りの文字を置き換え、ファイル名は契約の `product_id` の形で確かめる。コードの直しは別の PR |
| G8 | **解決済み（2026-12-11）。** 契約の中の食い違い: `product_id` は `.`・`_` と128文字までを許していたが、`trace_id` の各部分は `[a-z0-9][a-z0-9-]{0,62}` だった | `product_id` に `.`・`_` を含む、または64文字以上のプロダクトは、SDK が `trace_id` を組み立てられない | 正本の回答: 意図した違いではなく、厳しい方にそろえた（c15db4c）。`trace_id` の中身は解釈せず一意なキーとして扱い、`product_id` は `identity.product_id` を使う。経緯とテストは [g8-trace-id-product-id.md](g8-trace-id-product-id.md) |
| G2 | 要件 前準備③ と 3章 F8 は `evaluations` に `judge_output_format` を持つとしているが、`EvaluationRecord` にも DDL にも無い | `config_change` の回帰で `RawJudgeResult` を組み直せない | F8 の実装で足す（既定値なしの項目。前の schema の DB は作り直し） |
| G3 | 要件は Judge の版を平らな `judge_model_id`・`judge_prompt_version` としているが、サンプルデータと `parse_judge_result` は `judge.model_id`・`judge.prompt_version`（入れ子） | 暫定スキーマを要件どおりに作ると、いまのデータとコードが通らない | 暫定スキーマを作るときにどちらかにそろえる（いまの実装に合わせて入れ子を推奨） |
| G4 | 契約は `prompt_version` の欠落・空・`unversioned` を「未記録」として同じに数えるとしているが、レコードはそのまま入れる | 版ごとに集計するときに3種類に分かれる | 取り込みで `None` にそろえるか、集計の側でそろえるかを決める |
| G5 | `EvaluationRecord.evaluated_at_utc` には、対話ログがあれば回答日時が入る（D-27） | 名前から Judge の評価日時と読み違えやすい | 名前を変えるか、`models.py` にコメントを足す |
| G6 | `schema.sql` の `ingested_events` のコメントが `event_type#trace_id#timestamp` だけを書いている | `trace_id` の無い `feedback` のキーが書かれていない | コメントを直す |
| G7 | `schemas/`・`schemas/local/judge-result-v0.schema.json` がリポジトリに無い | スキーマ検証ができない | 前準備② で置く。このメモの SHA を `schemas/README.md` に書く |
