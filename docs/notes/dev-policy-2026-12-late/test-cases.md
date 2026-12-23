# 「漏れなくダブりなく」のテストケース表

[開発方針](README.md)の終了条件 D3 で確かめるテストケースの表。実装する前に確定する（C5）。表の1行に、対応する unittest を1つ以上書く。

言葉と、D・C・R・B の番号の意味は[開発方針](README.md)のとおり。スコア化・入出力テキストなし・保存のケースは、このあと足す。その期待値を書くために、固定 Judge の結果の形と、保存するテーブルの列を5節・6節で決めておく。

```mermaid
flowchart LR
    c["契約検証<br/>V1〜V6"] --> i["LLM呼び出し記録の取り込み<br/>S1-L・S2-L"] --> j["固定 Judge<br/>→ スコア化<br/>（このあと足す）"] --> s["評価の保存<br/>（このあと足す）"]
    c --> f["人間フィードバックの取り込み<br/>S1-F〜S5-F"]
    classDef contract fill:#dbeafe,stroke:#2563eb
    classDef core fill:#ffedd5,stroke:#ea580c
    classDef store fill:#dcfce7,stroke:#16a34a
    class c contract
    class j core
    class i,s,f store
```

## 1. テストデータの決まり

- 正本の例（`schemas/examples/`）は、1件ずつ契約検証にかけるだけにする。保存と再送には、専用の架空データを使う。
- 理由：正本の例は1件ずつ形を示す見本で、続けて届くデータとしては作られていない。たとえば `llm-invocation-with-pipeline.json` は、`llm-invocation.json` に `pipeline`（仮名化パイプラインが書く、マスクの設定と結果の記録）を足しただけで、trace_id も同じ。実際に届くのは `pipeline` を書き足した後の1件だけだが、例をまとめて流すと2件が重複とみなされ、LLM呼び出し記録は5件で4行になる。
- 架空データのファイルは、末尾に改行を付ける。改行の後ろの空行を違反に数える誤りがあれば、V5・V6 の違反の件数が合わなくなって見つかる。

## 2. 契約検証

| ID | 入力 | 期待する結果 | 確かめる理由 |
|---|---|---|---|
| V1 | 正本の valid 15件を1件ずつ | どれも違反0件 | 正本と同じ判定をする |
| V2 | 正本の invalid 32件を1件ずつ | どれも違反が1つ以上 | 同上 |
| V3 | timestamp にタイムゾーンが無い。LLM呼び出し記録と人間フィードバックのそれぞれで試す | どちらも違反。場所は `timestamp` | 何日の分として数えるかが決まらなくなる（下の補足） |
| V4 | 知らない event_type | 違反。「対象外」には数えない | R6 の対象外は agent_step・review_result だけ |
| V5 | 正常 → 契約違反 → 正常 の3行 | 2件が通り、違反1件（2行目） | 1行の違反で、後ろの記録を漏らさない |
| V6 | 正常 → JSON として壊れた行 → 正常 の3行 | 2件が通り、違反1件（2行目） | 同上。読めない行でも止まらない |

V3 の補足：

- タイムゾーンが明記されていれば、UTC でも JST でもよい。JST に直せば日付が1つに決まる。
- 明記が無いと決まらない。`2026-12-23T20:00:00` は、UTC なら JST の 12/24、JST なら 12/23 になる。
- 契約はすでに明記を求めている（`format: date-time` は RFC 3339 の日時で、タイムゾーンが必須）。SDK も、標準の使い方なら UTC で付ける。
- ただし、プロダクトが自分で渡した timestamp の形は、SDK・仮名化パイプライン・基盤の取り込みのどこでも検査されない。そのため、こちらの入口で確かめる。
- 日付が決まらないと、次のことに困る。
  - LLM呼び出し記録：Judge の評価は呼び出しの日で数える（B15）。日次集計と7日移動平均に違う日のスコアが混ざり、劣化が始まった日や、版を変えた日の前後の比較がずれる。
  - 人間フィードバック：付いた日（JST）で数える（B14・R3）。人間bad率の日がずれる。
- 集計は 1月だが（C4）、通すとエラーが出ないまま保存され、後から正しい時刻に直せない。そのため入口で弾く。
- 項目が無い・null は、必須と型の検査で弾かれる。タイムゾーンが無いことは `format: date-time` の検査でしか弾けない。この検査を有効にし忘れても、V1・V2 は通ってしまう。

## 3. 再送：LLM呼び出し記録（R1）

