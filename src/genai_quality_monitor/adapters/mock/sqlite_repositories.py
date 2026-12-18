"""DynamoDB / S3 の代わりに SQLite を使うリポジトリ群（モック）。

1つの SQLite ファイルに全テーブルを置くが、Repository は持ち主・層ごとに分けている。
- 本システムが持つ: IngestLedger / Evaluation / Feedback / Benchmark
- 既存基盤が持つ（読むだけ）: ContentStore。モック用に seed() だけ用意している
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Sequence

from ...core.models import (
    BenchmarkKind,
    BenchmarkPoolEntry,
    BenchmarkRunResult,
    ContentRecord,
    EvaluationRecord,
    EvaluationWithFeedback,
    FeedbackRecord,
)
from ...core.timeutil import parse_utc, target_date_jst, to_utc_iso

MEMORY = ":memory:"


def connect(path: str | Path = MEMORY) -> sqlite3.Connection:
    """SQLite に接続し、スキーマを作成した Connection を返す。何度呼んでも安全。"""
    if path != MEMORY:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    ddl = resources.files(__package__).joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(ddl)
    return conn


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _date(value: str) -> date:
    return date.fromisoformat(value)


def _insert_if_absent(conn: sqlite3.Connection, sql: str, params: Iterable[Any]) -> bool:
    """一意制約に当たったら挿入せず False。CHECK 違反などは例外のまま上げる。"""
    with conn:
        cur = conn.execute(sql + " ON CONFLICT DO NOTHING", tuple(params))
    return cur.rowcount == 1


def _purge_before(conn: sqlite3.Connection, table: str, cutoff: date) -> int:
    with conn:
        cur = conn.execute(f"DELETE FROM {table} WHERE target_date_jst < ?", (cutoff.isoformat(),))
    return cur.rowcount


class SQLiteIngestLedger:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def mark_ingested(self, idempotency_key: str, event_type: str) -> bool:
        return _insert_if_absent(
            self._conn,
            "INSERT INTO ingested_events (idempotency_key, event_type) VALUES (?, ?)",
            (idempotency_key, event_type),
        )

    def is_ingested(self, idempotency_key: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM ingested_events WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        return row is not None


_EVAL_COLUMNS = (
    "trace_id, message_id, product_id, idempotency_key, evaluated_at_utc, target_date_jst, "
    "adjusted_score, flat_score, hard_gate_triggered, adjusted_score_unclamped, flat_score_unclamped, "
    "qc_raw_labels, qc_scores, qc_reasons, "
    "qc_eligible, config_version, judge_model_id, judge_prompt_version, model_id, prompt_version"
)


def _row_to_evaluation(row: sqlite3.Row) -> EvaluationRecord:
    return EvaluationRecord(
        trace_id=row["trace_id"],
        message_id=row["message_id"],
        product_id=row["product_id"],
        idempotency_key=row["idempotency_key"],
        evaluated_at_utc=parse_utc(row["evaluated_at_utc"]),
        target_date_jst=_date(row["target_date_jst"]),
        adjusted_score=row["adjusted_score"],
        flat_score=row["flat_score"],
        hard_gate_triggered=bool(row["hard_gate_triggered"]),
        adjusted_score_unclamped=row["adjusted_score_unclamped"],
        flat_score_unclamped=row["flat_score_unclamped"],
        qc_raw_labels=json.loads(row["qc_raw_labels"]),
        qc_scores=json.loads(row["qc_scores"]),
        qc_reasons=json.loads(row["qc_reasons"]),
        qc_eligible=json.loads(row["qc_eligible"]),
        config_version=row["config_version"],
        judge_model_id=row["judge_model_id"],
        judge_prompt_version=row["judge_prompt_version"],
        model_id=row["model_id"],
        prompt_version=row["prompt_version"],
    )


def _date_range_query(
    table: str, columns: str, start: date, end: date, product_id: str | None, order: str
) -> tuple[str, list[Any]]:
    sql = f"SELECT {columns} FROM {table} WHERE target_date_jst BETWEEN ? AND ?"
    params: list[Any] = [start.isoformat(), end.isoformat()]
    if product_id is not None:
        sql += " AND product_id = ?"
        params.append(product_id)
    return sql + f" ORDER BY {order}", params


class SQLiteEvaluationRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save(self, record: EvaluationRecord) -> bool:
        return _insert_if_absent(
            self._conn,
            f"INSERT INTO evaluations ({_EVAL_COLUMNS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.trace_id,
                record.message_id,
                record.product_id,
                record.idempotency_key,
                to_utc_iso(record.evaluated_at_utc),
                record.target_date_jst.isoformat(),
                record.adjusted_score,
                record.flat_score,
                int(record.hard_gate_triggered),
                record.adjusted_score_unclamped,
                record.flat_score_unclamped,
                _dumps(dict(record.qc_raw_labels)),
                _dumps(dict(record.qc_scores)),
                _dumps(dict(record.qc_reasons)),
                _dumps(dict(record.qc_eligible)),
                record.config_version,
                record.judge_model_id,
                record.judge_prompt_version,
                record.model_id,
                record.prompt_version,
            ),
        )

    def get(self, trace_id: str) -> EvaluationRecord | None:
        row = self._conn.execute(
            f"SELECT {_EVAL_COLUMNS} FROM evaluations WHERE trace_id = ?", (trace_id,)
        ).fetchone()
        return _row_to_evaluation(row) if row else None

    def exists_for_message(self, product_id: str, message_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM evaluations WHERE product_id = ? AND message_id = ? LIMIT 1", (product_id, message_id)
        ).fetchone()
        return row is not None

    def list_by_date_range(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[EvaluationRecord]:
        sql, params = _date_range_query(
            "evaluations", _EVAL_COLUMNS, start, end, product_id,
            "target_date_jst, evaluated_at_utc, trace_id",
        )
        return [_row_to_evaluation(r) for r in self._conn.execute(sql, params)]

    def purge_before(self, cutoff: date) -> int:
        return _purge_before(self._conn, "evaluations", cutoff)


_FB_COLUMNS = (
    "idempotency_key, product_id, message_id, trace_id, rating, comment, category, "
    "timestamp_utc, target_date_jst"
)


def _row_to_feedback(row: sqlite3.Row) -> FeedbackRecord:
    return FeedbackRecord(
        idempotency_key=row["idempotency_key"],
        product_id=row["product_id"],
        message_id=row["message_id"],
        trace_id=row["trace_id"],
        rating=row["rating"],
        comment=row["comment"],
        category=row["category"],
        timestamp_utc=parse_utc(row["timestamp_utc"]),
        target_date_jst=_date(row["target_date_jst"]),
    )


class SQLiteFeedbackRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save(self, record: FeedbackRecord) -> bool:
        return _insert_if_absent(
            self._conn,
            f"INSERT INTO feedbacks ({_FB_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.idempotency_key,
                record.product_id,
                record.message_id,
                record.trace_id,
                record.rating,
                record.comment,
                record.category,
                to_utc_iso(record.timestamp_utc),
                record.target_date_jst.isoformat(),
            ),
        )

    def list_by_date_range(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[FeedbackRecord]:
        sql, params = _date_range_query(
            "feedbacks", _FB_COLUMNS, start, end, product_id, "timestamp_utc, id"
        )
        return [_row_to_feedback(r) for r in self._conn.execute(sql, params)]

    def list_evaluations_with_feedback(
        self, start: date, end: date, product_id: str | None = None
    ) -> Sequence[EvaluationWithFeedback]:
        evaluations = SQLiteEvaluationRepository(self._conn).list_by_date_range(
            start, end, product_id
        )
        if not evaluations:
            return []
        # 期間内の評価に紐づくフィードバックを一括取得する（フィードバック日は問わない）
        product_filter = " AND e.product_id = ?" if product_id is not None else ""
        fb_sql = (
            f"SELECT {_FB_COLUMNS} FROM feedbacks f WHERE EXISTS ("
            "SELECT 1 FROM evaluations e "
            "WHERE e.product_id = f.product_id AND e.message_id = f.message_id "
            f"AND e.target_date_jst BETWEEN ? AND ?{product_filter}"
            ") ORDER BY f.timestamp_utc, f.id"
        )
        params: list[Any] = [start.isoformat(), end.isoformat()]
        if product_id is not None:
            params.append(product_id)
        grouped: dict[tuple[str, str], list[FeedbackRecord]] = defaultdict(list)
        for row in self._conn.execute(fb_sql, params):
            fb = _row_to_feedback(row)
            grouped[(fb.product_id, fb.message_id)].append(fb)
        return [
            EvaluationWithFeedback(
                evaluation=ev,
                feedbacks=tuple(grouped.get((ev.product_id, ev.message_id), ()))
                if ev.message_id is not None
                else (),
            )
            for ev in evaluations
        ]

    def purge_before(self, cutoff: date) -> int:
        return _purge_before(self._conn, "feedbacks", cutoff)


_POOL_COLUMNS = (
    "trace_id, message_id, product_id, model_id, prompt_version, "
    "base_adjusted_score, base_flat_score, base_qc_scores, config_version, stored_at_utc, "
    "target_date_jst"
)


def _row_to_pool_entry(row: sqlite3.Row) -> BenchmarkPoolEntry:
    return BenchmarkPoolEntry(
        trace_id=row["trace_id"],
        message_id=row["message_id"],
        product_id=row["product_id"],
        model_id=row["model_id"],
        prompt_version=row["prompt_version"],
        base_adjusted_score=row["base_adjusted_score"],
        base_flat_score=row["base_flat_score"],
        base_qc_scores=json.loads(row["base_qc_scores"]),
        config_version=row["config_version"],
        stored_at_utc=parse_utc(row["stored_at_utc"]),
        target_date_jst=_date(row["target_date_jst"]),
    )


_RUN_COLUMNS = (
    "run_id, trace_id, product_id, kind, executed_at_utc, base_adjusted_score, "
    "new_adjusted_score, base_flat_score, new_flat_score, diff, flat_diff, "
    "base_config_version, new_config_version, new_judge_model_id, new_judge_prompt_version"
)


class SQLiteBenchmarkRepository:
    """基準スコアのプール（90日保持）と回帰結果。本文は ContentStore から読む。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save_pool_entry(self, entry: BenchmarkPoolEntry) -> bool:
        return _insert_if_absent(
            self._conn,
            f"INSERT INTO benchmark_pool ({_POOL_COLUMNS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry.trace_id,
                entry.message_id,
                entry.product_id,
                entry.model_id,
                entry.prompt_version,
                entry.base_adjusted_score,
                entry.base_flat_score,
                _dumps(dict(entry.base_qc_scores)),
                entry.config_version,
                to_utc_iso(entry.stored_at_utc),
                entry.target_date_jst.isoformat(),
            ),
        )

    def sample_pool(
        self,
        limit: int,
        product_id: str | None = None,
        since: date | None = None,
    ) -> Sequence[BenchmarkPoolEntry]:
        if limit < 0:
            raise ValueError("limit は 0 以上")
        sql = f"SELECT {_POOL_COLUMNS} FROM benchmark_pool WHERE 1 = 1"
        params: list[Any] = []
        if product_id is not None:
            sql += " AND product_id = ?"
            params.append(product_id)
        if since is not None:
            sql += " AND target_date_jst >= ?"
            params.append(since.isoformat())
        sql += " ORDER BY target_date_jst DESC, trace_id LIMIT ?"
        params.append(limit)
        return [_row_to_pool_entry(r) for r in self._conn.execute(sql, params)]

    def purge_before(self, cutoff: date) -> int:
        return _purge_before(self._conn, "benchmark_pool", cutoff)

    def save_run_result(self, result: BenchmarkRunResult) -> None:
        with self._conn:
            self._conn.execute(
                f"INSERT OR REPLACE INTO benchmark_runs ({_RUN_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    result.run_id,
                    result.trace_id,
                    result.product_id,
                    result.kind.value,
                    to_utc_iso(result.executed_at_utc),
                    result.base_adjusted_score,
                    result.new_adjusted_score,
                    result.base_flat_score,
                    result.new_flat_score,
                    result.diff,
                    result.flat_diff,
                    result.base_config_version,
                    result.new_config_version,
                    result.new_judge_model_id,
                    result.new_judge_prompt_version,
                ),
            )

    def list_run_results(self, run_id: str) -> Sequence[BenchmarkRunResult]:
        rows = self._conn.execute(
            f"SELECT {_RUN_COLUMNS} FROM benchmark_runs WHERE run_id = ? ORDER BY trace_id",
            (run_id,),
        )
        return [_row_to_run_result(r) for r in rows]

    def list_run_results_between(self, first: date, last: date, product_id: str) -> Sequence[BenchmarkRunResult]:
        # 日付は実行日時の JST の日付で比べる。文字列の UTC 時刻のまま比べると、
        # JST の日付の境目（UTC 15:00）と小数秒の書き方で取り違えるので、正確な判定は読んでから行う。
        # ただし履歴全体を読まないよう、SQL では余白つきの下限で先に絞る。JST の first は
        # UTC の前日 15:00 に始まるので、UTC の日付が前日以降の行だけ読めば取りこぼさない。
        # 下限は日付だけの文字列（"YYYY-MM-DD"）なので、小数秒の有無に関わらず正しく比べられる
        lower_utc = (first - timedelta(days=1)).isoformat()
        rows = self._conn.execute(
            f"SELECT {_RUN_COLUMNS} FROM benchmark_runs WHERE product_id = ? AND executed_at_utc >= ?",
            (product_id, lower_utc),
        )
        runs = [_row_to_run_result(r) for r in rows]
        return sorted(
            (r for r in runs if first <= target_date_jst(r.executed_at_utc) <= last),
            key=lambda r: (r.executed_at_utc, r.trace_id),
        )


