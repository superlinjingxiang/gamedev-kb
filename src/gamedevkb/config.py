"""Knowledge base configuration (``kb.yaml``).

Example::

    name: starfall
    language: en                 # language of agent guidance messages: en | zh
    source_root: ..              # repository root that repo:// references resolve against
    link_template: ""            # optional, e.g. https://git.example.com/org/repo/-/blob/{commit}/{path}
    routing_map: routing-map.yaml
    lexicon: lexicon.yaml
    domains:
      client:
        root: client
        description: Unity client runtime
        hints: [client, 客户端, unity]
      tables:
        root: tables
        kind: tables
    tables:
      schema: tables.schema.yaml
      database: ../.gdkb/tables.sqlite
"""

from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, field
from typing import Any

from .lexicon import Lexicon, load_lexicon
from .miniyaml import loads

__all__ = ["CONFIG_FILENAME", "ConfigError", "DomainConfig", "KbConfig", "find_kb_root", "load_config"]

CONFIG_FILENAME = "kb.yaml"
DOMAIN_KINDS = ("code", "tables")


class ConfigError(ValueError):
    """Raised for invalid or missing knowledge base configuration."""


@dataclass(frozen=True)
class DomainConfig:
    name: str
    rel_root: str
    root: pathlib.Path
    description: str = ""
    kind: str = "code"
    hints: tuple[str, ...] = ()
    source_root: pathlib.Path | None = None


@dataclass(frozen=True)
class KbConfig:
    root: pathlib.Path
    name: str
    language: str
    source_root: pathlib.Path | None
    domains: dict[str, DomainConfig]
    routing_map_path: pathlib.Path | None
    lexicon: Lexicon
    link_template: str = ""
    tables_schema: pathlib.Path | None = None
    tables_db: pathlib.Path | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def page_path(self, page_key: str) -> pathlib.Path:
        return self.root / page_key

    def domain_of_page(self, page_key: str) -> str | None:
        for dom in self.domains.values():
            if page_key == dom.rel_root or page_key.startswith(dom.rel_root.rstrip("/") + "/"):
                return dom.name
        return None


def _resolve(base: pathlib.Path, value: Any) -> pathlib.Path | None:
    if value in (None, ""):
        return None
    path = pathlib.Path(os.path.expandvars(os.path.expanduser(str(value))))
    return (path if path.is_absolute() else base / path).resolve()


def find_kb_root(start: pathlib.Path | None = None) -> pathlib.Path | None:
    """Locate a knowledge base: ``$GDKB_KB``, then upward search for kb.yaml (also ``./kb``)."""
    env = os.environ.get("GDKB_KB")
    if env:
        return pathlib.Path(env).resolve()
    cur = (start or pathlib.Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / CONFIG_FILENAME).is_file():
            return candidate
        if (candidate / "kb" / CONFIG_FILENAME).is_file():
            return candidate / "kb"
    return None


def load_config(path: pathlib.Path | str | None = None) -> KbConfig:
    """Load ``kb.yaml`` from a directory, a file path, or by discovery."""
    if path is None:
        found = find_kb_root()
        if found is None:
            raise ConfigError("kb.yaml not found; pass --kb or set GDKB_KB")
        path = found
    path = pathlib.Path(path).resolve()
    cfg_file = path if path.is_file() else path / CONFIG_FILENAME
    if not cfg_file.is_file():
        raise ConfigError(f"{cfg_file} does not exist")
    root = cfg_file.parent
    data = loads(cfg_file.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{cfg_file}: top level must be a mapping")

    source_root = _resolve(root, data.get("source_root"))
    domains_raw = data.get("domains") or {}
    if not isinstance(domains_raw, dict) or not domains_raw:
        raise ConfigError(f"{cfg_file}: 'domains' must be a non-empty mapping")

    domains: dict[str, DomainConfig] = {}
    for name, spec in domains_raw.items():
        spec = spec or {}
        if not isinstance(spec, dict):
            raise ConfigError(f"domain '{name}' must be a mapping")
        kind = str(spec.get("kind") or "code")
        if kind not in DOMAIN_KINDS:
            raise ConfigError(f"domain '{name}': kind must be one of {DOMAIN_KINDS}")
        rel_root = str(spec.get("root") or name).strip("/").replace("\\", "/")
        hints = tuple(str(h).lower() for h in (spec.get("hints") or []) if str(h).strip())
        domains[str(name)] = DomainConfig(
            name=str(name),
            rel_root=rel_root,
            root=(root / rel_root).resolve(),
            description=str(spec.get("description") or ""),
            kind=kind,
            hints=hints,
            source_root=_resolve(root, spec.get("source_root")) or source_root,
        )

    language = str(data.get("language") or "en").lower()
    if language not in ("en", "zh"):
        raise ConfigError("language must be 'en' or 'zh'")

    lexicon_path = _resolve(root, data.get("lexicon") or "lexicon.yaml")
    routing_map = _resolve(root, data.get("routing_map") or "routing-map.yaml")
    tables = data.get("tables") or {}
    return KbConfig(
        root=root,
        name=str(data.get("name") or root.name),
        language=language,
        source_root=source_root,
        domains=domains,
        routing_map_path=routing_map if routing_map and routing_map.is_file() else None,
        lexicon=load_lexicon(lexicon_path),
        link_template=str(data.get("link_template") or ""),
        tables_schema=_resolve(root, tables.get("schema")) if isinstance(tables, dict) else None,
        tables_db=_resolve(root, tables.get("database")) if isinstance(tables, dict) else None,
        raw=data,
    )
