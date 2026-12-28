"""Engine adapters: detect a project's engine layout and suggest knowledge base structure."""

from __future__ import annotations

import pathlib
from typing import Any

from . import unity, unreal

__all__ = ["detect_engine", "scan_project", "suggest_routes"]


def suggest_routes(scan_result: dict[str, Any], domain: str = "client") -> list[dict[str, Any]]:
    """Draft routing-map routes (one per assembly / module) for the scanned engine."""
    if scan_result.get("engine") == "unity":
        return unity.suggest_routes(scan_result, domain)
    if scan_result.get("engine") == "unreal":
        return unreal.suggest_routes(scan_result, domain)
    return []


def detect_engine(root: pathlib.Path) -> str:
    if unity.detect(root):
        return "unity"
    if unreal.detect(root):
        return "unreal"
    return "generic"


def scan_project(root: pathlib.Path, engine: str = "auto") -> dict[str, Any]:
    root = root.resolve()
    engine = detect_engine(root) if engine == "auto" else engine
    if engine == "unity":
        return unity.scan(root)
    if engine == "unreal":
        return unreal.scan(root)
    return {"engine": "generic", "root": str(root), "modules": [], "ignore_template": GENERIC_IGNORE}


GENERIC_IGNORE = """# Generic scan boundary: keep source code and contracts, drop generated and binary files
.git/
node_modules/
bin/
obj/
build/
dist/
*.png
*.jpg
*.jpeg
*.psd
*.tga
*.fbx
*.wav
*.mp3
*.ogg
*.zip
*.dll
*.so
*.exe
*.pdb
"""
