# 2. ヘキサゴナル概要

[← 目次](README.md) ｜ 前: [1. 目的と範囲](01-purpose-and-scope.md) ｜ 次: [3. コアの純粋関数](03-core-functions.md)

> **この章で分かること**
>
> * コード全体が4つの層（アダプタ・ポート・main・コア）と、その外の組み立て役 cli にどう分かれているか（2-1〜2-3）
> * どの外部とどのポート・アダプタでつながっているか（2-4）
> * 4つの main（`ingest` / `daily` / `benchmark` / `purge`）が、ポートとコアをどの順で呼ぶか（2-5）
> * 新しい処理をどの層に置くかの決め方（2-6）、エラーの扱い（2-7）、本番への差し替え方（2-8）
>
> 構成を選んだ理由は [ADR 0001](../adr/0001-quality-monitor-architecture.md)、一つひとつの決定の経緯は [設計検討メモ](design-notes.md) にある。この章は「いまの形」だけを書く。

---

## 2-1. 1枚で見る

真上から見ると、4つの層が入れ子になっている。入れ子は **外部からの距離** を表す。外部（DB・LLM・通知先）とのやりとりはいちばん外のアダプタだけが行い、中心のコアには値だけが届く。入れ子は依存の向きではない（main は内側にいるがポートを使う）。依存の向きは 2-3 の図で見る。

![ヘキサゴナル構成を真上から見た図](images/hexagon-top-view.svg)

---

## 2-2. 4つの層と cli の役割

| 層 | 置き場所 | 役割 | 知っているもの | 知らないもの | テストのしかた |
|---|---|---|---|---|---|
| 🟠 **コア** | `core/` | 業務ルールの計算。スコア化・集計・検知・差分・レポートの中身 | 自分のデータ型だけ | DB・ファイル・LLM・現在時刻 | 値を入れて値を比べるだけ（偽物は要らない） |
| 🟢 **main（ユースケース）** | `usecases/`（D-19） | 処理の順番を決め、ポートとコアをつなぐ | ポート・コア | どのアダプタが渡されたか | モックアダプタを渡して流す |
| 🔵 **ポート** | `ports/` | 外部とのやりとりの約束ごと（`typing.Protocol`） | コアのデータ型 | 実装の中身 | （中身が無いのでテストしない） |
| ⚪ **アダプタ** | `adapters/mock/`（本番は `adapters/aws/` などを足す） | 約束ごとを実際のやりとりで実装する | ポート・外部の形式（SQL・ファイル形式・API） | main・コアの計算 | 実物（SQLite など）に対してテスト |
| 🟣 **cli（組み立て役）** | `cli/` | アダプタを作り、設定ファイルを読み、main に渡して呼ぶ | すべて | — | スモーク（`mock_smoke`） |

cli は六角形の外にいる「スイッチを押す人」。本番では Lambda の入口がこの役になる（2-8）。

---

## 2-3. 依存の向き

横から斜めに見ると、層は積み重なっていて、矢印（import）は必ず下を向く。下の層は上の層を知らないので、上の層（アダプタ・cli）を差し替えても下の層は変わらない。

![依存の向きを斜めから見た図](images/dependency-stack.svg)

守るルール（ADR 0001 の R1〜R5 に、その後の決定を足したもの）:

| # | ルール | 破ると何が困るか |
|---|---|---|
| R1 | コアは `ports/` も `adapters/` も import しない。現在時刻も引数で受け取る | コアのテストに偽物の DB や時計が要るようになる |
| R2 | main はポートとコアを知り、アダプタは知らない。アダプタは cli が作って引数で渡す | 本番へ移すとき main を書き直すことになる |
| R3 | main 1つ ＝ 本番の Lambda 1つ（Step Functions のステート1つ） | 本番の処理単位と合わず、分割し直しになる |
| R4 | 既存基盤のデータ（入出力テキスト）のポートは読み取り専用（`ContentStore`） | 既存基盤のデータを壊す・保持期間の責任が二重になる |
| R5 | Judge が変わったときの対応は、コードの分岐ではなく Config（YAML）で行う | Judge が決まるたびにコアを直すことになる |
| R6 | コア同士は純粋関数で、組み合わせるのも純粋関数か main。コアの関数がポートを呼ぶことはない | 「どこで I/O が起きるか」が追えなくなる |
| R7 | Judge 固有の出力形式を共通の形（QCごとのラベル＋理由）に直すのはアダプタの責務 | Judge が決まった（T1）ときにコアまで変更が及ぶ |

