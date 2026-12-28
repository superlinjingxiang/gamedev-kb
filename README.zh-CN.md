# GameDevKB

**面向 Unity / Unreal 大型游戏项目、可直接给 AI Agent 使用的工程知识库工具链。**

[English](README.md)

团队里每个人都要查：程序、策划、QA，以及大家日常使用的 AI 编码 Agent（Codex、Claude Code、Cursor、Antigravity 等 MCP 客户端）。GameDevKB 把你写的（或自动生成的）Markdown 知识页变成一层毫秒级检索，像下面这样的问题一次就能得到答案：

- “断线重连的逻辑在哪？为什么重连失败会回到登录界面？”
- “技能释放到伤害结算的完整链路”：一次返回客户端 → 服务端 → 配置表的跨域流程。
- “哪张表配置了暴击率？物品 20003 被哪些表引用？”

每个回答都同时给出**最相关的知识章节**和 **`文件#L起-L止` 精确源码行号**，并附带 `confidence`（置信度）和 `next_action`（下一步指引）。知识库未收录该问题时，它会明确提示 Agent：**不要继续查知识库，直接去搜源码**。

```text
$ gdkb --kb examples/unity-starfall/kb route "断线重连失败为什么回到登录界面" --compact
confidence: medium   domain: client (route_lead)   1.67 ms
next: 部分匹配：把 top_sections 当线索，必要时用 kb_read 再看一个候选章节，然后到源码中确认。
routes: client-net(17.76), client-ui(4.69)
code:
  Assets/Scripts/Net/NetSession.cs#L66-L86  [query_claim 10.38]  -> client/networking/net-session.md#reconnect-断线重连
  Assets/Scripts/Net/MessageRouter.cs#L27-L36  [query_claim 6.89]  -> client/networking/net-session.md#message-dispatch-协议分发
```

## 为什么需要它

在大型游戏仓库里，通用的代码搜索和通用 RAG 往往会卡在下面这些地方：

| 痛点 | GameDevKB 的做法 |
| --- | --- |
| 几万个美术资源、生成目录和第三方 SDK 把代码淹没 | 引擎适配器内置 Unity（`Library/`、`*.meta`、序列化资产…）与 Unreal（`Intermediate/`、`*.uasset`…）的**扫描边界**模板，并解析 `.asmdef`、`.uproject`、`*.Build.cs`，自动生成路由草稿 |
| 大量行为由**配置表**驱动，搜代码根本搜不到 | **配置表模块**：把 xlsx/csv 按“主表 + 追加分表（append）+ 变体覆盖（override）”合并，物化成只读 SQLite，同时生成可检索的表结构页，支持跨表反查 ID |
| 团队黑话和中文提问搜不到英文代码 | 零依赖的**中英混合分词**（CJK bigram + 标识符拆分），可扩展的**同义词词典**（lexicon），以及每个模块的**路由别名** |
| 一个功能横跨客户端、服务端和数据 | **跨域流程（flows）**一次返回链路各侧的证据 |
| Agent 反复调用知识库，或者干脆全仓 grep | 检索响应直接内联最佳章节正文，并给出**置信度与 `next_action` 行动指引** |
| 知识页里的行号随代码修改而失效 | **代码索引**在无关改动后自动重定位行号（兼容 OpenWiki `repo-lines-v1` 指纹）；**校验器**（`gdkb verify --strict`）在 CI 中拦截坏链接、缺失文件、越界行号和过期索引 |

不依赖向量数据库，不需要 Embedding 模型，查询时也不调用大模型：检索全部在内存中完成，结果确定、可解释。核心**零第三方依赖**（Python ≥ 3.10），MCP 服务是可选扩展。

## 架构

```mermaid
flowchart LR
    subgraph 编写
        MD["Markdown 知识页<br/>(手写或 OpenWiki 生成)"]
        RM["routing-map.yaml<br/>路由、别名、跨域流程"]
        LX["lexicon.yaml<br/>同义词、团队黑话"]
        TB["Tables/*.xlsx、DataTable CSV"]
    end
    subgraph 构建
        IDX["gdkb index<br/>每个域的 code-index.json"]
        TBL["gdkb tables build<br/>tables.sqlite + 表结构页"]
        VER["gdkb verify / eval<br/>CI 质量门禁"]
    end
    subgraph 服务
        SNAP["内存快照<br/>(热更新)"]
        CLI["gdkb route / read"]
        MCP["MCP 服务<br/>kb_search、kb_read、<br/>kb_table_query、kb_status"]
    end
    MD --> IDX --> SNAP
    RM --> SNAP
    LX --> SNAP
    TB --> TBL --> SNAP
    SNAP --> CLI
    SNAP --> MCP --> AG["AI Agent / IDE"]
```

知识库按**域（domain）**平级拆分，例如 `client`、`server`、`tables`、`tools`。每个域是一个 Markdown 目录加上自动生成的 `code-index.json`。另有一份很小的 `routing-map.yaml`，负责把团队用语和源码路径前缀映射到知识页，并描述跨域链路。设计细节见 [docs/architecture.md](docs/architecture.md)。

## 快速开始

