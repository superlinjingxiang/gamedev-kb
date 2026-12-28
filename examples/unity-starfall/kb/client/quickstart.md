---
title: Client quickstart 客户端入门
description: Map of the Starfall Unity client - assemblies, boot order and where to look first.
tags: [quickstart, overview, 入门, 总览, client, unity, asmdef]
---

# Client quickstart 客户端入门

The client is split into four runtime assemblies plus tests:

| Assembly | Folder | Owns |
| --- | --- | --- |
| `Starfall.Core` | `Assets/Scripts/Core` | boot, scenes, assets, config tables |
| `Starfall.Net` | `Assets/Scripts/Net` | connection, login handshake, message dispatch |
| `Starfall.Gameplay` | `Assets/Scripts/Gameplay` | abilities, inventory mirror |
| `Starfall.UI` | `Assets/Scripts/UI` | panel stack and layers |

## Where to start 从哪开始

- Boot order and scene transitions: [Boot and scenes](architecture/boot-and-scenes.md).
- Loading and releasing assets: [Asset loading](runtime/asset-loading.md).
- Opening and closing panels: [UI router](ui/ui-router.md).
- Casting abilities: [Abilities](gameplay/abilities.md); server side lives in the server domain.
- Login, heartbeat and reconnect: [Net session](networking/net-session.md).

## Ground rules 约定

- The server is authoritative for combat and inventory; the client predicts and mirrors.
- Never call `SceneManager` directly; always go through `SceneFlow`.
- Numbers (damage, cooldowns, stack limits) live in config tables, not in code.