```mermaid
flowchart TB
    cli["🟣 cli/"]:::cli
    ad["⚪ adapters/"]:::ad
    ma["🟢 main（ユースケース）"]:::ma
    po{{"🔵 ports/"}}:::po
    co["🟠 core/"]:::co

    cli -->|作って渡す| ad
    cli -->|呼ぶ| ma
    cli -->|Config 検証・基準日の計算| co
    ad -->|実装する| po
    ma -->|使う| po
    ma -->|呼ぶ| co
    po -->|データ型だけ使う| co
    ad -.->|データ型と一部の純粋関数を使う<br/>（詰め替え先の型・冪等性キーなど）| co

    co -. "✖ import しない" .-> po
    co -. "✖ import しない" .-> ad
    ma -. "✖ import しない" .-> ad

    classDef cli fill:#ede9fe,stroke:#7c3aed,color:#1f2937
    classDef ad fill:#e8ecf1,stroke:#64748b,color:#1f2937
    classDef ma fill:#dcfce7,stroke:#16a34a,color:#1f2937
    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    linkStyle 8,9,10 stroke:#dc2626,stroke-dasharray:4 4,color:#dc2626
```

---

## 2-4. ポートとアダプタの対応

ポートとアダプタは必ず組になる。左は外部から **読むだけ** のポート、右は **書く・送る** ポート。DB 系は書いた後に読み返すので両向きで、右側に置く（daily が評価と人間評価を `FeedbackRepository` から読むのも右側）。main ごとの読み書きは下の表で見る。

```mermaid
flowchart LR
    subgraph EXT_IN["外部（入力側）"]
        x1[("本番ログ・人間評価<br/>Ingest が保存したもの")]
        x2[["Judge LLM"]]
        x3[("入出力テキスト<br/>S3・90日TTL")]
    end
    subgraph AD_IN["アダプタ（モック）"]
        a1["LocalFileEventSource"]
        a2["FixtureJudgeClient"]
        a3["SQLiteContentStore"]
    end
    subgraph P_IN["ポート（入力）"]
        p1{{"EventSource"}}
        p2{{"JudgeClient"}}
        p3{{"ContentStore"}}
    end
    M(("main"))
    subgraph P_OUT["ポート（出力）"]
        q1{{"IngestLedger"}}
        q2{{"EvaluationRepository"}}
        q3{{"FeedbackRepository"}}
        q4{{"BenchmarkRepository"}}
        q5{{"AlertRepository"}}
        q6{{"Notifier"}}
        q7{{"ReportWriter"}}
    end
    subgraph AD_OUT["アダプタ（モック）"]
        b1["SQLite*Repository<br/>SQLiteIngestLedger"]
        b2["ConsoleNotifier"]
        b3["MarkdownCsvReportWriter"]
    end
    subgraph EXT_OUT["外部（出力側）"]
        y1[("DynamoDB")]
        y2[["Slack"]]
        y3[["Managed Grafana"]]
    end

    x1 --> a1 --> p1 --> M
    x2 <--> a2 <--> p2 <--> M
    x3 --> a3 --> p3 --> M
    M <--> q1 & q2 & q3 & q4 & q5
    q1 & q2 & q3 & q4 & q5 <--> b1 <--> y1
    M --> q6 --> b2 --> y2
    M --> q7 --> b3 --> y3

    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef ad fill:#e8ecf1,stroke:#64748b,color:#1f2937
    classDef ma fill:#dcfce7,stroke:#16a34a,color:#1f2937
    class p1,p2,p3,q1,q2,q3,q4,q5,q6,q7 po
    class a1,a2,a3,b1,b2,b3 ad
    class M ma
```

ポートの一覧と、どの main が使うか（●）:

