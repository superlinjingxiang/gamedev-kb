"""Config table support: xlsx/csv readers, layered merge, SQLite materialization and queries."""

from .query import TableStore, TableStoreUnavailable
from .schema import TableSchema, load_schema

__all__ = ["TableSchema", "TableStore", "TableStoreUnavailable", "load_schema"]