def _row_to_run_result(r: sqlite3.Row) -> BenchmarkRunResult:
    return BenchmarkRunResult(
        run_id=r["run_id"],
        trace_id=r["trace_id"],
        product_id=r["product_id"],
        kind=BenchmarkKind(r["kind"]),
        executed_at_utc=parse_utc(r["executed_at_utc"]),
        base_adjusted_score=r["base_adjusted_score"],
        new_adjusted_score=r["new_adjusted_score"],
        base_flat_score=r["base_flat_score"],
        new_flat_score=r["new_flat_score"],
        diff=r["diff"],
        flat_diff=r["flat_diff"],
        base_config_version=r["base_config_version"],
        new_config_version=r["new_config_version"],
        new_judge_model_id=r["new_judge_model_id"],
        new_judge_prompt_version=r["new_judge_prompt_version"],
    )


_CONTENT_COLUMNS = (
    "trace_id, product_id, message_id, model_id, prompt_version, input_text, output_text, "
    "is_truncated, timestamp_utc, target_date_jst"
)


class SQLiteContentStore:
    """既存基盤の S3（仮名化済み入出力・90日TTL）のモック。

    Port としては get() だけ（読み取り専用）。seed() / expire_before() は、
    モックで既存基盤の Ingest と TTL 削除の振る舞いを再現するためのもの。
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, trace_id: str) -> ContentRecord | None:
        return self._to_record(self._conn.execute(
            f"SELECT {_CONTENT_COLUMNS} FROM contents WHERE trace_id = ?", (trace_id,)
        ).fetchone())

    def find_by_message(self, product_id: str, message_id: str) -> ContentRecord | None:
        rows = self._conn.execute(
            f"SELECT {_CONTENT_COLUMNS} FROM contents WHERE product_id = ? AND message_id = ?",
            (product_id, message_id),
        ).fetchall()
        # 文字列の並びでは小数秒の有無で前後が逆になる（"…00.5Z" < "…00Z"）ので、日時に直して比べる
        records = [self._to_record(r) for r in rows]
        return min(records, key=lambda c: (c.timestamp_utc, c.trace_id), default=None)

    @staticmethod
    def _to_record(r: sqlite3.Row | None) -> ContentRecord | None:
        if r is None:
            return None
        return ContentRecord(
            trace_id=r["trace_id"],
            product_id=r["product_id"],
            message_id=r["message_id"],
            model_id=r["model_id"],
            prompt_version=r["prompt_version"],
            input_text=r["input_text"],
            output_text=r["output_text"],
            is_truncated=bool(r["is_truncated"]),
            timestamp_utc=parse_utc(r["timestamp_utc"]),
            target_date_jst=_date(r["target_date_jst"]),
        )

    def seed(self, record: ContentRecord) -> bool:
        return _insert_if_absent(
            self._conn,
            f"INSERT INTO contents ({_CONTENT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.trace_id,
                record.product_id,
                record.message_id,
                record.model_id,
                record.prompt_version,
                record.input_text,
                record.output_text,
                int(record.is_truncated),
                to_utc_iso(record.timestamp_utc),
                record.target_date_jst.isoformat(),
            ),
        )

    def expire_before(self, cutoff: date) -> int:
        return _purge_before(self._conn, "contents", cutoff)
