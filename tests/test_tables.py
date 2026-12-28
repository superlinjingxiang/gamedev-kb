from __future__ import annotations

import pathlib
import shutil

from gamedevkb.config import load_config
from gamedevkb.tables.build import build_database, collect_tables
from gamedevkb.tables.query import TableStore, parse_where
from gamedevkb.tables.schema import load_schema
from gamedevkb.tables.xlsx import read_workbook, write_workbook

from .conftest import UNREAL_EXAMPLE


def test_xlsx_roundtrip(tmp_path: pathlib.Path) -> None:
    import zipfile

    path = tmp_path / "t.xlsx"
    write_workbook(path, {"Data": [["Id", "Name"], [1, "a & <b>"], [2, ""]], "Other": [["x"]]})
    sheets = read_workbook(path)
    assert sheets["Data"] == {1: ["Id", "Name"], 2: ["1", "a & <b>"], 3: ["2"]}
    assert sheets["Other"] == {1: ["x"]}

    # Workbooks whose <row>/<c> elements omit optional r= attributes still parse sequentially.
    no_refs = tmp_path / "norefs.xlsx"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(no_refs, "w") as dst:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                text = body.decode("utf-8").replace(' r="1"', "").replace(' r="A1"', "").replace(' r="B1"', "")
                body = text.encode("utf-8")
            dst.writestr(item, body)
    assert read_workbook(no_refs)["Data"][1] == ["Id", "Name"]


def _store(project: pathlib.Path, variant: str = "") -> TableStore:
    config = load_config(project / "kb")
    assert config.tables_schema and config.tables_db
    build_database(load_schema(config.tables_schema), config.tables_db, project, variant=variant, force=True)
    return TableStore(config.tables_db)


def test_layers_scopes_and_queries(unity_copy: pathlib.Path) -> None:
    store = _store(unity_copy)
    ability = store.describe("abilitydef")
    names = [c["name"] for c in ability["columns"]]
    assert "DesignNote" not in names and "BaseDamage" in names  # design-only column filtered by scope
    assert ability["primary_key"] == "Id"

    items = store.describe("ItemDef")
    assert items["base_rows"] == 4 and items["appended_rows"] == 2
    assert items["layers"]["append"][0]["file"] == "Tables/_append/ItemDef/winter_event.xlsx"

    row = store.get("ItemDef", "29001")["rows"][0]
    assert row["data"]["Name"] == "Frost Core" and row["file"].startswith("Tables/_append/")
    assert store.get("ItemDef", "20002")["rows"][0]["data"]["SellPrice"] == "40"

    hits = store.where("LootDrop", "GroupId=500; Weight>=30", columns=["ItemId", "Weight"])
    assert [r["data"] for r in hits["rows"]] == [{"ItemId": "20002", "Weight": "70"}, {"ItemId": "20003", "Weight": "30"}]

    found = store.find_id("20003")
    assert {"table_id": "ItemDef", "pk": "20003"} in found["defined_in"]
    assert any(r["table_id"] == "LootDrop" and r["column"] == "ItemId" for r in found["referenced_by"])

    assert store.search("Frost")["rows"][0]["pk"] == "29001"
    assert store.get("GameConstants", "CritMultiplier")["rows"][0]["data"]["Value"] == "2.0"
    assert [m["member"] for m in store.enum("rarity")["members"]] == ["Common", "Rare", "Epic", "Legendary"]
    assert store.query()["meta"]["tables"] == "4"
    assert store.query(table="ItemDef", where="Name")["error"] == "bad_query"


def test_override_variant(unity_copy: pathlib.Path) -> None:
    store = _store(unity_copy, variant="global")
    row = store.get("ItemDef", "20002")["rows"][0]
    assert row["data"]["SellPrice"] == "55" and row["data"]["Name"] == "Power Cell"
    assert "_override/global" in row["file"]


def test_cached_rebuild_with_special_uri_chars(unity_copy: pathlib.Path, tmp_path: pathlib.Path) -> None:
    config = load_config(unity_copy / "kb")
    schema = load_schema(config.tables_schema)  # type: ignore[arg-type]
    db = tmp_path / "C#Project" / "tables.sqlite"
    assert build_database(schema, db, unity_copy)["status"] == "built"
    assert build_database(schema, db, unity_copy)["status"] == "cached"
    assert TableStore(db).get("ItemDef", "20001")["count"] == 1


def test_unreal_csv_datatable(tmp_path: pathlib.Path) -> None:
    dest = tmp_path / "ue"
    shutil.copytree(UNREAL_EXAMPLE, dest, ignore=shutil.ignore_patterns(".gdkb"))
    config = load_config(dest / "kb")
    infos = collect_tables(load_schema(config.tables_schema), dest)  # type: ignore[arg-type]
    weapons = infos[0]
    assert weapons.id == "DT_Weapons" and weapons.primary_key == ["RowName"]
    assert weapons.fields[0].name == "RowName"
    store = _store(dest)
    assert store.get("DT_Weapons", "Lance_Plasma")["rows"][0]["data"]["Damage"] == "80"


def test_unavailable_store() -> None:
    from gamedevkb.tables.query import TableStoreUnavailable

    store = TableStore(pathlib.Path("does-not-exist.sqlite"))
    assert not store.available
    try:
        store.meta()
    except TableStoreUnavailable:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected TableStoreUnavailable")


def test_parse_where() -> None:
    assert parse_where("Name~beacon and Level>=10") == [("Name", "~", "beacon"), ("Level", ">=", "10")]
