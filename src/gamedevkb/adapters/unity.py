"""Unity adapter: assembly definitions, packages and a sensible scan boundary."""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

__all__ = ["UNITY_IGNORE", "detect", "scan", "suggest_routes"]

UNITY_IGNORE = """# Unity scan boundary for knowledge base generation.
# Keep C# code, asmdefs, package manifests and docs; drop generated folders and binary assets.
Library/
Temp/
Obj/
Logs/
UserSettings/
Build/
Builds/
MemoryCaptures/
Recordings/
*.csproj
*.sln
*.meta
# Serialized assets are large YAML/binary blobs - document their contracts, not their bytes.
*.unity
*.prefab
*.asset
*.mat
*.anim
*.controller
*.overrideController
*.physicMaterial
*.shadergraph
*.vfx
*.playable
*.mask
*.spriteatlas
*.spriteatlasv2
# Binary media
*.png
*.jpg
*.jpeg
*.tga
*.psd
*.exr
*.hdr
*.tif
*.fbx
*.obj
*.blend
*.wav
*.mp3
*.ogg
*.bank
*.ttf
*.otf
*.mp4
*.bytes
*.dll
*.so
*.a
*.aar
*.jar
*.bundle
# Third-party code usually does not belong in a project wiki (remove if you own it)
Assets/Plugins/
"""

_VERSION_RE = re.compile(r"m_EditorVersion:\s*(\S+)")
_GUID_RE = re.compile(r"^guid:\s*([0-9a-f]{32})", re.M)


def detect(root: pathlib.Path) -> bool:
    return (root / "Assets").is_dir() and (root / "ProjectSettings").is_dir()


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _asmdef_kind(data: dict[str, Any], rel_dir: str) -> str:
    platforms = [p.lower() for p in data.get("includePlatforms") or []]
    defines = [d.upper() for d in data.get("defineConstraints") or []]
    optional = [o.lower() for o in data.get("optionalUnityReferences") or []]
    if "UNITY_INCLUDE_TESTS" in defines or "testassemblies" in optional or "/tests" in f"/{rel_dir.lower()}":
        return "test"
    if platforms == ["editor"]:
        return "editor"
    return "runtime"


def scan(root: pathlib.Path) -> dict[str, Any]:
    version = ""
    version_file = root / "ProjectSettings" / "ProjectVersion.txt"
    if version_file.is_file():
        match = _VERSION_RE.search(version_file.read_text(encoding="utf-8", errors="replace"))
        version = match.group(1) if match else ""

    asmdef_paths = sorted(p for base in ("Assets", "Packages") if (root / base).is_dir() for p in (root / base).rglob("*.asmdef"))
    guid_to_name: dict[str, str] = {}
    raw: list[tuple[pathlib.Path, dict[str, Any]]] = []
    for path in asmdef_paths:
        data = _load_json(path)
        if not data.get("name"):
            continue
        raw.append((path, data))
        meta = path.with_name(path.name + ".meta")
        if meta.is_file():
            match = _GUID_RE.search(meta.read_text(encoding="utf-8", errors="replace"))
            if match:
                guid_to_name[match.group(1)] = str(data["name"])

    modules: list[dict[str, Any]] = []
    for path, data in raw:
        rel_dir = path.parent.relative_to(root).as_posix()
        refs = []
        for ref in data.get("references") or []:
            ref = str(ref)
            refs.append(guid_to_name.get(ref[5:], ref) if ref.startswith("GUID:") else ref)
        modules.append(
            {
                "name": data["name"],
                "path": rel_dir,
                "kind": _asmdef_kind(data, rel_dir),
                "root_namespace": data.get("rootNamespace") or "",
                "references": refs,
                "cs_files": sum(1 for _ in path.parent.rglob("*.cs")),
            }
        )

    manifest = _load_json(root / "Packages" / "manifest.json")
    deps = manifest.get("dependencies") or {}
    return {
        "engine": "unity",
        "root": str(root),
        "engine_version": version,
        "modules": modules,
        "packages": sorted(deps),
        "local_packages": sorted(k for k, v in deps.items() if str(v).startswith("file:")),
        "ignore_template": UNITY_IGNORE,
    }


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name).lower()).strip("-")


def suggest_routes(scan_result: dict[str, Any], domain: str = "client") -> list[dict[str, Any]]:
    """One draft route per runtime/editor assembly; review and add aliases by hand."""
    routes = []
    for module in scan_result.get("modules", []):
        if module["kind"] == "test":
            continue
        tokens = [t for t in re.split(r"[.\-_]", module["name"]) if t]
        routes.append(
            {
                "id": f"{domain}-{_slug(module['name'])}",
                "domain": domain,
                "description": f"{module['name']} assembly ({module['kind']}, {module['cs_files']} C# files)",
                "aliases": [],
                "search_terms": [t.lower() for t in tokens],
                "code_prefixes": [module["path"].rstrip("/") + "/"],
                "pages": [],
            }
        )
    return routes
