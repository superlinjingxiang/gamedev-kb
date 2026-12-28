from __future__ import annotations

import pathlib
import shutil

import pytest

from gamedevkb.config import KbConfig, load_config
from gamedevkb.wiki import Snapshot, build_snapshot

ROOT = pathlib.Path(__file__).resolve().parents[1]
UNITY_EXAMPLE = ROOT / "examples" / "unity-starfall"
UNREAL_EXAMPLE = ROOT / "examples" / "unreal-starfall"


@pytest.fixture(scope="session")
def unity_config() -> KbConfig:
    return load_config(UNITY_EXAMPLE / "kb")


@pytest.fixture(scope="session")
def unity_snapshot(unity_config: KbConfig) -> Snapshot:
    return build_snapshot(unity_config)


@pytest.fixture()
def unity_copy(tmp_path: pathlib.Path) -> pathlib.Path:
    """A writable copy of the Unity example project (kb + sources + tables)."""
    dest = tmp_path / "unity-starfall"
    shutil.copytree(UNITY_EXAMPLE, dest, ignore=shutil.ignore_patterns(".gdkb"))
    return dest
