"""Materialize merged config tables into SQLite and generate the tables wiki domain.

Merge order per table: base rows -> appended layer files (appended) -> optional variant
override (patches non-empty cells of rows with the same primary key). The database is
rebuilt only when an input fingerprint changes, and is swapped in atomically.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from ..textutil import github_slug
from .schema import Field, RawTable, SourceSpec, TableSchema, read_grid, read_key_value_table, read_table

__all__ = ["TableInfo", "build_database", "collect_tables", "extract_id_tokens", "read_enums", "write_tables_wiki"]

CACHE_VERSION = "2"
_SPLIT_RE = re.compile(r"[=|&;,()\[\]{}\s:]+")
_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")


@dataclass
class TableInfo:
    id: str
    title: str
    group: str
    description: str
    source: str
    kind: str  # rows | key_value
    file: pathlib.Path
    primary_key: list[str]
    fields: list[Field]
    rows: list[dict[str, Any]] = field(default_factory=list)
    base_rows: int = 0
    appended_files: list[tuple[pathlib.Path, int]] = field(default_factory=list)
    override_files: list[pathlib.Path] = field(default_factory=list)


def _rel(path: pathlib.Path, base: pathlib.Path | None) -> str:
    if base is not None:
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def extract_id_tokens(value: str, ftype: str, schema: TableSchema) -> list[str]:
    """Split a cell into tokens usable for cross-table id lookups."""
    if not value:
        return []
    low_type = ftype.lower()
    is_enum = any(low_type.startswith(prefix) for prefix in schema.enum_types)
    out: list[str] = []
    for part in _SPLIT_RE.split(value):
        token = part.strip()
        if not token:
            continue
        digits = token[1:] if token.startswith("-") else token
        is_id = (digits.isdigit() and len(digits) >= schema.min_digits) or (schema.hex_guid and bool(_HEX32_RE.match(token)))
        if (is_id or (is_enum and len(token) <= 64)) and token not in out:
            out.append(token)
    return out


def _layer_files(spec: SourceSpec, pattern: str, table: str, variant: str = "") -> list[pathlib.Path]:
    if not pattern:
        return []
    rel = pattern.replace("{table}", table).replace("{variant}", variant or "*")
    return [p for p in sorted(spec.root.glob(rel)) if p.is_file() and not p.name.startswith("~")]


def _pk_of(record: dict[str, str], pk: list[str], row_num: int) -> str:
    return ",".join(record.get(k, "") for k in pk) if pk else str(row_num)


def collect_tables(schema: TableSchema, source_root: pathlib.Path | None, variant: str = "") -> list[TableInfo]:
    """Read and merge every table declared by the schema."""
    infos: list[TableInfo] = []
    seen: set[str] = set()
    for spec in schema.sources:
        for path in spec.files():
            tid = path.stem
            if tid in seen:
                raise ValueError(f"duplicate table id '{tid}' ({path})")
            seen.add(tid)
            meta = schema.tables.get(tid)
            kind = "key_value" if spec.is_key_value(path) else "rows"
            raw: RawTable = read_key_value_table(path, spec) if kind == "key_value" else read_table(path, spec)
            if kind == "key_value":
                pk = ["Key"]
            else:
                declared = (meta.primary_key if meta and meta.primary_key else spec.primary_key).strip()
                if declared.lower() == "auto":
                    pk = [raw.fields[0].name] if raw.fields else []
                else:
                    pk = [p.strip() for p in declared.split(",") if p.strip()]
                missing = [p for p in pk if p not in {f.name for f in raw.fields}]
                if missing:
                    raise ValueError(f"table '{tid}': primary key column(s) {missing} not found in {path.name}")
            info = TableInfo(
                id=tid,
                title=meta.title if meta else "",
                group=(meta.group if meta and meta.group else "default"),
                description=meta.description if meta else "",
                source=spec.id,
                kind=kind,
                file=path,
                primary_key=pk,
                fields=raw.fields,
            )
            rel_base = _rel(path, source_root)
            for row_num, record in raw.rows:
                info.rows.append({"pk": _pk_of(record, pk, row_num), "row": row_num, "file": rel_base, "data": record})
            info.base_rows = len(info.rows)
            for layer in _layer_files(spec, spec.append, tid):
                layer_raw = read_key_value_table(layer, spec) if kind == "key_value" else read_table(layer, spec, raw.fields)
                rel_layer = _rel(layer, source_root)
                for row_num, record in layer_raw.rows:
                    info.rows.append({"pk": _pk_of(record, pk, row_num), "row": row_num, "file": rel_layer, "data": record})
                info.appended_files.append((layer, len(layer_raw.rows)))
            info.override_files = _layer_files(spec, spec.override, tid)
            if variant and pk:
                for patch in _layer_files(spec, spec.override, tid, variant):
                    by_pk = {r["pk"]: r for r in info.rows}
                    patch_raw = read_table(patch, spec, raw.fields) if kind == "rows" else read_key_value_table(patch, spec)
                    for row_num, record in patch_raw.rows:
                        target = by_pk.get(_pk_of(record, pk, row_num))
                        if target is None:
                            continue
                        for key, value in record.items():
                            if value != "" and key not in pk:
                                target["data"][key] = value
                        target["file"] += f" + {_rel(patch, source_root)}"
            infos.append(info)
    return infos


def read_enums(schema: TableSchema) -> list[dict[str, Any]]:
    """Return ``[{enum, member, value, desc, file}]`` from the configured enum files."""
    out: list[dict[str, Any]] = []
    for spec in schema.enums:
        if not spec.path.is_file():
            continue
        grid = read_grid(spec.path, "csv" if spec.format == "csv" else "xlsx", spec.sheet)
        if not grid:
            continue
        first = min(grid)
        header = [c.strip().lower() for c in grid[first]]
        cols = {name: header.index(name.lower()) for name in (spec.enum, spec.member, spec.value, spec.desc) if name.lower() in header}
        if spec.enum not in cols or spec.member not in cols:
            continue
        for row_num in sorted(grid):
            if row_num == first:
                continue
            cells = grid[row_num]

            def get(col: str, cells: list[str] = cells, cols: dict[str, int] = cols) -> str:
                pos = cols.get(col)
                return cells[pos] if pos is not None and pos < len(cells) else ""

            if get(spec.enum) and get(spec.member):
                out.append({"enum": get(spec.enum), "member": get(spec.member), "value": get(spec.value), "desc": get(spec.desc), "file": spec.path.name})
    return out


def _fingerprint(schema: TableSchema, infos_files: list[pathlib.Path], variant: str) -> str:
    digest = hashlib.sha256(f"v{CACHE_VERSION}|{variant}|".encode())
    digest.update(schema.text.encode("utf-8"))
    for path in sorted(set(infos_files)):
        stat = path.stat()
        digest.update(f"{path.as_posix()}|{stat.st_size}|{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def _input_files(schema: TableSchema) -> list[pathlib.Path]:
    files: list[pathlib.Path] = []
    for spec in schema.sources:
        if spec.root.is_dir():
            files.extend(p for p in spec.root.rglob(f"*.{spec.format}") if p.is_file() and not p.name.startswith("~"))
    files.extend(e.path for e in schema.enums if e.path.is_file())
    return files


SCHEMA_SQL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE tables (
    table_id TEXT PRIMARY KEY, title TEXT NOT NULL, grp TEXT NOT NULL, description TEXT NOT NULL,
    kind TEXT NOT NULL, source TEXT NOT NULL, file TEXT NOT NULL, primary_key TEXT NOT NULL,
    base_rows INTEGER NOT NULL, appended_rows INTEGER NOT NULL, total_rows INTEGER NOT NULL,
    columns_json TEXT NOT NULL, layers_json TEXT NOT NULL
);
CREATE TABLE rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT, table_id TEXT NOT NULL, pk TEXT NOT NULL,
    file TEXT NOT NULL, row_num INTEGER NOT NULL, row_json TEXT NOT NULL, search_text TEXT NOT NULL
);
CREATE INDEX idx_rows_table_pk ON rows(table_id, pk);
CREATE INDEX idx_rows_pk ON rows(pk);
CREATE TABLE id_tokens (token TEXT NOT NULL, table_id TEXT NOT NULL, column TEXT NOT NULL, pk TEXT NOT NULL);
CREATE INDEX idx_tokens ON id_tokens(token);
CREATE TABLE enums (enum TEXT NOT NULL, member TEXT NOT NULL, value TEXT NOT NULL, desc TEXT NOT NULL, file TEXT NOT NULL);
CREATE INDEX idx_enums ON enums(enum);
"""


