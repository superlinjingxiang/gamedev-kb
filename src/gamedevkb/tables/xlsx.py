"""Minimal, dependency-free ``.xlsx`` reader and writer (Office Open XML).

The reader returns cell text only (no formulas, styles or dates as datetime) which is all a
knowledge base needs. The writer produces small workbooks with inline strings and is used
to generate example data and test fixtures.
"""

from __future__ import annotations

import pathlib
import re
import zipfile
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

__all__ = ["read_workbook", "write_workbook"]

_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_CELL_RE = re.compile(r"^([A-Z]+)(\d+)$")


def _col_index(letters: str) -> int:
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch) - 64)
    return value - 1


def _col_letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def _text(node: ET.Element) -> str:
    return "".join(t.text or "" for t in node.iter(f"{{{_NS['m']}}}t"))


def read_workbook(path: pathlib.Path) -> dict[str, dict[int, list[str]]]:
    """Read every sheet as ``{sheet_name: {row_number: [cell, ...]}}`` (1-based rows)."""
    sheets: dict[str, dict[int, list[str]]] = {}
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared = [_text(si) for si in root.findall("m:si", _NS)]
        workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        targets = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels.findall("pr:Relationship", _NS)}
        for sheet in workbook.findall(".//m:sheet", _NS):
            rid = sheet.attrib.get(f"{{{_NS['r']}}}id", "")
            target = targets.get(rid, "").lstrip("/")
            if not target:
                continue
            target = target if target.startswith("xl/") else f"xl/{target}"
            if target not in names:
                continue
            rows: dict[int, list[str]] = {}
            data = ET.fromstring(zf.read(target)).find("m:sheetData", _NS)
            next_row = 1
            for row in data.findall("m:row", _NS) if data is not None else []:
                r_attr = row.attrib.get("r", "")
                row_num = int(r_attr) if r_attr.isdigit() and int(r_attr) > 0 else next_row
                next_row = row_num + 1
                cells: dict[int, str] = {}
                next_col = 0
                for cell in row.findall("m:c", _NS):
                    match = _CELL_RE.match(cell.attrib.get("r", ""))
                    col_idx = _col_index(match.group(1)) if match else next_col
                    next_col = col_idx + 1
                    kind = cell.attrib.get("t", "")
                    value_node = cell.find("m:v", _NS)
                    raw = value_node.text if value_node is not None and value_node.text else ""
                    if kind == "s" and raw:
                        idx = int(raw)
                        value = shared[idx] if 0 <= idx < len(shared) else ""
                    elif kind == "inlineStr":
                        value = _text(cell)
                    elif kind == "b":
                        value = "true" if raw.strip() == "1" else "false"
                    else:
                        value = raw
                    value = value.strip()
                    if value:
                        cells[col_idx] = value
                if cells:
                    width = max(cells) + 1
                    rows[row_num] = [cells.get(i, "") for i in range(width)]
            sheets[sheet.attrib.get("name", f"Sheet{len(sheets) + 1}")] = rows
    return sheets


def write_workbook(path: pathlib.Path, sheets: dict[str, list[list[Any]]]) -> None:
    """Write a minimal workbook; values are stored as inline strings or numbers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet_names = list(sheets)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(
                f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                for i in range(len(sheet_names))
            )
            + "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="{_NS["m"]}" xmlns:r="{_NS["r"]}"><sheets>'
            + "".join(
                f'<sheet name="{escape(name)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, name in enumerate(sheet_names)
            )
            + "</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_NS["pr"]}">'
            + "".join(
                f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                for i in range(len(sheet_names))
            )
            + "</Relationships>",
        )
        for i, name in enumerate(sheet_names):
            rows_xml: list[str] = []
            for r_idx, row in enumerate(sheets[name], start=1):
                cells: list[str] = []
                for c_idx, value in enumerate(row):
                    if value is None or value == "":
                        continue
                    ref = f"{_col_letters(c_idx)}{r_idx}"
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                    else:
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>')
                rows_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
            zf.writestr(
                f"xl/worksheets/sheet{i + 1}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{_NS["m"]}"><sheetData>'
                + "".join(rows_xml)
                + "</sheetData></worksheet>",
            )
