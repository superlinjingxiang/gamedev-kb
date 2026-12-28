"""Read-only queries over the materialized table database."""

from __future__ import annotations

import contextlib
import json
import pathlib
import re
import sqlite3
from collections.abc import Iterator
from typing import Any

__all__ = ["TableStore", "TableStoreUnavailable"]

_COND_RE = re.compile(r"^\s*([^=~!<>]+?)\s*(!=|>=|<=|=|~|>|<)\s*(.*?)\s*$")


class TableStoreUnavailable(RuntimeError):
    """Raised when the table database has not been built or cannot be opened."""


def _num(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def _match(data: dict[str, str], cond: tuple[str, str, str]) -> bool:
    column, op, expected = cond
    actual = data.get(column)
    if actual is None:
        lowered = {k.lower(): v for k, v in data.items()}
        actual = lowered.get(column.lower())
    if actual is None:
        return False
    if op == "~":
        return expected.lower() in actual.lower()
    if op == "=":
        return actual == expected
    if op == "!=":
        return actual != expected
    a, b = _num(actual), _num(expected)
    if a is None or b is None:
        return False
    return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


def parse_where(expr: str) -> list[tuple[str, str, str]]:
    """Parse ``Field~text; Other>=3`` into conditions (all must hold)."""
    conds: list[tuple[str, str, str]] = []
    for part in re.split(r"\s*(?:;|&&|\band\b)\s*", expr.strip()):
        if not part:
            continue
        match = _COND_RE.match(part)
        if not match:
            raise ValueError(f"cannot parse condition {part!r}; use Field=value, Field~text, Field>n")
        conds.append((match.group(1).strip(), match.group(2), match.group(3)))
    return conds


class TableStore:
    """Read-only access to ``tables.sqlite`` (opened with ``mode=ro`` and ``query_only``)."""

    def __init__(self, db_path: pathlib.Path | None) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        if self.db_path is None or not self.db_path.is_file():
            raise TableStoreUnavailable("table database not built; run `gdkb tables build`")
        try:
            conn = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
            conn.execute("PRAGMA query_only = ON")
        except sqlite3.Error as exc:  # pragma: no cover - environment specific
            raise TableStoreUnavailable(str(exc)) from exc
        conn.row_factory = sqlite3.Row
        return conn

    @contextlib.contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        """Open a read-only connection and always close it (``with sqlite3.connect`` does not)."""
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @property
    def available(self) -> bool:
        return self.db_path is not None and self.db_path.is_file()

    def meta(self) -> dict[str, str]:
        with self._open() as conn:
            return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}

    def resolve_table(self, conn: sqlite3.Connection, name: str) -> str | None:
        row = conn.execute("SELECT table_id FROM tables WHERE table_id = ? COLLATE NOCASE", (name,)).fetchone()
        if row:
            return str(row["table_id"])
        row = conn.execute("SELECT table_id FROM tables WHERE title = ?", (name,)).fetchone()
        return str(row["table_id"]) if row else None

    def list_tables(self, keyword: str = "", limit: int = 200) -> list[dict[str, Any]]:
        with self._open() as conn:
            rows = conn.execute(
                "SELECT table_id, title, grp, kind, primary_key, total_rows, file FROM tables ORDER BY table_id"
            ).fetchall()
        kw = keyword.lower()
        out = [dict(r) for r in rows if not kw or kw in r["table_id"].lower() or kw in (r["title"] or "").lower()]
        return out[:limit]

    def describe(self, table: str) -> dict[str, Any]:
        with self._open() as conn:
            tid = self.resolve_table(conn, table)
            if tid is None:
                return {"error": "table_not_found", "table": table, "suggestions": [t["table_id"] for t in self.list_tables(table, 10)]}
            row = conn.execute("SELECT * FROM tables WHERE table_id = ?", (tid,)).fetchone()
        info = dict(row)
        info["columns"] = json.loads(info.pop("columns_json"))
        info["layers"] = json.loads(info.pop("layers_json"))
        return info

    def _rows(self, conn: sqlite3.Connection, sql: str, args: tuple[Any, ...], columns: list[str]) -> list[dict[str, Any]]:
        out = []
        for r in conn.execute(sql, args):
            data = json.loads(r["row_json"])
            if columns:
                data = {c: data.get(c, "") for c in columns}
            out.append({"table": r["table_id"], "pk": r["pk"], "file": r["file"], "row": r["row_num"], "data": data})
        return out

    def get(self, table: str, pk: str, columns: list[str] | None = None) -> dict[str, Any]:
        with self._open() as conn:
            tid = self.resolve_table(conn, table)
            if tid is None:
                return {"error": "table_not_found", "table": table}
            rows = self._rows(conn, "SELECT * FROM rows WHERE table_id = ? AND pk = ?", (tid, pk), columns or [])
        return {"table": tid, "pk": pk, "rows": rows, "count": len(rows)}

    def where(self, table: str, expr: str, columns: list[str] | None = None, limit: int = 20) -> dict[str, Any]:
        conds = parse_where(expr)
        hits: list[dict[str, Any]] = []
        count = 0
        with self._open() as conn:
            tid = self.resolve_table(conn, table)
            if tid is None:
                return {"error": "table_not_found", "table": table}
            # Stream rows instead of materializing the whole table; keep only the first `limit` hits.
            for r in conn.execute("SELECT * FROM rows WHERE table_id = ? ORDER BY id", (tid,)):
                data = json.loads(r["row_json"])
                if not all(_match(data, c) for c in conds):
                    continue
                count += 1
                if len(hits) < limit:
                    if columns:
                        data = {c: data.get(c, "") for c in columns}
                    hits.append({"table": r["table_id"], "pk": r["pk"], "file": r["file"], "row": r["row_num"], "data": data})
        return {"table": tid, "where": expr, "count": count, "rows": hits, "truncated": count > limit}

    def find_id(self, token: str, limit: int = 50) -> dict[str, Any]:
        with self._open() as conn:
            refs = [dict(r) for r in conn.execute(
                "SELECT table_id, column, pk FROM id_tokens WHERE token = ? ORDER BY table_id LIMIT ?", (token, limit + 1)
            )]
            primaries = [dict(r) for r in conn.execute(
                "SELECT table_id, pk FROM rows WHERE pk = ? ORDER BY table_id LIMIT ?", (token, limit)
            )]
        return {
            "token": token,
            "defined_in": primaries,
            "referenced_by": refs[:limit],
            "truncated": len(refs) > limit,
        }

    def search(self, text: str, columns: list[str] | None = None, limit: int = 20) -> dict[str, Any]:
        like = f"%{text}%"
        with self._open() as conn:
            rows = self._rows(
                conn,
                "SELECT * FROM rows WHERE search_text LIKE ? ORDER BY table_id, id LIMIT ?",
                (like, limit + 1),
                columns or [],
            )
            tables = [dict(r) for r in conn.execute(
                "SELECT table_id, title FROM tables WHERE table_id LIKE ? OR title LIKE ? OR columns_json LIKE ? LIMIT 20",
                (like, like, like),
            )]
        if not columns:
            for r in rows:
                r["data"] = {k: v for k, v in r["data"].items() if v}
        return {"text": text, "tables": tables, "rows": rows[:limit], "truncated": len(rows) > limit}

    def enum(self, name: str) -> dict[str, Any]:
        with self._open() as conn:
            members = [dict(r) for r in conn.execute(
                "SELECT enum, member, value, desc FROM enums WHERE enum = ? COLLATE NOCASE ORDER BY rowid", (name,)
            )]
            if not members:
                members = [dict(r) for r in conn.execute(
                    "SELECT enum, member, value, desc FROM enums WHERE enum LIKE ? OR member LIKE ? ORDER BY enum, rowid LIMIT 100",
                    (f"%{name}%", f"%{name}%"),
                )]
        return {"enum": name, "members": members, "count": len(members)}

    def query(
        self,
        *,
        table: str = "",
        pk: str = "",
        where: str = "",
        columns: str = "",
        find_id: str = "",
        search: str = "",
        enum: str = "",
        limit: int = 20,
    ) -> dict[str, Any]:
        """Single entry point used by the CLI and the MCP tool."""
        cols = [c.strip() for c in columns.split(",") if c.strip()]
        limit = max(1, min(int(limit or 20), 200))
        try:
            if find_id:
                return self.find_id(find_id.strip(), limit)
            if search:
                return self.search(search.strip(), cols, limit)
            if enum:
                return self.enum(enum.strip())
            if table and pk:
                return self.get(table, pk.strip(), cols)
            if table and where:
                return self.where(table, where, cols, limit)
            if table:
                return self.describe(table)
            return {"tables": self.list_tables(limit=limit if limit > 20 else 200), "meta": self.meta()}
        except ValueError as exc:
            return {"error": "bad_query", "message": str(exc)}
