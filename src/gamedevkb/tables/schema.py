"""Table schema configuration (``tables.schema.yaml``) and raw table readers.

Example::

    sources:
      - id: design
        format: xlsx                 # xlsx | csv
        root: ../Tables              # relative to this schema file
        include: ["*.xlsx"]
        exclude: ["~*", "Enums.xlsx"]
        sheet: Data                  # optional, default: first sheet
        header: {name_row: 1, type_row: 2, scope_row: 3, desc_row: 4, data_start_row: 5}
        scope_filter: [client, server, both]   # keep exported columns only; [] keeps all
        primary_key: auto            # auto = first column, or "Id" / "Id,Level"
        layers:
          append: "_append/{table}/*.xlsx"          # extra rows appended to the base table
          override: "_override/{variant}/{table}.xlsx" # per-variant patches keyed by primary key
        key_value:                   # constants tables stored as key/value rows
          include: ["*Constants.xlsx"]
          header: {name_row: 1, data_start_row: 2}
          key: Key
          value: Value
          type: Type
          desc: Desc
      - id: unreal
        format: csv
        root: ../Content/Data
        include: ["DT_*.csv"]
        header: {name_row: 1, data_start_row: 2}   # UE DataTable export, first column '---'
    enums:
      - path: ../Tables/Enums.csv               # columns: Enum, Member, Value, Desc
    tables:
      ItemDef: {title: 物品定义, group: items, description: All item templates}
    groups:
      items: {title: Items & Economy}
    id_tokens: {min_digits: 3, hex_guid: true, enum_types: [enum]}
"""

from __future__ import annotations

import csv
import fnmatch
import pathlib
from dataclasses import dataclass, field
from typing import Any

from ..miniyaml import loads
from .xlsx import read_workbook

__all__ = [
    "EnumSpec",
    "Field",
    "HeaderSpec",
    "KeyValueSpec",
    "RawTable",
    "SourceSpec",
    "TableMeta",
    "TableSchema",
    "load_schema",
    "read_grid",
    "read_key_value_table",
    "read_table",
]

_UE_ROW_NAME_HEADER = "---"


@dataclass(frozen=True)
class HeaderSpec:
    name_row: int = 1
    data_start_row: int = 2
    type_row: int | None = None
    scope_row: int | None = None
    desc_row: int | None = None


@dataclass(frozen=True)
class KeyValueSpec:
    include: tuple[str, ...]
    header: HeaderSpec
    key: str = "Key"
    value: str = "Value"
    type: str = "Type"
    desc: str = "Desc"


@dataclass(frozen=True)
class SourceSpec:
    id: str
    format: str
    root: pathlib.Path
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    header: HeaderSpec
    sheet: str = ""
    scope_filter: tuple[str, ...] = ()
    primary_key: str = "auto"
    append: str = ""
    override: str = ""
    key_value: KeyValueSpec | None = None
    encoding: str = "utf-8-sig"

    def files(self) -> list[pathlib.Path]:
        if not self.root.is_dir():
            return []
        out: list[pathlib.Path] = []
        for pattern in self.include:
            for path in sorted(self.root.glob(pattern)):
                if not path.is_file() or any(fnmatch.fnmatch(path.name, ex) for ex in self.exclude):
                    continue
                if path not in out:
                    out.append(path)
        return out

    def is_key_value(self, path: pathlib.Path) -> bool:
        return self.key_value is not None and any(fnmatch.fnmatch(path.name, p) for p in self.key_value.include)


@dataclass(frozen=True)
class EnumSpec:
    path: pathlib.Path
    format: str = "csv"
    sheet: str = ""
    enum: str = "Enum"
    member: str = "Member"
    value: str = "Value"
    desc: str = "Desc"


@dataclass(frozen=True)
class TableMeta:
    title: str = ""
    group: str = ""
    description: str = ""
    primary_key: str = ""


@dataclass(frozen=True)
class TableSchema:
    path: pathlib.Path
    sources: tuple[SourceSpec, ...]
    enums: tuple[EnumSpec, ...] = ()
    tables: dict[str, TableMeta] = field(default_factory=dict)
    groups: dict[str, dict[str, str]] = field(default_factory=dict)
    min_digits: int = 3
    hex_guid: bool = True
    enum_types: tuple[str, ...] = ("enum",)
    text: str = ""


