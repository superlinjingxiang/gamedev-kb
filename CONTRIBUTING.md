# Contributing

Bug reports, issues, and feedback are welcome. GameDevKB aims to stay small, dependency-free at its core, and easy to explain.

## License & Contributions

GameDevKB is **source-available** under the [PolyForm Strict License 1.0.0](LICENSE) — it is **not** OSI open-source software. Under that license, you may use the software for noncommercial purposes (including personal study, research, and hobby projects) and noncommercial organizations; distributing the software, making modifications or derivative works, and any commercial use require separate written permission.

Because the license does not grant general modification or redistribution rights, please open an issue to discuss ideas before preparing code changes. By voluntarily submitting any patch, pull request, or other contribution to this repository, you confirm that you have the right to submit it and agree to grant the GameDevKB maintainers a perpetual, worldwide, royalty-free, irrevocable license to use, reproduce, modify, distribute, and relicense your contribution as part of the project (including under commercial or future license terms).

## Development

```bash
uv sync                      # or: pip install -e ".[mcp]" pytest ruff mypy
uv run pytest
uv run ruff check src tests tools
uv run mypy
for kb in examples/unity-starfall/kb examples/unreal-starfall/kb; do
  uv run gdkb --kb $kb verify --strict && uv run gdkb --kb $kb eval $kb/evals.json --min-pass-rate 1.0
done
```

## Guidelines

- **Core stays stdlib-only.** Only `gamedevkb.mcp_server` imports optional packages (`mcp`, `starlette`, `uvicorn`), and `cli.py` imports `mcp_server` only when `gdkb serve` runs, so every other command works with zero third-party packages.
- **No vocabulary in code.** Words belong in the lexicon (`src/gamedevkb/data/lexicon.default.yaml`) or in a project lexicon. Keep built-in lexicon entries engine-neutral and widely used.
- **Changes to ranking need evidence.** Add or adjust eval cases in the examples and keep them at 100%. Explain the effect in the PR.
- **Examples are fictional.** Do not add code, names, tables or screenshots from real projects.
- After editing example code, update the cited line ranges and run `gdkb index`. After editing `tools/make_example_tables.py`, regenerate the tables and run `gdkb tables build`.

## Keeping private data out

Before you contribute anything derived from internal work:

1. Keep a private denylist **outside** the repository (default `~/.gamedevkb-denylist.txt`): project code names, company and team names, internal hosts, module prefixes, colleagues' names. Lines prefixed with `soft:` only produce review warnings.
2. Run `python tools/leak_guard.py` (or install the pre-commit hook: `pre-commit install`). It also scans file paths, the XML inside Office files and your git identity.
3. Set a public identity for this repository: `git config user.name "..."` and `git config user.email "...@users.noreply.github.com"`.
