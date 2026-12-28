"""Unreal Engine adapter: .uproject modules, plugins, Build.cs dependencies and scan boundary."""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

__all__ = ["UNREAL_IGNORE", "detect", "parse_build_cs", "scan", "suggest_routes"]

UNREAL_IGNORE = """# Unreal Engine scan boundary for knowledge base generation.
# Keep C++/C# build rules, config ini and exported data tables; drop generated and binary content.
Binaries/
Intermediate/
DerivedDataCache/
Saved/
.vs/
.idea/
Plugins/**/Binaries/
Plugins/**/Intermediate/
ThirdParty/
*.sln
*.uasset
*.umap
*.ubulk
*.uexp
*.pak
*.utoc
*.ucas
*.png
*.jpg
*.tga
*.psd
*.exr
*.fbx
*.wav
*.mp3
*.ogg
*.bank
*.dll
*.pdb
*.lib
*.exe
"""

_DEPS_RE = re.compile(
    r"(Public|Private)(DependencyModuleNames|IncludePathModuleNames)\s*\.\s*(AddRange|Add)\s*\((.*?)\)\s*;",
    re.S,
)
_STR_RE = re.compile(r'"([^"]+)"')


def detect(root: pathlib.Path) -> bool:
    return any(root.glob("*.uproject"))


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def parse_build_cs(text: str) -> dict[str, list[str]]:
    """Extract module dependency lists from a ``*.Build.cs`` file."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    deps: dict[str, list[str]] = {"public": [], "private": []}
    for match in _DEPS_RE.finditer(text):
        if match.group(2) != "DependencyModuleNames":
            continue
        bucket = deps[match.group(1).lower()]
        for name in _STR_RE.findall(match.group(4)):
            if name not in bucket:
                bucket.append(name)
    return deps


def _modules_under(root: pathlib.Path, source_dir: pathlib.Path, owner: str) -> list[dict[str, Any]]:
    modules: list[dict[str, Any]] = []
    if not source_dir.is_dir():
        return modules
    for build in sorted(source_dir.rglob("*.Build.cs")):
        name = build.name[: -len(".Build.cs")]
        deps = parse_build_cs(build.read_text(encoding="utf-8", errors="replace"))
        module_dir = build.parent
        modules.append(
            {
                "name": name,
                "owner": owner,
                "path": module_dir.relative_to(root).as_posix(),
                "public_dependencies": deps["public"],
                "private_dependencies": deps["private"],
                "cpp_files": sum(1 for p in module_dir.rglob("*") if p.suffix in (".cpp", ".h", ".hpp")),
            }
        )
    return modules


def scan(root: pathlib.Path) -> dict[str, Any]:
    uproject = next(iter(sorted(root.glob("*.uproject"))), None)
    project = _load_json(uproject) if uproject else {}
    declared = {m.get("Name"): m for m in project.get("Modules") or [] if isinstance(m, dict)}
    modules = _modules_under(root, root / "Source", owner="project")
    for module in modules:
        spec = declared.get(module["name"]) or {}
        module["type"] = spec.get("Type", "")
        module["loading_phase"] = spec.get("LoadingPhase", "")
    plugins: list[dict[str, Any]] = []
    plugins_dir = root / "Plugins"
    if plugins_dir.is_dir():
        for uplugin in sorted(plugins_dir.rglob("*.uplugin")):
            if any(part in ("Binaries", "Intermediate") for part in uplugin.parts):
                continue
            data = _load_json(uplugin)
            plugin_modules = _modules_under(root, uplugin.parent / "Source", owner=uplugin.stem)
            plugins.append(
                {
                    "name": uplugin.stem,
                    "friendly_name": data.get("FriendlyName", uplugin.stem),
                    "path": uplugin.parent.relative_to(root).as_posix(),
                    "category": data.get("Category", ""),
                    "modules": [m["name"] for m in plugin_modules],
                }
            )
            modules.extend(plugin_modules)
    targets = sorted(p.name[: -len(".Target.cs")] for p in (root / "Source").glob("*.Target.cs")) if (root / "Source").is_dir() else []
    project_plugin_names = {p["name"] for p in plugins}
    return {
        "engine": "unreal",
        "root": str(root),
        "project": uproject.name if uproject else "",
        "engine_version": str(project.get("EngineAssociation", "")),
        "targets": targets,
        "modules": modules,
        "plugins": plugins,
        "enabled_engine_plugins": sorted(
            p.get("Name", "")
            for p in project.get("Plugins") or []
            if isinstance(p, dict) and p.get("Enabled") and p.get("Name", "") not in project_plugin_names
        ),
        "ignore_template": UNREAL_IGNORE,
    }


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name).lower()).strip("-")


def suggest_routes(scan_result: dict[str, Any], domain: str = "client") -> list[dict[str, Any]]:
    routes = []
    for module in scan_result.get("modules", []):
        tokens = [t.lower() for t in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", module["name"])]
        routes.append(
            {
                "id": f"{domain}-{_slug(module['name'])}",
                "domain": domain,
                "description": f"{module['name']} module ({module['owner']}, {module['cpp_files']} C++ files)",
                "aliases": [],
                "search_terms": tokens,
                "code_prefixes": [module["path"].rstrip("/") + "/"],
                "pages": [],
            }
        )
    return routes