| ポート | 向き | ingest | daily | benchmark | purge | モック | 本番（差し替え先） | 保持 |
|---|---|:-:|:-:|:-:|:-:|---|---|---|
| `EventSource` | 読む | ● | | | | ローカルファイル | Ingest（既存基盤）が保存したイベント | 既存基盤 |
| `IngestLedger` | 読み書き | ● | | | | SQLite | DynamoDB 条件付き書き込み | 1年 |
| `EvaluationRepository` | 読み書き | ● 書く・評価の有無を確かめる（対応する評価が無い 👎 を数える: D-34） | | ● 読む（保存済みの生評価。両方の回帰: D-42） | ● | SQLite | DynamoDB | 1年 |
| `FeedbackRepository` | 読み書き | ● 書く | ● 読む | | ● | SQLite | DynamoDB | 1年 |
| `BenchmarkRepository` | 読み書き | ● テストセットに足す | ● 回帰結果を読む | ● | ● | SQLite | DynamoDB | 90日 |
| `AlertRepository` | 読み書き | | ● | | ● | SQLite | DynamoDB | 1年 |
| `ContentStore` | 読むだけ | | | ● 本文（`judge_change`） | | SQLite | S3（既存基盤・90日TTL） | 既存基盤 |
| `JudgeClient` | 送って受け取る | | | ● `judge_change` | | 合成の生評価を返す | Judge LLM（Step Functions 経由） | — |
| `Notifier` | 送る | | ● | | | 標準出力 | Slack | — |
| `ReportWriter` | 書く | | ● | | | Markdown・CSV | Managed Grafana のデータソース | — |

評価と人間評価の結合は `FeedbackRepository` の中で行い（`list_evaluations_with_feedback`。3章 F5）、daily は結合済みの評価を読む。本番で評価と人間評価の保存先が分かれる場合の形は U25 で決める。

プロトタイプでは Judge を推論しない（Judge 生評価は合成データとして `EventSource` から入る）。`JudgeClient` を使うのは `judge_change` の経路確認だけ。

---

## 2-5. main ごとの流れ

4つの main の全体像。🟢 main が 🔵 ポートと 🟠 コアを交互に呼ぶ。

```mermaid
flowchart LR
    subgraph ingest["🟢 ingest（1件ずつ・取り込み時にスコア確定）"]
        direction LR
        i1{{"EventSource"}} --> i3{{"IngestLedger"}} --> i2["プロダクト用 Config"] --> i4["1件スコア化"] --> i5{{"Evaluation / Benchmark<br/>/ Feedback Repository"}}
    end
    subgraph daily["🟢 daily（日次・プロダクトごと）"]
        direction LR
        d1{{"FeedbackRepository<br/>14日分"}} --> d2["日次単位集計"] --> d3["劣化検知"] --> d4{{"Alert / Benchmark<br/>Repository"}} --> d5["レポート生成"] --> d6{{"Notifier<br/>ReportWriter"}}
    end
    subgraph bench["🟢 benchmark（Config・Judge を変えたとき）"]
        direction LR
        b1{{"BenchmarkRepository<br/>テストセット"}} --> b2{{"Evaluation Repository<br/>または Content Store＋Judge"}} --> b3["1件スコア化"] --> b4["ベンチマーク検証"] --> b5{{"BenchmarkRepository<br/>回帰結果"}}
    end
    subgraph purge["🟢 purge（保持期間の削除）"]
        direction LR
        u1["削除の基準日"] --> u2{{"各 Repository<br/>purge_before"}}
    end

    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    class i1,i3,i5,d1,d4,d6,b1,b2,b5,u2 po
    class i2,i4,d2,d3,d5,b3,b4,u1 co
```

以下のシーケンス図では、🟠 オレンジの帯がコア（純粋関数）の呼び出し。帯の中では I/O が起きない。

### ① ingest: 取り込み・スコア化

```mermaid
sequenceDiagram
    autonumber
    participant CLI as 🟣 cli ingest
    participant M as 🟢 main ingest
    participant ES as 🔵 EventSource
    participant L as 🔵 IngestLedger
    participant C as 🟠 core
    participant ER as 🔵 EvaluationRepository
    participant BR as 🔵 BenchmarkRepository
    participant FR as 🔵 FeedbackRepository

    CLI->>M: アダプタ一式・Config・現在時刻を渡す
    M->>ES: read()
    ES-->>M: 詰め替え済みのイベント（冪等性キー付き。Judge 生評価は RawJudgeResult: R7）
    loop 1件ずつ
        M->>L: is_ingested(key)
        alt 取り込み済み
            L-->>M: true → 捨てる
        else 評価イベント
            rect rgb(255, 237, 213)
                M->>C: プロダクト用の Config を合わせる（既定値＋上書き）
                M->>C: 1件スコア化（変換ステップ → 総合品質スコア化）
                C-->>M: ScoredJudgement または ScoringError
            end
            alt ScoringError
                M->>M: 種類ごとに数える（保存せず、台帳にも記録しない）
            else ScoredJudgement
                M->>ER: save(評価)
                M->>BR: save_pool_entry(基準スコア)
                M->>L: mark_ingested(key)
            end
        else 人間評価
            M->>FR: save(人間評価)
            M->>L: mark_ingested(key)
        end
    end
    M-->>CLI: まとめ（成功・重複・エラーの件数）
```

