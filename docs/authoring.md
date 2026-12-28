# Authoring guide

Good retrieval starts with pages that answer the questions people actually ask. This guide
explains how to write pages, the routing map and the lexicon.

## Pages

```markdown
---
title: Gateway login 网关登录与会话
description: Token validation, one session per account, session tickets and resume after disconnect.
tags: [login, gateway, session, ticket, 登录, 顶号, 会话, 重连]
---

# Gateway login 网关登录与会话

## One session per account 顶号

The newest login wins: an existing session is closed with `logged_in_elsewhere`
([duplicate login](repo://Server/Gateway/LoginHandler.cs#L31-L36)).
```

Guidelines:

- **One concept per page, one question per H2.** Sections are the unit of retrieval and of inline answers, so keep each H2 self-contained and roughly 5 to 30 lines long.
- **Bilingual headings and tags.** If your team asks in Chinese but code is English, put both in headings and `tags`. This is the cheapest recall boost there is.
- **Cite code with `repo://path#Lstart-Lend`.** The path is relative to `source_root` in `kb.yaml`. Each line that contains such a link becomes a claim in the code index. Links inside inline code spans are treated as examples and ignored.
- **State data-driven boundaries explicitly.** For example: *"Cooldowns are data-driven: they come from the `AbilityDef` table."* The router then sends agents to `kb_table_query` instead of letting them grep for a class that does not exist.
- **Write symptoms, not just structure.** Add a "Common problems" section in the words people use when something breaks, such as *"loading screen never hides"*.
- **Link related pages relatively** (`../runtime/asset-loading.md#ownership-scopes-资源归属`). `gdkb verify` checks both files and anchors.
- Keep one `quickstart.md` per domain. Questions with quickstart intent (`入门`, `overview`) boost these pages.

Anchors follow GitHub rules (lower case, spaces become `-`, punctuation dropped, CJK kept, and
duplicates get `-1`, `-2` suffixes), so links work on GitHub and GitLab as well.

## Routing map

```yaml
version: 1
routes:
  - id: client-net
    domain: client
    description: Connection lifecycle, login handshake, heartbeat, reconnect
    aliases: [断线重连, 心跳, 登录握手, 协议分发]   # team vocabulary, exact phrases
    search_terms: [session, reconnect, heartbeat]    # English tokens
    code_prefixes: [Assets/Scripts/Net/]             # path anchoring
    pages: [client/networking/net-session.md]        # globs allowed: client/net/*.md
flows:
  - id: login-to-world
    description: Client login -> gateway validation -> world entry
    aliases: [登录进游戏, 登录流程]
    steps:
      - {domain: client, routes: [client-net]}
      - {domain: server, routes: [server-login]}
```

- **Aliases** carry the most weight. Use the exact phrases colleagues type, including shorthand. Longer Chinese aliases also match partially (most of their bigrams present). Generic words listed in the lexicon's `generic_terms` count only a little.
- **code_prefixes** let a question that carries a file path (`kb_search(path=...)`) jump straight to the owning domain and pages.
- **Flows** describe chains that cross domains. When a flow matches, results include evidence from every step's domain, and the answer inlines one section from each side.
- Start with `gdkb init` or `gdkb scan --emit-routes`, which draft one route per asmdef or UE module. Then add aliases. Aim for dozens of routes, not hundreds.

## Lexicon

`lexicon.yaml` is merged onto [the built-in lexicon](../src/gamedevkb/data/lexicon.default.yaml):

```yaml
synonyms:
  - [跃迁, 切场景, warp]          # project jargon
  - [补给箱, 宝箱, loot crate]
generic_terms: [starfall]          # words that appear everywhere in your wiki
intents:
  table: [数值表]                  # extra cues for "this is a table question"
data_driven_cues: [配表驱动]
```

Set `replace_defaults: true` to ignore the built-in lexicon completely, for example in a
non-Chinese team.

## Workflow

```bash
gdkb --kb kb index            # rebuild code-index.json after editing pages
gdkb --kb kb verify           # broken links/anchors, missing repo:// files, out-of-date page list
gdkb --kb kb verify --strict  # CI gate: also fails on missing front matter, out-of-range lines, missing/stale evidence
gdkb --kb kb eval kb/evals.json --min-pass-rate 0.9
```

Commit pages, `code-index.json`, `routing-map.yaml`, `lexicon.yaml` and generated table pages.
Do not commit `.gdkb/` (the SQLite cache).
