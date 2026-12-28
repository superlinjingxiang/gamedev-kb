# Evaluation

Retrieval quality depends on the pages, routes and lexicon you write, so measure it with your own
questions.

```bash
gdkb --kb kb eval kb/evals.json              # summary + failures
gdkb --kb kb eval kb/evals.json --json       # full report
gdkb --kb kb eval kb/evals.json --min-pass-rate 0.9   # CI gate
```

## Case format

```json
[
  {"id": "dup-login", "query": "同一个账号在别处登录会怎样",
   "expect": {"domain": "server", "pages": ["server/gateway/login.md"],
              "files": ["Server/Gateway/LoginHandler.cs"], "confidence": ["high", "medium"]}},
  {"id": "table-field", "query": "哪张表配置了暴击率",
   "expect": {"domain": "tables", "tool": "kb_table_query"}},
  {"id": "path", "query": "", "path": "Assets/Scripts/UI/UIRouter.cs", "expect": {"confidence": ["high"]}},
  {"id": "negative", "query": "公司年会抽奖名单", "expect": {"confidence": ["low"]}}
]
```

| Expectation | Passes when |
| --- | --- |
| `domain` | it equals `effective_domain` or is in `answer_domains` |
| `pages` | any listed page appears in the returned top-k `sections` (`-k`, default 3); candidates withheld due to `low` confidence never count |
| `files` | any listed file appears in the returned top-k `code_refs`; withheld candidates never count |
| `confidence` | `confidence` is one of the allowed values |
| `tool: kb_table_query` | `data_driven` is `true` |

## Building a good set

- Collect real questions from chat history, onboarding notes and bug reports, and keep the original wording, jargon included.
- Cover every route at least once, every flow, a few path and symbol lookups, and table questions.
- Include **negative cases** (off-topic questions, uncovered systems, unindexed paths). A knowledge base that is confidently wrong costs more than one that says "low".
- When a case fails, prefer fixing the content (heading wording, tags, an alias, a synonym) over adding special cases.

The report includes p50 and p95 latency. On the examples, searches take about 1 ms in process.
