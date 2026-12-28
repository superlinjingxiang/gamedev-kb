# Generating domains with OpenWiki (optional)

Hand-written pages are usually sharpest, while large codebases benefit from an automated first draft
and periodic refreshes. GameDevKB includes an optional wrapper around the
[OpenWiki](https://www.npmjs.com/package/openwiki) CLI (`gdkb openwiki <domain>`).

```bash
npm install -g openwiki
export OPENWIKI_TELEMETRY_DISABLED=1            # plus your OpenWiki provider / model variables
gdkb --kb kb openwiki client --dry-run          # inspect scan-boundary file counts, 0 LLM calls
gdkb --kb kb openwiki client --mode init        # initial generation
gdkb --kb kb openwiki client                    # incremental refresh
```

## Configuration (`kb.yaml`)

```yaml
openwiki:
  language: en
  concurrency: 3
  domains:
    client:
      repo: https://git.example.com/studio/game-client.git   # or a local path
      branch: origin/main
      reference: ../../game-client                # optional local clone for faster git object sharing
      ignore: openwiki/client.openwikiignore      # start from `gdkb scan --emit-ignore`
      instructions: openwiki/client.INSTRUCTIONS.md
      workdir: ../.gdkb/openwiki/client
```

## How a sync works

- **Separate mirror checkout**: `gdkb openwiki` clones/fetches into `workdir` with `GIT_LFS_SKIP_SMUDGE=1` and checks out a detached HEAD, leaving developer checkouts untouched.
- **Incremental state**: before an `update` run, previously published pages and `<kb>/.state/<domain>/` (`.claims`, `.page-manifest.json`, `.last-update.json`) are copied into the mirror so unchanged pages short-circuit. If an unfinished `.run.json` queue is present, it resumes instead.
- **Completion check**: nothing is published unless the CLI exits 0, `.run.json` is gone, `.last-update.json` reports `status: "complete"`, and `gitHead` matches the checked-out commit.
- **Link normalization and indexing**: relative links that point outside the wiki into the source repo are converted to `repo://path#Lx-Ly` (or `link_template` URLs), `code-index.json` is built with an independent line-relocation implementation compatible with OpenWiki's `repo-lines-v1` evidence format, the target domain folder is swapped in via a staging directory, and the updated state is archived under `<kb>/.state/<domain>/`.

## Authoring tips for `INSTRUCTIONS.md`

- Request bilingual titles and tags when questions are asked in a different language from the code.
- Prefer one H2 per concrete developer question and note when behaviour is driven by config tables or assets.
- Point out high-value runtime folders vs legacy or third-party folders beyond the ignore rules.
