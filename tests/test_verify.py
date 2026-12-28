from __future__ import annotations

import pathlib

from gamedevkb.codeindex import build_domain_index, write_code_index
from gamedevkb.config import load_config
from gamedevkb.verify import verify


def test_examples_verify_clean(unity_config) -> None:  # type: ignore[no-untyped-def]
    report = verify(unity_config, strict=True)
    assert report.ok, report.errors
    assert report.stats["repo_refs"] > 20


def test_detects_broken_links_refs_and_stale_index(unity_copy: pathlib.Path) -> None:
    page = unity_copy / "kb" / "client" / "ui" / "ui-router.md"
    page.write_text(
        page.read_text(encoding="utf-8")
        + "\n## Extra\n\nSee [missing](nope.md), [bad anchor](#nowhere) and [code](repo://Assets/Nope.cs#L1-L2).\n",
        encoding="utf-8",
    )
    (unity_copy / "kb" / "client" / "new-page.md").write_text("---\ntitle: New\n---\n# New\n", encoding="utf-8")
    report = verify(load_config(unity_copy / "kb"))
    text = "\n".join(report.errors)
    assert "broken link 'nope.md'" in text
    assert "anchor '#nowhere' not found" in text
    assert "repo://Assets/Nope.cs does not exist" in text
    assert "code-index.json is out of date" in text
    assert any("title and description" in w for w in report.warnings)


def test_reindex_fixes_stale_index(unity_copy: pathlib.Path) -> None:
    (unity_copy / "kb" / "client" / "extra.md").write_text(
        "---\ntitle: Extra\ndescription: d\n---\n# Extra\n\n## Part\n\nBoot again ([b](repo://Assets/Scripts/Core/Boot/GameBootstrap.cs#L18-L20)).\n",
        encoding="utf-8",
    )
    config = load_config(unity_copy / "kb")
    write_code_index(config.domains["client"].root, build_domain_index(config, config.domains["client"]))
    assert verify(load_config(unity_copy / "kb")).ok


def test_routing_map_errors(unity_copy: pathlib.Path) -> None:
    rm = unity_copy / "kb" / "routing-map.yaml"
    rm.write_text(
        rm.read_text(encoding="utf-8")
        + "\n  - id: broken-flow\n    steps:\n      - domain: client\n        routes: [no-such-route]\n",
        encoding="utf-8",
    )
    text = rm.read_text(encoding="utf-8").replace("pages: [server/gateway/login.md]", "pages: [server/gateway/gone.md]")
    rm.write_text(text, encoding="utf-8")
    report = verify(load_config(unity_copy / "kb"))
    joined = "\n".join(report.errors)
    assert "unknown route 'no-such-route'" in joined
    assert "missing page 'server/gateway/gone.md'" in joined
