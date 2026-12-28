"""Regenerate the example config tables (xlsx) used by examples/unity-starfall.

Run from the repository root:  python tools/make_example_tables.py
The workbooks use a 4-row header:
  row 1 field name, row 2 type, row 3 export scope (client / server / both, empty = design-only
  column that is not exported), row 4 description, data from row 5.
"""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gamedevkb.tables.xlsx import write_workbook  # noqa: E402

TABLES = ROOT / "examples" / "unity-starfall" / "Tables"


SCOPES = {"c": "client", "s": "server", "cs": "both", "": ""}


def sheet(desc: list[str], names: list[str], types: list[str], scopes: list[str], rows: list[list[object]]) -> list[list[object]]:
    return [names, types, [SCOPES[s] for s in scopes], desc, *rows]


def main() -> None:
    ability_header = (
        ["技能ID", "名称", "能量消耗", "冷却秒数", "释放距离", "基础伤害", "暴击率", "动作键", "伤害类型", "策划备注"],
        ["Id", "Name", "EnergyCost", "CooldownSeconds", "Range", "BaseDamage", "CritChance", "AnimationKey", "DamageType", "DesignNote"],
        ["int", "string", "int", "float", "float", "int", "float", "string", "enum:DamageType", "string"],
        ["cs", "cs", "cs", "cs", "cs", "s", "s", "c", "cs", ""],
    )
    write_workbook(
        TABLES / "AbilityDef.xlsx",
        {
            "Data": sheet(
                *ability_header,
                rows=[
                    [1001, "Plasma Bolt", 10, 1.5, 18.0, 40, 0.10, "fire_bolt", "Thermal", "starter ability"],
                    [1002, "Shield Bash", 15, 6.0, 3.0, 25, 0.05, "melee_bash", "Kinetic", "stuns in v2"],
                    [1003, "Orbital Strike", 60, 45.0, 40.0, 300, 0.20, "call_strike", "Thermal", "ultimate"],
                    [1004, "Ion Pulse", 25, 12.0, 12.0, 60, 0.00, "emit_pulse", "EMP", "drains shields"],
                ],
            )
        },
    )

    item_header = (
        ["物品ID", "名称", "稀有度", "堆叠上限", "出售价格", "图标"],
        ["Id", "Name", "Rarity", "MaxStack", "SellPrice", "Icon"],
        ["int", "string", "enum:Rarity", "int", "int", "string"],
        ["cs", "cs", "cs", "cs", "s", "c"],
    )
    write_workbook(
        TABLES / "ItemDef.xlsx",
        {
            "Data": sheet(
                *item_header,
                rows=[
                    [20001, "Scrap Metal", "Common", 999, 2, "icon_scrap"],
                    [20002, "Power Cell", "Rare", 50, 40, "icon_cell"],
                    [20003, "Nav Chip", "Epic", 10, 300, "icon_chip"],
                    [20004, "Repair Kit", "Common", 20, 15, "icon_repair"],
                ],
            )
        },
    )
    write_workbook(
        TABLES / "_append" / "ItemDef" / "winter_event.xlsx",
        {
            "Data": sheet(
                *item_header,
                rows=[
                    [29001, "Frost Core", "Legendary", 1, 1000, "icon_frost_core"],
                    [29002, "Snow Beacon", "Rare", 5, 80, "icon_snow_beacon"],
                ],
            )
        },
    )
    write_workbook(
        TABLES / "_override" / "global" / "ItemDef.xlsx",
        {"Data": sheet(*item_header, rows=[[20002, "", "", "", 55, ""]])},
    )

    write_workbook(
        TABLES / "LootDrop.xlsx",
        {
            "Data": sheet(
                ["行ID", "掉落组", "物品ID", "数量", "权重", "必掉"],
                ["RowId", "GroupId", "ItemId", "Count", "Weight", "Guaranteed"],
                ["int", "int", "int", "int", "int", "bool"],
                ["s", "s", "s", "s", "s", "s"],
                [
                    [1, 500, 20001, 5, 0, "true"],
                    [2, 500, 20002, 1, 70, "false"],
                    [3, 500, 20003, 1, 30, "false"],
                    [4, 501, 20004, 2, 100, "false"],
                    [5, 501, 29001, 1, 1, "false"],
                ],
            )
        },
    )

    write_workbook(
        TABLES / "GameConstants.xlsx",
        {
            "Data": [
                ["Key", "Value", "Type", "Desc"],
                ["RangeTolerance", 0.5, "float", "服务端技能距离容差（米）"],
                ["ArmorCurveK", 100, "float", "护甲减伤曲线常数"],
                ["CritMultiplier", 2.0, "float", "暴击伤害倍率"],
                ["MaxBagSlots", 60, "int", "背包格子上限"],
            ]
        },
    )
    print(f"wrote example tables under {TABLES}")


if __name__ == "__main__":
    main()
