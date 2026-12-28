from __future__ import annotations

import pathlib

from gamedevkb.adapters import detect_engine, scan_project
from gamedevkb.adapters.unity import UNITY_IGNORE, suggest_routes
from gamedevkb.adapters.unreal import UNREAL_IGNORE, parse_build_cs
from gamedevkb.ignore import IgnoreRules, scan_scope

from .conftest import UNITY_EXAMPLE, UNREAL_EXAMPLE


def test_unity_scan() -> None:
    assert detect_engine(UNITY_EXAMPLE) == "unity"
    result = scan_project(UNITY_EXAMPLE)
    assert result["engine_version"] == "6000.0.30f1"
    modules = {m["name"]: m for m in result["modules"]}
    assert modules["Starfall.Gameplay"]["references"] == ["Starfall.Core", "Starfall.Net"]
    assert modules["Starfall.Tests"]["kind"] == "test"
    assert "com.unity.addressables" in result["packages"]
    routes = suggest_routes(result)
    assert {r["id"] for r in routes} >= {"client-starfall-core", "client-starfall-ui"}
    assert all(not r["id"].endswith("tests") for r in routes)


def test_unreal_scan() -> None:
    assert detect_engine(UNREAL_EXAMPLE) == "unreal"
    result = scan_project(UNREAL_EXAMPLE)
    modules = {m["name"]: m for m in result["modules"]}
    assert modules["Starfall"]["private_dependencies"] == ["AbilityKit", "StarfallNet"]
    assert modules["StarfallNet"]["loading_phase"] == "PreDefault"
    assert modules["AbilityKit"]["owner"] == "AbilityKit"
    assert result["plugins"][0]["friendly_name"] == "Ability Kit"
    assert result["enabled_engine_plugins"] == ["EnhancedInput"]
    assert result["targets"] == ["Starfall"]


def test_parse_build_cs_handles_add_and_comments() -> None:
    text = """
    PublicDependencyModuleNames.AddRange(new string[] { "Core", "Engine" });
    // PrivateDependencyModuleNames.Add("Commented");
    /* PrivateDependencyModuleNames.AddRange(
         new string[] { "BlockCommented" }); */
    PrivateDependencyModuleNames.Add("Slate");
    PublicIncludePathModuleNames.Add("Ignored");
    """
    assert parse_build_cs(text) == {"public": ["Core", "Engine"], "private": ["Slate"]}


def test_ignore_rules_semantics() -> None:
    rules = IgnoreRules(["Library/", "*.meta", "/Build/", "Plugins/**/Binaries/", "Assets/Plugins/", "!Assets/Plugins/Keep.cs"])
    assert rules.ignored("Library/x/y.cs")
    assert rules.ignored("Assets/a.png.meta")
    assert rules.ignored("Build/out.txt") and not rules.ignored("Source/Build/x.cs")
    assert rules.ignored("Plugins/A/B/Binaries/x.dll")
    assert not rules.ignored("Assets/Scripts/A.cs")
    assert rules.ignored("Assets/Plugins/Other.cs")


def test_default_ignore_templates_keep_code(tmp_path: pathlib.Path) -> None:
    unity = IgnoreRules(UNITY_IGNORE)
    assert not unity.ignored("Assets/Scripts/UI/UIRouter.cs")
    assert unity.ignored("Assets/Art/hero.fbx") and unity.ignored("Library/PackageCache/a.cs")
    unreal = IgnoreRules(UNREAL_IGNORE)
    assert not unreal.ignored("Source/Starfall/Private/SFPlayerController.cpp")
    assert unreal.ignored("Content/Maps/Moon.umap") and unreal.ignored("Intermediate/Build/x.h")
    assert not unreal.ignored("Content/Data/DT_Weapons.csv")
    scope = scan_scope(UNITY_EXAMPLE, unity)
    assert scope["included_files"] > 10