### ② daily: 日次集計・劣化検知・レポート

```mermaid
sequenceDiagram
    autonumber
    participant CLI as 🟣 cli daily
    participant M as 🟢 main daily
    participant FR as 🔵 FeedbackRepository
    participant C as 🟠 core
    participant BR as 🔵 BenchmarkRepository
    participant AR as 🔵 AlertRepository
    participant N as 🔵 Notifier
    participant RW as 🔵 ReportWriter

    CLI->>M: 基準日（JST の昨日）を渡す
    M->>FR: list_evaluations_with_feedback(14日分)
    FR-->>M: 評価＋人間評価
    loop データに含まれる product_id ごと
        rect rgb(255, 237, 213)
            M->>C: 日次単位集計
            C-->>M: [A] 昨日 [B] 7日 [C] 一昨日まで7日 [D] 前週7日
            M->>C: 劣化検知（基準①〜④）
            C-->>M: 基準ごとの 発火 / 発火しない / スキップ ＋ アラート
        end
        M->>AR: append_run(run_id, 基準日, product, アラート, 閾値)
        M->>AR: list_by_date_range(直近14日)
        M->>BR: list_run_results(直近90日)
        rect rgb(255, 237, 213)
            M->>C: レポート生成（推移表・thumbs_down 一覧・回帰結果）
            C-->>M: Report
        end
        M->>RW: write(Report)（先に書き出す。D-35）
        opt いずれかの基準が発火
            M->>N: notify(アラート)（書き出しの後。再実行で二重に届かない）
        end
    end
```