| ID | 2回目の送り方 | 期待する結果 | 見つけたい誤り |
|---|---|---|---|
| S1-L | 同じファイルの中に同じ行が2回 | 1行、重複1件 | 1回の実行の中で重複を見落とす |
| S2-L | 同じファイルでコマンドを2回実行 | 2回目で行が増えず、重複1件 | 前回の保存分を見ていない |

## 4. 再送：人間フィードバック（R2）

C6 で人間フィードバックの保存を 1月に回した場合は、この表を D3 の判定から除く。

| ID | 2回目の送り方 | 期待する結果 | 見つけたい誤り |
|---|---|---|---|
| S1-F | 同じファイルの中に同じ行が2回 | 1行、重複1件 | S1-L と同じ |
| S2-F | 同じファイルでコマンドを2回実行 | 2回目で行が増えず、重複1件 | S2-L と同じ |
| S3-F | JSON のキーの順だけ違う | 1行、重複1件 | ハッシュの前にキーの順をそろえ忘れる |
| S4-F | 同じ評価で timestamp だけ違う（付け直し） | 2行、重複0件 | 別の評価まで重複として捨てる |
| S5-F | rating だけ違う（👍 と 👎。timestamp は同じ） | 2行、重複0件 | 評価の中身を見ずに重複とする |

S4-F の補足：

- 取り消してから同じ評価を付け直した場合も、別の評価として扱う。誤操作か、考え直した結果かは、記録からは区別できないため。
- 契約に「取り消し」を表す値は無いので、取り消し自体は届かない。時刻の違う同じ評価が2件届いた形になる。
- 2行をどう数えるかは人間bad率の話なので、1月に決める（C4）。

## 5. 固定 Judge の結果の形

基盤に judge_result の契約は無い（B1）ので、12月のモック用の形をここで決める。届くイベントではなく、Judge の戻り値として扱う。ファイルは JSONL で、1行が1件。trace_id で引く。

| 項目 | 必須 | 説明 |
|---|---|---|
| `trace_id` | ○ | 1つの trace_id に1件（R5） |
| `product_id` | ○ | LLM呼び出し記録と一致するかを確かめる |
| `evaluated_at` | ○ | Judge が評価した日時。集計には使わない |
| `output_format` | ○ | ラベルの形式。`ternary`（OK・warning・critical）か `five_level`（1〜5） |
| `judge.model_id`・`judge.prompt_version` | ○ | Judge の版（R5） |
| `qc_results` | ○ | QC の ID ごとに、`label`（必須）と `reason`（任意） |

消す前の `judge-result-v0` から、次の3つを外した。

- `schema_version`・`event_type`：イベントではないため。イベントとして流すと、V4 の「知らない event_type」になる。
- `message_id`：LLM呼び出し記録にあるため。v0 では必須で、message_id の無い呼び出しを評価できなかった（R5）。

## 6. テーブルの列

どのテーブルも、主キーの行が「無ければ書く」。重複の判定と保存が1つの操作になる（R1・R2）。

```mermaid
flowchart LR
    ev["LLM呼び出し記録"] -->|"① content"| c[("contents<br/>基盤の S3 の代わり")]
    ev -->|"② それ以外と置き場所"| m[("llm_invocations")]
    m -->|"評価の行がまだ無いもの"| r{"入力と出力が<br/>そろっているか（R4）"}
    c -->|"Judge のときに読む"| r
    r -->|"はい"| j["固定 Judge<br/>→ スコア化"] --> e[("evaluations")]
    r -->|"いいえ"| n["評価せず、件数を出す"]
    fb["人間フィードバック"] --> f[("feedbacks")]
    classDef contract fill:#dbeafe,stroke:#2563eb
    classDef core fill:#ffedd5,stroke:#ea580c
    classDef store fill:#dcfce7,stroke:#16a34a
    class ev,fb contract
    class r,j,n core
    class c,m,e,f store
```

日時（`_utc`）は UTC にそろえ、日付（`date_jst`）は JST に直して入れる。

### 6-1. LLM呼び出し記録：`contents` と `llm_invocations`

| テーブル | 主キー | ほかの列 |
|---|---|---|
| `contents` | `trace_id` | `input_text`（空可）・`output_text`（空可） |
| `llm_invocations` | `trace_id` | `product_id`・`message_id`（空可）・`model_id`・`prompt_version`（空可）・`input_tokens`・`output_tokens`・`content_ref`（空可）・`timestamp_utc`・`date_jst` |