@dataclass
class Field:
    name: str
    type: str = ""
    scope: str = ""
    desc: str = ""


@dataclass
class RawTable:
    fields: list[Field]
    rows: list[tuple[int, dict[str, str]]]


def _header(data: Any, default: HeaderSpec | None = None) -> HeaderSpec:
    base = default or HeaderSpec()
    if not isinstance(data, dict):
        return base

    def opt(key: str, fallback: int | None) -> int | None:
        value = data.get(key, fallback)
        if value is None or value == "":
            return None
        return int(value)

    name_row = int(data.get("name_row") or base.name_row)
    return HeaderSpec(
        name_row=name_row,
        data_start_row=int(data.get("data_start_row") or max(name_row + 1, base.data_start_row)),
        type_row=opt("type_row", base.type_row),
        scope_row=opt("scope_row", base.scope_row),
        desc_row=opt("desc_row", base.desc_row),
    )


def _list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(v) for v in value)


def load_schema(path: pathlib.Path) -> TableSchema:
    text = path.read_text(encoding="utf-8")
    data = loads(text) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: schema must be a mapping")
    base = path.parent
    sources: list[SourceSpec] = []
    for idx, item in enumerate(data.get("sources") or []):
        if not isinstance(item, dict):
            raise ValueError(f"{path}: sources[{idx}] must be a mapping")
        fmt = str(item.get("format") or "xlsx").lower()
        if fmt not in ("xlsx", "csv"):
            raise ValueError(f"{path}: sources[{idx}].format must be xlsx or csv")
        layers = item.get("layers") or {}
        kv_raw = item.get("key_value")
        kv = None
        if isinstance(kv_raw, dict):
            kv = KeyValueSpec(
                include=_list(kv_raw.get("include")),
                header=_header(kv_raw.get("header")),
                key=str(kv_raw.get("key") or "Key"),
                value=str(kv_raw.get("value") or "Value"),
                type=str(kv_raw.get("type") or "Type"),
                desc=str(kv_raw.get("desc") or "Desc"),
            )
        sources.append(
            SourceSpec(
                id=str(item.get("id") or f"source{idx + 1}"),
                format=fmt,
                root=(base / str(item.get("root") or ".")).resolve(),
                include=_list(item.get("include")) or (f"*.{fmt}",),
                exclude=_list(item.get("exclude")) or ("~*",),
                header=_header(item.get("header")),
                sheet=str(item.get("sheet") or ""),
                scope_filter=tuple(s.lower() for s in _list(item.get("scope_filter"))),
                primary_key=str(item.get("primary_key") or "auto"),
                append=str(layers.get("append") or "") if isinstance(layers, dict) else "",
                override=str(layers.get("override") or "") if isinstance(layers, dict) else "",
                key_value=kv,
                encoding=str(item.get("encoding") or "utf-8-sig"),
            )
        )
    enums: list[EnumSpec] = []
    for item in data.get("enums") or []:
        if isinstance(item, dict) and item.get("path"):
            enum_path = (base / str(item["path"])).resolve()
            columns = item.get("columns") or {}
            enums.append(
                EnumSpec(
                    path=enum_path,
                    format=str(item.get("format") or enum_path.suffix.lstrip(".") or "csv").lower(),
                    sheet=str(item.get("sheet") or ""),
                    enum=str(columns.get("enum") or "Enum"),
                    member=str(columns.get("member") or "Member"),
                    value=str(columns.get("value") or "Value"),
                    desc=str(columns.get("desc") or "Desc"),
                )
            )
    tables: dict[str, TableMeta] = {}
    for tid, meta in (data.get("tables") or {}).items():
        meta = meta or {}
        tables[str(tid)] = TableMeta(
            title=str(meta.get("title") or ""),
            group=str(meta.get("group") or ""),
            description=str(meta.get("description") or ""),
            primary_key=str(meta.get("primary_key") or ""),
        )
    groups = {str(k): {kk: str(vv) for kk, vv in (v or {}).items()} for k, v in (data.get("groups") or {}).items()}
    ids = data.get("id_tokens") or {}
    return TableSchema(
        path=path.resolve(),
        sources=tuple(sources),
        enums=tuple(enums),
        tables=tables,
        groups=groups,
        min_digits=int(ids.get("min_digits", 3)),
        hex_guid=bool(ids.get("hex_guid", True)),
        enum_types=tuple(s.lower() for s in _list(ids.get("enum_types") or ["enum"])),
        text=text,
    )


