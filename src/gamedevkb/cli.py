"""``gdkb`` command line interface."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any

from . import __version__

__all__ = ["main"]


def _print(data: Any, as_json: bool = True) -> None:
    if as_json:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(str(data) + "\n")


def _config(args: argparse.Namespace) -> Any:
    from .config import load_config

    return load_config(args.kb)


def _format_search(result: dict[str, Any]) -> str:
    if result.get("error"):
        return f"error: {result['error']} - {result.get('next_action', '')}"
    out = [
        f"confidence: {result['confidence']}   domain: {result['effective_domain']} ({result['routing_mode']})   {result['latency_ms']} ms",
        f"next: {result['next_action']}",
    ]
    if result["matched_routes"]:
        out.append("routes: " + ", ".join(f"{r['id']}({r['score']})" for r in result["matched_routes"]))
    for flow in result.get("flows") or []:
        out.append(f"flow: {flow['id']} -> {' / '.join(flow['domains'])}")
    if result["code_refs"]:
        out.append("code:")
        out += [f"  {r['ref']}  [{r['match_type']} {r['score']}]  -> {r['page']}#{r['anchor']}" for r in result["code_refs"]]
    if result["sections"]:
        out.append("sections:")
        out += [f"  {s['ref']}  ({s['score']}, cov {s['coverage']})  {s['excerpt'][:90]}" for s in result["sections"]]
    low = result.get("withheld")
    if low and (low.get("sections") or low.get("code_refs")):
        out.append("low-relevance candidates (do not trust): " + ", ".join(s["ref"] for s in low.get("sections", [])))
    return "\n".join(out)


def cmd_route(args: argparse.Namespace) -> int:
    from .router import search
    from .wiki import build_snapshot

    snap = build_snapshot(_config(args))
    result = search(
        snap,
        " ".join(args.query),
        domain=args.domain,
        path=args.path,
        symbol=args.symbol,
        limit=args.limit,
        max_refs=args.max_refs,
        include_section=not args.compact,
    )
    _print(result if args.json else _format_search(result), args.json)
    return 0 if not result.get("error") else 2


def cmd_read(args: argparse.Namespace) -> int:
    from .router import read_page
    from .wiki import build_snapshot

    result = read_page(build_snapshot(_config(args)), args.page, args.section or "")
    if args.json or result.get("error"):
        _print(result)
    else:
        _print(result["content"], False)
    return 0 if not result.get("error") else 2


def cmd_index(args: argparse.Namespace) -> int:
    from .codeindex import build_domain_index, write_code_index

    config = _config(args)
    unknown = [d for d in (args.domain or []) if d not in config.domains]
    if unknown:
        print(f"error: unknown domain(s) {', '.join(unknown)}; known: {', '.join(config.domains)}", file=sys.stderr)
        return 2
    domains = [config.domains[d] for d in args.domain] if args.domain else [d for d in config.domains.values() if d.kind == "code"]
    if args.claims_dir and len(domains) != 1:
        print("error: --claims-dir needs exactly one --domain", file=sys.stderr)
        return 2
    for dom in domains:
        index = build_domain_index(config, dom, pathlib.Path(args.claims_dir) if args.claims_dir else None)
        out = write_code_index(dom.root, index)
        st = index["stats"]
        ev = st["evidence"]
        print(f"{dom.name}: {st['pages']} pages, {st['claims']} claims, {st['files']} files -> {out.relative_to(config.root)} "
              f"(evidence exact={ev['exact']} relocated={ev['relocated']} stale={ev['stale']} missing={ev['missing']})")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from .verify import verify

    report = verify(_config(args), strict=args.strict, min_pages=args.min_pages)
    if args.json:
        _print(report.as_dict())
    else:
        for err in report.errors:
            print(f"ERROR   {err}")
        for warn in report.warnings:
            print(f"WARNING {warn}")
        print(("OK" if report.ok else "FAILED") + f"  {json.dumps(report.stats, ensure_ascii=False)}")
    return 0 if report.ok else 1


def cmd_tables_build(args: argparse.Namespace) -> int:
    from .tables.build import build_database, collect_tables, read_enums, write_tables_wiki
    from .tables.schema import load_schema

    config = _config(args)
    if config.tables_schema is None or not config.tables_schema.is_file():
        print("kb.yaml: tables.schema is not configured or missing", file=sys.stderr)
        return 2
    schema = load_schema(config.tables_schema)
    tables_domain = next((d for d in config.domains.values() if d.kind == "tables"), None)
    source_root = tables_domain.source_root if tables_domain else config.source_root
    db = config.tables_db or (config.root / ".gdkb" / "tables.sqlite")
    stats = build_database(schema, db, source_root, variant=args.variant, force=args.force)
    print(json.dumps(stats, ensure_ascii=False))
    if not args.no_wiki and tables_domain is not None:
        infos = collect_tables(schema, source_root)
        wiki = write_tables_wiki(schema, infos, read_enums(schema), tables_domain.root, config.root, tables_domain.name, source_root)
        print(json.dumps({"wiki": wiki}, ensure_ascii=False))
    return 0


def cmd_tables_query(args: argparse.Namespace) -> int:
    from .tables.query import TableStore, TableStoreUnavailable

    config = _config(args)
    store = TableStore(config.tables_db or (config.root / ".gdkb" / "tables.sqlite"))
    try:
        result = store.query(
            table=args.table or "",
            pk=args.pk or "",
            where=args.where or "",
            columns=args.cols or "",
            find_id=args.find_id or "",
            search=args.search or "",
            enum=args.enum or "",
            limit=args.limit,
        )
    except TableStoreUnavailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print(result)
    return 0 if not result.get("error") else 2


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        from .mcp_server import serve
    except ImportError:  # pragma: no cover
        print('the MCP server needs extra dependencies: pip install "gamedevkb[mcp]"', file=sys.stderr)
        return 2
    serve(args.kb, transport=args.transport, host=args.host, port=args.port, path=args.path,
          audit_log=pathlib.Path(args.audit_log) if args.audit_log else None)
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from .evals import evaluate, load_cases
    from .wiki import build_snapshot

    report = evaluate(build_snapshot(_config(args)), load_cases(pathlib.Path(args.cases)), k=args.k)
    if args.json:
        _print(report)
    else:
        print(f"cases {report['cases']}  passed {report['passed']}  pass_rate {report['pass_rate']}  metrics {report['metrics']}  latency {report['latency_ms']}")
        for fail in report["failures"]:
            print(f"  FAIL {fail['id']}: {fail['checks']} (confidence={fail['confidence']}, domain={fail['effective_domain']}, page={fail['top_page']})")
    return 0 if report["pass_rate"] >= args.min_pass_rate else 1


def cmd_scan(args: argparse.Namespace) -> int:
    from .adapters import scan_project
    from .ignore import IgnoreRules, scan_scope

    root = pathlib.Path(args.project).resolve()
    result = scan_project(root, args.engine)
    template = result.pop("ignore_template", "")
    if args.emit_ignore:
        pathlib.Path(args.emit_ignore).write_text(template, encoding="utf-8", newline="\n")
    if args.emit_routes:
        from .adapters import suggest_routes
        from .scaffold import routes_yaml

        routes = suggest_routes(result, args.domain)
        pathlib.Path(args.emit_routes).write_text("version: 1\n" + routes_yaml(routes) + "flows: []\n", encoding="utf-8", newline="\n")
    if args.scope:
        result["scope"] = scan_scope(root, IgnoreRules(template))
    _print(result)
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    from .scaffold import init_kb

    files = init_kb(
        pathlib.Path(args.target),
        name=args.name,
        language=args.language,
        project_root=pathlib.Path(args.project) if args.project else None,
        engine=args.engine,
        force=args.force,
    )
    for f in files:
        print(f"created {f}")
    print("next: write pages, then run `gdkb index` and `gdkb verify`")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    from .scaffold import AGENT_RULES

    print(AGENT_RULES.get(args.language, AGENT_RULES["en"]))
    return 0


def cmd_openwiki(args: argparse.Namespace) -> int:
    from .openwiki import OpenWikiError, dry_run, load_target, sync

    config = _config(args)
    try:
        if args.dry_run:
            _print(dry_run(load_target(config, args.domain)))
            return 0
        _print(sync(config, args.domain, mode=args.mode, fetch=not args.skip_fetch, model_id=args.model_id or ""))
    except OpenWikiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gdkb", description="GameDevKB - agent-ready game dev knowledge base")
    parser.add_argument("--version", action="version", version=f"gdkb {__version__}")
    parser.add_argument("--kb", default=None, help="knowledge base folder or kb.yaml (default: $GDKB_KB or upward search)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--kb", default=argparse.SUPPRESS, help="knowledge base folder or kb.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, **kwargs: Any) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[common], **kwargs)

    p = add("route", aliases=["search"], help="search the knowledge base")
    p.add_argument("query", nargs="*", default=[])
    p.add_argument("--domain", default="auto")
    p.add_argument("--path", default="")
    p.add_argument("--symbol", default="")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--max-refs", type=int, default=5)
    p.add_argument("--compact", action="store_true", help="do not inline section bodies")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_route)

    p = add("read", help="read a page or section")
    p.add_argument("page")
    p.add_argument("--section", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_read)

    p = add("index", help="build code-index.json for code domains")
    p.add_argument("--domain", action="append", help="domain name (repeatable); default: all code domains")
    p.add_argument("--claims-dir", default=None, help="OpenWiki .claims folder (default: <domain>/.claims)")
    p.set_defaults(func=cmd_index)

    p = add("verify", help="check pages, links, references, routing map and indexes")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--min-pages", type=int, default=0, help="fail when a domain has fewer pages")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_verify)

    tables_parser = add("tables", help="config table database and pages")
    tables = tables_parser.add_subparsers(dest="tables_command", required=True)
    p = tables.add_parser("build", parents=[common], help="materialize tables.sqlite and generate table pages")
    p.add_argument("--variant", default="", help="apply override layer for this variant")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-wiki", action="store_true")
    p.set_defaults(func=cmd_tables_build)
    p = tables.add_parser("query", parents=[common], help="query tables.sqlite")
    p.add_argument("--table")
    p.add_argument("--pk")
    p.add_argument("--where", help="e.g. 'Name~beacon; Level>=10'")
    p.add_argument("--cols", help="comma separated columns")
    p.add_argument("--find-id")
    p.add_argument("--search")
    p.add_argument("--enum")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_tables_query)

    p = add("serve", help="run the read-only MCP server")
    p.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--path", default="/mcp")
    p.add_argument("--audit-log", default=None)
    p.set_defaults(func=cmd_serve)

    p = add("eval", help="run retrieval evaluation cases")
    p.add_argument("cases")
    p.add_argument("-k", type=int, default=3)
    p.add_argument("--min-pass-rate", type=float, default=0.0)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_eval)

    p = add("scan", help="inspect a Unity / Unreal project and suggest routes")
    p.add_argument("project")
    p.add_argument("--engine", choices=["auto", "unity", "unreal", "generic"], default="auto")
    p.add_argument("--domain", default="client")
    p.add_argument("--emit-routes", default=None)
    p.add_argument("--emit-ignore", default=None)
    p.add_argument("--scope", action="store_true", help="count files inside the default scan boundary")
    p.set_defaults(func=cmd_scan)

    p = add("init", help="create a knowledge base skeleton")
    p.add_argument("target", nargs="?", default="kb")
    p.add_argument("--project", default=None, help="game project root (default: parent of target)")
    p.add_argument("--engine", choices=["auto", "unity", "unreal", "generic"], default="auto")
    p.add_argument("--name", default="")
    p.add_argument("--language", choices=["en", "zh"], default="en")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = add("agent-rules", help="print trigger rules for AGENTS.md / CLAUDE.md / IDE rules")
    p.add_argument("--language", choices=["en", "zh"], default="en")
    p.set_defaults(func=cmd_rules)

    p = add("openwiki", help="generate a domain with the OpenWiki CLI (optional)")
    p.add_argument("domain")
    p.add_argument("--mode", choices=["init", "update"], default="update")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-fetch", action="store_true")
    p.add_argument("--model-id", default="")
    p.set_defaults(func=cmd_openwiki)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (ValueError, FileExistsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