- 入出力テキストは `llm_invocations` に持たず、置き場所（`content_ref`）だけを持つ。基盤も、`content` を S3 に置き、メタデータには `content_s3_uri` を残している（genai-quality-platform `functions/ingest.py` の `ingest_llm`）。
- `content` が無ければ、`content_ref` は空にする。`content_ref` があっても、入力と出力がそろっているとは限らない（値が null でも置かれる）。そのため、R4 の判定は Judge に渡す前にテキストを読んで行う。
- 書く順は基盤と同じで、`contents` が先。逆にすると、間で止まったときに、置き場所だけがあって中身の無い記録が残る。
- Judge に渡す対象は、今回届いた分ではなく「評価の行がまだ無いもの」から選ぶ。記録を保存した直後に止まると、次の実行ではその記録が重複になるが、評価は漏れない。

### 6-2. 評価：`evaluations`

主キーは `trace_id`（R5）。1月の日次集計と7日移動平均は、この表から計算する。

| 使いみち | 列 | 元 |
|---|---|---|
| 日ごとに数える | `product_id`・`date_jst`（**呼び出しの日**。B15） | LLM呼び出し記録 |
| スコア | `adjusted_score`・`flat_score`・`hard_gate_triggered`（即0点の印）・`adjusted_score_unclamped`・`flat_score_unclamped`（0.0 で止める前の値。即0点なら空） | スコア化 |
| 応答の側の変化を調べる | `model_id`・`prompt_version`（空可） | LLM呼び出し記録 |
| 物差しの側の変化を調べる | `judge_model_id`・`judge_prompt_version`・`config_version`（スコア設定の版） | Judge の結果・スコア設定 |
| 点数の内訳（QC ごとの JSON） | `qc_labels`・`qc_reasons`（Judge が返した QC）、`qc_scores`・`qc_eligible`（算出対象か。全 QC） | Judge の結果・スコア化 |
| 記録 | `evaluated_at_utc`（Judge が評価した日時） | Judge の結果 |

- LLM呼び出し記録の値を写すのは、基盤のメタデータがある DynamoDB に、テーブルの結合が無いため。保存した LLM呼び出し記録は書き換えない（R1）ので、写した値はずれない。
- スコアの範囲と、即0点の印と止める前の値の食い違いは、テーブルの CHECK で弾く（`05838f4` の `schema.sql` から引き継ぐ）。

スコアの無い QC は、理由によって残り方を変える。

| 状態 | 残り方 |
|---|---|
| 意図して算出対象から外した | `qc_scores` は null、`qc_eligible` は false。null はこの意味だけに使う |
| 算出対象なのに Judge の結果に無い、ラベルが読めないなど | エラー。評価の行を作らず、実行結果に種類・trace_id・QC と件数を出す。評価の行が無いので、原因を直すまで次の実行でも出る |
| `qc_scores` に QC のキーが無い | コードの誤り。保存のときに弾く |

### 6-3. 人間フィードバック：`feedbacks`

| 主キー | ほかの列 |
|---|---|
| `feedback_id`（R2） | `product_id`・`message_id`・`trace_id`（空可）・`rating`・`comment`（空可）・`category`（空可）・`timestamp_utc`・`date_jst`（**付いた日**。B14・R3） |

- 付いた日時は `evaluations` に持たない。評価は呼び出しの日、人間フィードバックは付いた日で別々に集計し、集計した数字どうしを比べる（B14〜B16）。
- 先に結び付けて集計すると、Judge が評価した応答に付いた分しか数えられず、人間bad率から漏れが出る。
- 1件ずつ中身を見るときだけ結び付ける。`evaluations` の trace_id から `llm_invocations` の message_id を引き、product_id＋message_id で `feedbacks` を引く。`feedbacks` の trace_id は使わない（R3）。

## 7. 入れないと決めたもの

| ケース | 理由 |
|---|---|
| 同じ trace_id で中身が違うもの（衝突） | R1 の前提で扱わない |
| event_type が文字列でない | 基盤に保存されたデータには入らない。SDK が決まった文字列を入れ、仮名化パイプラインと基盤の取り込みも、4種のどれでもなければ例外にする |
| UTF-8 として読めない行 | 基盤はイベントを JSON の文字列で渡し、UTF-8 で保存するので、出る場所が見当たらない。12月のファイルは自分たちで作る架空データだけ（C1） |
| 空行だけのケース | ファイル末尾の改行でふつうに起きるが、V5・V6 で一緒に確かめる（1節） |
| 再送の間に仮名化パイプラインの版や設定が変わった人間フィードバック | `pipeline` の中身が変わってハッシュも変わるので、同じ評価が2行になる。基盤でも同じように2件になるため、R2 のまま受け入れる。timestamp は同じなので、S4-F の付け直しとは見分けられる |
