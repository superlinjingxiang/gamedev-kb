# Config tables

Game behaviour often lives in data rather than code. The table module gives agents and people a
precise, read-only view of **merged** table data:

```text
gdkb tables build    # merge sources -> .gdkb/tables.sqlite (+ generated pages in the tables domain)
gdkb tables query    # --table/--pk, --where, --find-id, --search, --enum
kb_table_query(...)  # the same through MCP
```

## Sources

Configure `tables.schema.yaml` (referenced from `kb.yaml` → `tables.schema`):

```yaml
sources:
  - id: design
    format: xlsx                       # xlsx | csv
    root: ../Tables                    # relative to the schema file
    include: ["*.xlsx"]
    exclude: ["~*"]
    sheet: Data                        # default: first sheet
    header: {name_row: 1, type_row: 2, scope_row: 3, desc_row: 4, data_start_row: 5}
    scope_filter: [client, server, both] # keep exported columns only; [] keeps everything
    primary_key: auto                  # first column; or "Id" / "Id,Level"
    layers:
      append: "_append/{table}/*.xlsx"           # rows appended (split files, events, DLC)
      override: "_override/{variant}/{table}.xlsx" # patches by primary key (region/variant)
    key_value:                         # constants tables: one key/value per row
      include: ["GameConstants.xlsx"]
      header: {name_row: 1, data_start_row: 2}
      key: Key
      value: Value
      type: Type
      desc: Desc
enums:
  - path: ../Tables/Enums.csv          # columns: Enum, Member, Value, Desc (renamable via `columns:`)
tables:
  LootDrop: {title: 掉落组, group: items, primary_key: RowId, description: Weighted loot rows}
groups:
  items: {title: "Items & loot"}
id_tokens: {min_digits: 3, hex_guid: true, enum_types: [enum]}
```

- **Multi-row headers** (name, type, export scope, description in any order) are common in studio exporters. Map the rows with `header`; only `name_row` and `data_start_row` are required. Comment rows that start with `#` or `//` are skipped, and so are columns whose name starts with `#`.
- **Scope filtering** keeps only columns whose scope cell is listed in `scope_filter` (use whatever codes your exporter writes), so design-only notes stay out.
- **Layers**: append files reuse the base table's columns and are added in file order (split files, events, DLC). An override variant (`gdkb tables build --variant global`) patches the non-empty cells of rows with the same primary key (regions, platforms, A/B configs). Every row records the file it came from.
- **Unreal DataTables**: export the asset as CSV. The `---` row-name column becomes `RowName` (see `examples/unreal-starfall`).

## Queries

| Mode | CLI | Result |
| --- | --- | --- |
| list | `gdkb tables query` | all tables with row counts and build metadata |
| schema | `--table ItemDef` | columns (name, type, scope, description), primary key, layers |
| row | `--table ItemDef --pk 29001` | merged row(s) + source file |
| filter | `--table LootDrop --where "GroupId=500; Weight>=30" --cols ItemId,Weight` | `=`, `!=`, `~` (contains), `>`, `<`, `>=`, `<=`; conditions joined with `;`, `&&` or `and` |
| reverse lookup | `--find-id 20003` | rows whose primary key is the id, plus every table/column/row that references it (for composite keys such as `Id,Level`, `defined_in` only matches the full key `20003,2`; references still match the bare id) |
| keyword | `--search Frost` | rows and tables containing the text |
| enum | `--enum Rarity` | members, values, descriptions |

Reverse lookup indexes integer tokens with at least `min_digits` digits, 32-character hex GUIDs, and
whole values of enum-typed columns. Cells such as `20001|20002` or `(1001,3)` are split into tokens.

## Database

- Tables: `meta`, `tables`, `rows` (JSON per row + search text), `id_tokens`, `enums`.
- The database is rebuilt only when a fingerprint over the inputs, the schema text and the variant changes. It is written to a temp file and swapped in atomically.
- Readers open it with `mode=ro` and `PRAGMA query_only=ON`. The MCP server never writes to it.

## Generated pages

`gdkb tables build` also writes one page per group into the `kind: tables` domain, with an H2 per
table listing its fields, plus `enums.md`, `index.md` and a `code-index.json` whose claims include
field names and descriptions. Questions like *"哪张表配置了暴击率"* therefore route to the right table
page, and `next_action` suggests the exact `kb_table_query` call.