# ---------------------------------------------------------------------------
# readers
# ---------------------------------------------------------------------------


def read_grid(path: pathlib.Path, fmt: str, sheet: str = "", encoding: str = "utf-8-sig") -> dict[int, list[str]]:
    """Read a sheet as ``{row_number: cells}`` with 1-based row numbers."""
    if fmt == "csv":
        with path.open("r", encoding=encoding, newline="") as fh:
            return {i: [c.strip() for c in row] for i, row in enumerate(csv.reader(fh), start=1) if any(c.strip() for c in row)}
    sheets = read_workbook(path)
    if not sheets:
        return {}
    if sheet:
        for name, rows in sheets.items():
            if name.lower() == sheet.lower():
                return rows
    return next(iter(sheets.values()))


def _cell(row: list[str], idx: int) -> str:
    return row[idx] if idx < len(row) else ""


def _normalize_name(raw: str) -> str:
    # Header cells sometimes wrap long names over several lines inside the cell.
    name = "".join(part.strip() for part in (raw or "").splitlines()).strip()
    return "RowName" if name == _UE_ROW_NAME_HEADER else name


def read_table(path: pathlib.Path, spec: SourceSpec, fields: list[Field] | None = None) -> RawTable:
    """Read an ordinary table. When ``fields`` is given (layer files) reuse the base columns."""
    grid = read_grid(path, spec.format, spec.sheet, spec.encoding)
    hdr = spec.header
    names = grid.get(hdr.name_row, [])
    types = grid.get(hdr.type_row, []) if hdr.type_row else []
    scopes = grid.get(hdr.scope_row, []) if hdr.scope_row else []
    descs = grid.get(hdr.desc_row, []) if hdr.desc_row else []
    columns: dict[str, int] = {}
    found: list[Field] = []
    wanted = {f.name for f in fields} if fields is not None else None
    for idx, raw in enumerate(names):
        name = _normalize_name(raw)
        if not name or name in columns or name.startswith("#"):
            continue
        scope = _cell(scopes, idx).strip().lower()
        if wanted is not None:
            if name not in wanted:
                continue
        elif spec.scope_filter and hdr.scope_row and scope not in spec.scope_filter:
            continue
        columns[name] = idx
        found.append(Field(name=name, type=_cell(types, idx), scope=scope, desc=" ".join(_cell(descs, idx).split())))
    out_fields = fields if fields is not None else found
    rows: list[tuple[int, dict[str, str]]] = []
    for row_num in sorted(grid):
        if row_num < hdr.data_start_row:
            continue
        cells = grid[row_num]
        first = cells[0] if cells else ""
        if first.startswith(("#", "//")):
            continue
        record = {f.name: _cell(cells, columns[f.name]) if f.name in columns else "" for f in out_fields}
        if any(record.values()):
            rows.append((row_num, record))
    return RawTable(fields=out_fields, rows=rows)


def read_key_value_table(path: pathlib.Path, spec: SourceSpec) -> RawTable:
    assert spec.key_value is not None
    kv = spec.key_value
    grid = read_grid(path, spec.format, spec.sheet, spec.encoding)
    header = [_normalize_name(c).lower() for c in grid.get(kv.header.name_row, [])]
    idx = {name: i for i, name in enumerate(header) if name}
    key_col = idx.get(kv.key.lower())
    fields = [Field("Key", "string"), Field("Value", "string"), Field("Type", "string"), Field("Desc", "string")]
    if key_col is None:
        return RawTable(fields=fields, rows=[])
    rows: list[tuple[int, dict[str, str]]] = []
    for row_num in sorted(grid):
        if row_num < kv.header.data_start_row:
            continue
        cells = grid[row_num]
        key = _cell(cells, key_col)
        if not key or key.startswith(("#", "//")):
            continue

        def get(col: str, cells: list[str] = cells) -> str:
            pos = idx.get(col.lower())
            return _cell(cells, pos) if pos is not None else ""

        rows.append((row_num, {"Key": key, "Value": get(kv.value), "Type": get(kv.type), "Desc": get(kv.desc)}))
    return RawTable(fields=fields, rows=rows)