def build_database(
    schema: TableSchema,
    db_path: pathlib.Path,
    source_root: pathlib.Path | None = None,
    variant: str = "",
    force: bool = False,
) -> dict[str, Any]:
    """Build (or reuse) the read-only table database. Returns build statistics."""
    fingerprint = _fingerprint(schema, _input_files(schema), variant)
    if not force and db_path.is_file():
        try:
            conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                row = conn.execute("SELECT value FROM meta WHERE key='fingerprint'").fetchone()
            finally:
                conn.close()
            if row and row[0] == fingerprint:
                return {"status": "cached", "database": str(db_path)}
        except sqlite3.Error:
            pass  # unreadable or old database: rebuild it

    started = time.perf_counter()
    infos = collect_tables(schema, source_root, variant)
    enums = read_enums(schema)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_name(f"{db_path.name}.tmp-{os.getpid()}")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(tmp)
    try:
        conn.executescript(SCHEMA_SQL)
        n_rows = n_tokens = 0
        for info in infos:
            types = {f.name: f.type for f in info.fields}
            layers = {
                "append": [{"file": _rel(p, source_root), "rows": n} for p, n in info.appended_files],
                "override": [_rel(p, source_root) for p in info.override_files],
            }
            conn.execute(
                "INSERT INTO tables VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    info.id, info.title, info.group, info.description, info.kind, info.source,
                    _rel(info.file, source_root), ",".join(info.primary_key), info.base_rows,
                    len(info.rows) - info.base_rows, len(info.rows),
                    json.dumps([f.__dict__ for f in info.fields], ensure_ascii=False),
                    json.dumps(layers, ensure_ascii=False),
                ),
            )
            row_batch, token_batch = [], []
            for row in info.rows:
                data = row["data"]
                row_batch.append(
                    (info.id, row["pk"], row["file"], row["row"], json.dumps(data, ensure_ascii=False),
                     " | ".join(f"{k}={v}" for k, v in data.items() if v))
                )
                for column, value in data.items():
                    if info.kind == "key_value" and column != "Value":
                        continue
                    ftype = data.get("Type", "") if info.kind == "key_value" else types.get(column, "")
                    for token in extract_id_tokens(value, ftype, schema):
                        token_batch.append((token, info.id, data["Key"] if info.kind == "key_value" else column, row["pk"]))
            conn.executemany("INSERT INTO rows (table_id, pk, file, row_num, row_json, search_text) VALUES (?,?,?,?,?,?)", row_batch)
            conn.executemany("INSERT INTO id_tokens VALUES (?,?,?,?)", token_batch)
            n_rows += len(row_batch)
            n_tokens += len(token_batch)
        conn.executemany("INSERT INTO enums VALUES (?,?,?,?,?)", [(e["enum"], e["member"], e["value"], e["desc"], e["file"]) for e in enums])
        meta = {
            "fingerprint": fingerprint,
            "variant": variant,
            "built_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tables": str(len(infos)),
            "rows": str(n_rows),
            "tokens": str(n_tokens),
            "enum_members": str(len(enums)),
        }
        conn.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
        conn.commit()
    finally:
        conn.close()
    os.replace(tmp, db_path)
    return {
        "status": "built",
        "database": str(db_path),
        "tables": len(infos),
        "rows": n_rows,
        "tokens": n_tokens,
        "enum_members": len(enums),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


# ---------------------------------------------------------------------------
# wiki generation
# ---------------------------------------------------------------------------


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _yaml_str(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _page(title: str, description: str, tags: list[str], body: list[str], built_at: str) -> str:
    front = [
        "---",
        f"title: {_yaml_str(title)}",
        f"description: {_yaml_str(description)}",
        f"tags: [{', '.join(_yaml_str(t) for t in tags)}]",
        f"generated: {{by: gdkb-tables, at: {_yaml_str(built_at)}}}",
        "---",
        "",
    ]
    return "\n".join(front + body).rstrip() + "\n"


def write_tables_wiki(
    schema: TableSchema,
    infos: list[TableInfo],
    enums: list[dict[str, Any]],
    out_dir: pathlib.Path,
    kb_root: pathlib.Path,
    domain: str,
    source_root: pathlib.Path | None,
) -> dict[str, Any]:
    """Write one page per table group (an H2 per table), an enum page, index and code index."""
    built_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        text = old.read_text(encoding="utf-8", errors="replace")
        if "by: gdkb-tables" in text[:600]:
            old.unlink()
    groups: dict[str, list[TableInfo]] = {}
    for info in infos:
        groups.setdefault(info.group, []).append(info)

    pages_index: dict[str, Any] = {}
    claims: list[dict[str, Any]] = []
    files: dict[str, list[dict[str, Any]]] = {}
    dirs: dict[str, set[str]] = {}
    written: list[str] = []

    for group, items in sorted(groups.items()):
        gmeta = schema.groups.get(group, {})
        title = gmeta.get("title") or ("Other tables" if group == "default" else group)
        slug = re.sub(r"[^a-z0-9-]+", "-", group.lower()).strip("-") or "tables"
        page_key = f"{out_dir.relative_to(kb_root).as_posix()}/{slug}.md"
        body = [f"# {title}", "", "> Generated by `gdkb tables build` from the configured table sources. Do not edit by hand.", ""]
        if gmeta.get("description"):
            body += [gmeta["description"], ""]
        sections = []
        for info in sorted(items, key=lambda i: i.id):
            rel_file = _rel(info.file, source_root)
            label = f"**{_md(info.title)}** · " if info.title else ""
            body += [
                f"## {info.id}",
                "",
                f"{label}source `{rel_file}` · kind `{info.kind}` · primary key `{', '.join(info.primary_key) or '(row number)'}` · "
                f"rows {len(info.rows)} (base {info.base_rows} + appended {len(info.rows) - info.base_rows})",
                "",
            ]
            if info.description:
                body += [info.description, ""]
            if info.appended_files or info.override_files:
                layer_bits = [f"appended `{_rel(p, source_root)}` ({n} rows)" for p, n in info.appended_files]
                layer_bits += [f"override `{_rel(p, source_root)}`" for p in info.override_files]
                body += ["Layers: " + "; ".join(layer_bits), ""]
            body += ["| Field | Type | Scope | Description |", "| --- | --- | --- | --- |"]
            for f in info.fields:
                body.append(f"| `{_md(f.name)}` | {_md(f.type)} | {_md(f.scope)} | {_md(f.desc)} |")
            body += [
                "",
                f"Query rows: `gdkb tables query --table {info.id} --pk <value>` or MCP `kb_table_query(table=\"{info.id}\")`.",
                "",
            ]
            anchor = github_slug(info.id)
            sections.append({"anchor": anchor, "heading": info.id, "depth": 2})
            statement = f"{info.id} {info.title} {info.description}: " + ", ".join(
                f"{f.name} {f.desc}".strip() for f in info.fields
            )
            evidence = [rel_file] + [_rel(p, source_root) for p, _ in info.appended_files]
            claims.append({"id": f"table-{info.id}", "page": page_key, "anchor": anchor, "statement": statement.strip(), "evidence": evidence})
            for ev in evidence:
                files.setdefault(ev, []).append({"page": page_key, "anchor": anchor, "claim_id": f"table-{info.id}"})
                parts = ev.split("/")[:-1]
                for depth in range(1, len(parts) + 1):
                    dirs.setdefault("/".join(parts[:depth]), set()).add(page_key)
        tags = ["config tables", "配置表", group, *(i.id for i in items)]
        (kb_root / page_key).write_text(
            _page(title, f"Config tables in group '{group}': fields, keys and layers.", tags, body, built_at), encoding="utf-8", newline="\n"
        )
        pages_index[page_key] = {"title": title, "description": "", "tags": tags, "sections": sections}
        written.append(page_key)

    if enums:
        page_key = f"{out_dir.relative_to(kb_root).as_posix()}/enums.md"
        body = ["# Enums", "", "> Generated by `gdkb tables build`. Do not edit by hand.", ""]
        by_enum: dict[str, list[dict[str, Any]]] = {}
        for e in enums:
            by_enum.setdefault(e["enum"], []).append(e)
        sections = []
        for name, members in sorted(by_enum.items()):
            body += [f"## {name}", "", "| Member | Value | Description |", "| --- | --- | --- |"]
            body += [f"| `{_md(m['member'])}` | {_md(m['value'])} | {_md(m['desc'])} |" for m in members]
            body.append("")
            sections.append({"anchor": github_slug(name), "heading": name, "depth": 2})
            claims.append(
                {
                    "id": f"enum-{name}",
                    "page": page_key,
                    "anchor": github_slug(name),
                    "statement": f"enum {name}: " + ", ".join(f"{m['member']} {m['desc']}".strip() for m in members),
                    "evidence": [],
                }
            )
        (kb_root / page_key).write_text(_page("Enums", "Enumerations referenced by config tables.", ["enum", "枚举"], body, built_at), encoding="utf-8", newline="\n")
        pages_index[page_key] = {"title": "Enums", "description": "", "tags": ["enum"], "sections": sections}
        written.append(page_key)

    index_lines = ["# Config tables", "", "> Generated by `gdkb tables build`.", ""]
    for key in written:
        name = key.rsplit("/", 1)[-1]
        index_lines.append(f"- [{pages_index[key]['title']}]({name})")
    (out_dir / "index.md").write_text(
        _page("Config tables", "Index of generated config table pages.", ["tables"], index_lines, built_at), encoding="utf-8", newline="\n"
    )

    code_index = {
        "schemaVersion": 1,
        "domain": domain,
        "sourceCommit": "",
        "builtAtUtc": built_at,
        "stats": {"pages": len(pages_index), "claims": len(claims), "files": len(files), "dirs": len(dirs)},
        "pages": pages_index,
        "claims": claims,
        "files": dict(sorted(files.items())),
        "dirs": {k: sorted(v) for k, v in sorted(dirs.items())},
    }
    (out_dir / "code-index.json").write_text(json.dumps(code_index, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    return {"pages": len(written), "tables": len(infos), "enums": len({e["enum"] for e in enums})}
