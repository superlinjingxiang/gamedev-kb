---
title: Boot and scene transitions 启动与跃迁
description: Client boot order (tables -> services -> first scene) and how warps load, unload and release scenes.
tags: [boot, bootstrap, startup, scene, warp, loading screen, 启动流程, 跃迁, 切场景, 加载界面]
---

# Boot and scene transitions 启动与跃迁

## Boot order 启动顺序

`GameBootstrap` is the only entry point and runs once per process in the Boot scene.

1. Load every config table; on failure show the fatal error screen and stop ([GameBootstrap.Start](repo://Assets/Scripts/Core/Boot/GameBootstrap.cs#L18-L29)).
2. Register services in dependency order: tables, `AssetLoader`, `SceneFlow` ([service registration](repo://Assets/Scripts/Core/Boot/GameBootstrap.cs#L31-L35)).
3. Enter the first scene through `SceneFlow.WarpTo` ([first warp](repo://Assets/Scripts/Core/Boot/GameBootstrap.cs#L37-L38)).

Services are disposed in `OnApplicationQuit` ([shutdown](repo://Assets/Scripts/Core/Boot/GameBootstrap.cs#L41-L44)).
Table loading itself is described in [Asset loading](../runtime/asset-loading.md#config-tables-配置表加载).

## Warp sequence 跃迁流程

A "warp" is the team's word for a scene transition. `SceneFlow.WarpTo` ([WarpTo](repo://Assets/Scripts/Core/Scenes/SceneFlow.cs#L24-L50)):

- ignores a second warp while one is running (logs a warning instead of queueing);
- shows the loading screen, then releases the previous scene's asset scope and unloads it ([release + unload](repo://Assets/Scripts/Core/Scenes/SceneFlow.cs#L36-L40));
- loads the next scene additively and makes it active ([load](repo://Assets/Scripts/Core/Scenes/SceneFlow.cs#L42-L44));
- hides the loading screen and raises `WarpCompleted` ([complete](repo://Assets/Scripts/Core/Scenes/SceneFlow.cs#L46-L49)).

## Common problems 常见问题

- **Loading screen never hides** - an exception during `LoadSceneAsync` leaves `_busy` true; later warps are ignored. Check the log for the first warp error.
- **Memory grows after each warp** - assets were loaded without a scope or with the wrong scope name; see [ownership scopes](../runtime/asset-loading.md#ownership-scopes-资源归属).