アラートの保存を先にするのは、レポートの日別推移に「その日に発火したアラート」を並べるため（[設計検討メモ D-15・D-18](design-notes.md#d-15-原因の切り分けのためのレポートの中身)）。

### ③ benchmark: ベンチマーク回帰

```mermaid
sequenceDiagram
    autonumber
    participant CLI as 🟣 cli benchmark
    participant M as 🟢 main benchmark
    participant BR as 🔵 BenchmarkRepository
    participant ER as 🔵 EvaluationRepository
    participant CS as 🔵 ContentStore
    participant J as 🔵 JudgeClient（架空）
    participant C as 🟠 core

    CLI->>M: 種類（kind）・新 Config または新 Judge（judge_change は従来と最新の Config: D-95）
    M->>BR: sample_pool(件数, since, trace_ids)
    BR-->>M: テストセット（基準スコア）
    loop テストセットの1件ずつ
        M->>ER: get(trace_id)
        ER-->>M: 保存済みの Judge 生評価
        alt config_change（回帰の本体）
            M->>M: 保存済みの生評価をそのまま使う
        else judge_change（経路の確認だけ）
            M->>CS: get(trace_id)
            CS-->>M: 本文（TTL 切れならスキップ）
            M->>J: evaluate(本文)
            J-->>M: 合成の生評価
        end
        rect rgb(255, 237, 213)
            M->>C: 1件スコア化（新 Config。judge_change は最新の Config）
            opt judge_change
                M->>C: 保存済みの生評価を従来の Config でスコア化し直す（基準スコア。D-42・D-95）
            end
            M->>C: ベンチマーク検証（基準スコアとの差分）
            C-->>M: BenchmarkRunResult（差分 ≤ −0.3 ならデグレ）
        end
        M->>BR: save_run_result()
    end
    Note over M,BR: 新スコアは集計用DB・テストセットには書かない
```

### ④ purge: 保持期間の削除

```mermaid
flowchart LR
    now["🟣 cli: 今日の日付"] --> m["🟢 main purge"]
    m --> f["🟠 削除の基準日を計算"]
    f -.->|基準日| m
    m -->|366日前| e{{"EvaluationRepository"}} & fb{{"FeedbackRepository"}} & a{{"AlertRepository"}} & l{{"IngestLedger"}}
    m -->|90日前| b{{"BenchmarkRepository"}}
    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    classDef ma fill:#dcfce7,stroke:#16a34a,color:#1f2937
    class e,fb,a,b,l po
    class f co
    class m ma
```

---

## 2-6. どこに置くかの決め方

新しい処理を書くときは、この順に問う。

```mermaid
flowchart TD
    s(["新しい処理を書く"]) --> q1{"外部の形式<br/>（SQL・API・ファイル形式・<br/>Judge の出力形式）を<br/>知る必要がある？"}
    q1 -->|はい| AD["⚪ アダプタ<br/>adapters/"]
    q1 -->|いいえ| q2{"外部とのやりとり<br/>（ポート）を呼ぶ？"}
    q2 -->|はい| q3{"アダプタを作る・<br/>設定ファイルを読む？"}
    q3 -->|はい| CL["🟣 cli/"]
    q3 -->|いいえ| MA["🟢 main<br/>（ユースケース）"]
    q2 -->|いいえ| CO["🟠 コア core/<br/>値を受け取り値を返す"]
    AD -.->|新しい種類のやりとりなら| PO{{"🔵 ports/ に<br/>Protocol を足す"}}

    classDef cli fill:#ede9fe,stroke:#7c3aed,color:#1f2937
    classDef ad fill:#e8ecf1,stroke:#64748b,color:#1f2937
    classDef ma fill:#dcfce7,stroke:#16a34a,color:#1f2937
    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    class CL cli
    class AD ad
    class MA ma
    class PO po
    class CO co
```

迷いやすかったものの置き場所:

| 処理 | 置き場所 | 理由 |
|---|---|---|
| 変換ステップ（正規化・算出対象・重み） | 🟠 コア `core/conversion.py` | 名前は「変換アダプタ」だが、Config で決まる業務ルール。ヘキサゴナルのアダプタではない |
| Judge 固有の出力を共通の形に直す（`parse_judge_result`） | ⚪ アダプタ | Judge の形式を知っている。T1 で Judge が決まると形が変わる（R7） |
| 1件スコア化（変換ステップ → 総合品質スコア化） | 🟠 コア | 純粋関数を順に呼ぶだけで I/O が無い |
| 回帰処理（テストセットを読んで再スコア化して保存） | 🟢 main | リポジトリと Judge を呼ぶ |
| 冪等性キーの作成 | 🟠 コア | 文字列を作るだけ。台帳への問い合わせは main |
| Config YAML の読み込み | 🟣 cli | ファイルを読む。中身の検証（Config 検証関数）はコア |
| 現在時刻・基準日 | 🟣 cli が決めて渡す | コアと main を時刻に依存させない（R1） |
| プロダクトの一覧 | 🟢 main がデータから拾う | 設定に持たない（D-14） |

---

## 2-7. エラーの扱い

「コアの計算結果としての失敗」は値で返し、「外部との通信の失敗」は例外にする。

```mermaid
flowchart LR
    subgraph core["🟠 コア: 値で返す"]
        f["1件スコア化"] -->|成功| ok["ScoreResult"]
        f -->|失敗| ng["ScoringError<br/>FORMAT_MISMATCH / UNKNOWN_QC /<br/>MISSING_QC / UNKNOWN_LABEL /<br/>NO_ELIGIBLE_QC"]
    end
    subgraph port["🔵 ポート: 例外を投げる"]
        j["JudgeClient.evaluate"] -->|通信失敗| ex["JudgeUnavailableError"]
    end
    ok --> s1["🟢 main: 保存して次の件へ"]
    ng --> s2["🟢 main: 種類ごとに数え、保存せず次の件へ"]
    ex --> s3["🟢 main: 捕まえて、その件をスキップ"]

    classDef co fill:#ffedd5,stroke:#ea580c,color:#1f2937
    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    classDef ma fill:#dcfce7,stroke:#16a34a,color:#1f2937
    class f,ok,ng co
    class j,ex po
    class s1,s2,s3 ma
```

* 取り込みも回帰も「何百件かをまとめて処理し、ダメな1件は記録して残りは続ける」。値で返せば main に try / except が散らばらず、テストでも「この入力ならこのエラー」を値で比べられる。
* 取り込みで読めなかったイベントも、同じ考え方で `EventSource` が `RejectedEvent` として値で返す（`rejected()`。3章 D-28）。
* エラーの種類と起きる段階は [設計検討メモ D-10](design-notes.md#d-10-スコア算出のエラーを-result-型で返す)。

---

## 2-8. モックから本番への差し替え

プロトタイプの範囲では、main とポートはそのまま。変わるのは「誰が main を呼ぶか」と「どのアダプタを渡すか」だけ。ただし本番の ingest は本文を読んで Judge を呼ぶ必要があるので、main とポートの形は本番設計で扱う。

```mermaid
flowchart TB
    subgraph now["いま（ローカル）"]
        c1["🟣 cli ingest / daily /<br/>benchmark / purge"]
    end
    subgraph later["本番（AWS）"]
        c2["Lambda の入口<br/>（Step Functions のステート1つ）"]
    end
    U["🟢 main（ユースケース）<br/>変えない"]
    P{{"🔵 ポート<br/>変えない"}}
    m["⚪ モックアダプタ<br/>SQLite・ファイル・標準出力・<br/>FixtureJudgeClient"]
    r["⚪ 本番アダプタ<br/>DynamoDB・S3・Slack・<br/>Grafana・Judge LLM"]

    c1 --> U
    c2 --> U
    U --> P
    P -. いま .-> m
    P -. 本番 .-> r

    classDef cli fill:#ede9fe,stroke:#7c3aed,color:#1f2937
    classDef ad fill:#e8ecf1,stroke:#64748b,color:#1f2937
    classDef ma fill:#dcfce7,stroke:#16a34a,color:#1f2937
    classDef po fill:#dbeafe,stroke:#2563eb,color:#1f2937
    class c1,c2 cli
    class m,r ad
    class U ma
    class P po
```

| main | 本番の処理単位（R3） | 起動のきっかけ |
|---|---|---|
| ingest | Lambda 1つ | Ingest（既存基盤）がイベントを保存したとき |
| daily | Lambda 1つ | 毎日（EventBridge Scheduler） |
| benchmark | Lambda 1つ | Config・Judge を変えるとき（手動） |
| purge | Lambda 1つ | 毎日 |

起動のきっかけは本番設計の範囲で、プロトタイプでは決めない（参考として書いている）。

---

## 2-9. いまのコードとの差分

ポートとモックアダプタはそろっている。コアの計算と main はこれから作る。

```mermaid
flowchart LR
    subgraph done["✅ できている"]
        d1["ports/ 10個"]
        d2["adapters/mock/ 一式"]
        d3["core/models.py<br/>idempotency.py<br/>timeutil.py"]
        d4["schema.sql・テスト"]
    end
    subgraph todo["⬜ これから"]
        t1["core/conversion.py<br/>scoring.py"]
        t2["core/aggregation.py<br/>detection.py"]
        t3["core/benchmark.py<br/>calibration.py<br/>report.py"]
        t4["usecases/<br/>ingest・daily・benchmark・purge"]
        t5["cli/ の4コマンド"]
    end
    subgraph move["🔁 置き場所を直す"]
        m1["core/judge_result.py の<br/>parse_judge_result → アダプタ側（R7）"]
        m2["cli/mock_smoke.py の直書きの流れ<br/>→ main に移す"]
    end
```

| 項目 | いま | 目指す形 |
|---|---|---|
| main の置き場所 | `cli/mock_smoke.py` の中に流れを直書き | `usecases/` に4つの main（`ingest.py` / `daily.py` / `benchmark.py` / `purge.py`）を置き、cli から呼ぶ（[設計検討メモ D-19](design-notes.md#6-6-2026-11-27-に決めたこと)） |
| `parse_judge_result` | `core/judge_result.py`（コア） | アダプタ側（`EventSource` の実装の中）へ移す |
| 変換ステップ〜レポート生成 | 未実装 | `core/` の各ファイル（要件定義 前準備①） |

---

## 2-10. 用語

| 用語 | この設計での意味 |
|---|---|
| ポート | 外部とのやりとりの約束ごと。`typing.Protocol` で書き、中身を持たない |
| アダプタ | ポートの実装。モック（SQLite など）と本番（DynamoDB など）を差し替える |
| main（ユースケース） | 処理の手順。ポートとコアを呼ぶ唯一の場所。cli と本番の Lambda の両方から呼ばれる |
| コア | 純粋関数とデータ型。同じ入力なら必ず同じ出力で、I/O を持たない |
| 変換ステップ | モデル図の「変換アダプタ」Step1〜3。コアの純粋関数。ヘキサゴナルのアダプタと混同しないよう、コードでは「アダプタ」と呼ばない |
| 純粋関数 | 引数だけから戻り値が決まり、外部に何も書かない関数。現在時刻も引数で受け取る |
