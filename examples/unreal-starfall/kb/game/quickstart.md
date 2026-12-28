---
title: Game quickstart
description: Module layout of the Starfall UE5 project, Build.cs dependency direction and where gameplay, abilities and networking live.
tags: [quickstart, overview, modules, build.cs, plugin, 入门, 模块依赖]
---

# Game quickstart

| Module | Path | Depends on |
| --- | --- | --- |
| `Starfall` (game) | `Source/Starfall` | Engine, EnhancedInput, AbilityKit, StarfallNet |
| `StarfallNet` | `Source/StarfallNet` | Engine, Sockets |
| `AbilityKit` (plugin) | `Plugins/AbilityKit` | Engine, GameplayTags, NetCore |

## Dependency direction 模块依赖方向

The game module depends on the plugin and the networking module privately, never the reverse ([Starfall.Build.cs](repo://Source/Starfall/Starfall.Build.cs#L9-L11)).
`AbilityKit` must stay game-agnostic: it only knows `FAKWeaponRow` and data tables ([AbilityKit.Build.cs](repo://Plugins/AbilityKit/Source/AbilityKit/AbilityKit.Build.cs#L8-L9)).

## Where to look 从哪开始

- Input and abilities: [Abilities and input](gameplay/abilities-and-input.md).
- Backend connection: [Net subsystem](networking/net-subsystem.md).
- Weapon numbers: the tables domain (`DT_Weapons`).
