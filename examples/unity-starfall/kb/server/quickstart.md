---
title: Server quickstart 服务端入门
description: Map of the Starfall server - gateway, world services and the rule that the server owns combat and inventory.
tags: [quickstart, overview, 入门, 总览, server, gateway, world]
---

# Server quickstart 服务端入门

| Folder | Owns |
| --- | --- |
| `Server/Gateway` | login, one session per account, session tickets, resume |
| `Server/World` | ability resolution, inventory, loot |

## Where to start 从哪开始

- Login and duplicate logins: [Gateway login](gateway/login.md).
- Damage formula and cast validation: [Ability resolution](world/ability-resolution.md).
- Item grants, full bags and loot rolls: [Inventory and loot](world/inventory-and-loot.md).

## Ground rules 约定

- The world server is authoritative: client predictions are re-validated, never trusted.
- Balance numbers come from config tables (`AbilityDef`, `ItemDef`, `LootDrop`, `GameConstants`).