```bash
git clone https://github.com/superlinjingxiang/gamedev-kb.git && cd gamedev-kb
pip install -e ".[mcp]"                 # 或：uv sync

gdkb --kb examples/unity-starfall/kb tables build
gdkb --kb examples/unity-starfall/kb route "背包满了以后获得的物品去哪了"
gdkb --kb examples/unity-starfall/kb tables query --find-id 20003
gdkb --kb examples/unity-starfall/kb eval examples/unity-starfall/kb/evals.json
```

为自己的项目建一个知识库：

```bash
cd /path/to/YourGame                    # Unity 或 Unreal 工程根目录
gdkb init kb --language zh              # 自动识别引擎，按 asmdef / 模块生成路由草稿
gdkb scan . --scope                     # 看看默认扫描边界保留了多少文件
# 在 kb/client、kb/server … 下写知识页（见 docs/authoring.md）
gdkb --kb kb index && gdkb --kb kb verify
```

## 接入 Agent（MCP）

```bash
gdkb --kb /path/to/kb serve                                  # stdio，本机 Agent 使用
gdkb --kb /path/to/kb serve --transport http --host 0.0.0.0  # 共享 HTTP 服务 :8000/mcp（商业用途须另行获得许可）
```

| 客户端 | 配置 |
| --- | --- |
| Codex（`~/.codex/config.toml`） | `[mcp_servers.gamedevkb]`<br>`command = "gdkb"`<br>`args = ["--kb", "/path/to/kb", "serve"]` |
| Claude Code | `claude mcp add gamedevkb -- gdkb --kb /path/to/kb serve` |
| Cursor / Antigravity / 其他 | `{"mcpServers": {"gamedevkb": {"command": "gdkb", "args": ["--kb", "/path/to/kb", "serve"]}}}` |

再把 `gdkb agent-rules --language zh` 输出的触发规则加到 `AGENTS.md`、`CLAUDE.md` 或 IDE 规则里。这样 Agent 会在需要时调用知识库，并在返回 `low` 时直接转向代码搜索。部署、鉴权、审计日志和热更新见 [docs/mcp.md](docs/mcp.md)。

## 功能一览

- **检索**：`gdkb route` / `kb_search` 支持问句、源码路径和符号三种输入，自动选择知识域：路径匹配、显式域提示、表结构意图、领先路由、跨域流程保留全域。
- **精读**：`gdkb read` / `kb_read` 读取整页，或按锚点 / 标题读取某一节。
- **配置表**：`gdkb tables build|query` / `kb_table_query` 支持按主键查行、`where` 过滤（`Name~beacon; Level>=10`）、跨表 `find_id`、关键词搜索和枚举查询（[docs/tables.md](docs/tables.md)）。
- **引擎**：`gdkb scan` / `gdkb init` 支持 Unity（asmdef 依赖图、包、测试程序集）和 Unreal（`.uproject`、插件、`Build.cs` 依赖、Target），并附带默认扫描边界模板（[docs/engines.md](docs/engines.md)）。
- **质量门禁**：`gdkb verify`（CI 推荐加 `--strict`）检查 front matter、相对链接与锚点、`repo://` 文件与行号、路由表以及代码索引状态；`gdkb eval` 用你自己的问题集衡量域、页面、文件命中率和置信度校准（[docs/evaluation.md](docs/evaluation.md)）。
- **自动生成（可选）**：`gdkb openwiki <domain>` 安全地调用 [OpenWiki](https://www.npmjs.com/package/openwiki)：隔离镜像构建、增量更新、原子发布、自动重建索引（[docs/openwiki.md](docs/openwiki.md)）。

## 目录结构

```text
src/gamedevkb/     核心库与 CLI（路由、代码索引、配置表、校验、MCP 服务、引擎适配）
examples/          unity-starfall（Unity 客户端 + 服务端 + xlsx 配置表）与 unreal-starfall（UE5 + DataTable CSV）
docs/              架构、编写指南、配置表、MCP、引擎、OpenWiki、评测
tools/             leak_guard.py（提交前敏感信息扫描）、make_example_tables.py
tests/             pytest 测试（基于示例工程运行）
```

示例中的 “Starfall” 及其类名、表名均为虚构。

## 参与贡献

欢迎提交 Bug 报告、Issue 与使用反馈，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。本项目采用源码可见（source-available）许可而非 OSI 开源许可；如自愿提交补丁或 PR，须同意授予项目维护者对贡献内容的使用、修改及再许可权利。若内容源自私有项目，提交前请先配合私有黑名单运行 `python tools/leak_guard.py`。

## 许可证

[PolyForm Strict License 1.0.0](LICENSE) —— 源码可见（source-available），允许用于任何非商业目的（含个人研究、学习与业余项目）及条款定义的非商业组织（完整条款见 [LICENSE](LICENSE)）。未经维护者另行书面许可，禁止分发本软件、禁止修改或制作衍生作品，并禁止一切商业用途。

文档中提及的 Unity、Unreal Engine、OpenWiki 等第三方产品名称均为其各自所有者的商标；GameDevKB 为独立项目，与上述厂商无关联或背书关系。
