---
title: Asset loading 资源加载与释放
description: Addressables wrapper with reference counts and per-scene ownership scopes; config table loading at boot.
tags: [asset, addressables, memory, leak, release, 资源加载, 资源释放, 内存泄漏, config tables]
---

# Asset loading 资源加载与释放

## Loading assets 加载接口

All runtime loads go through `AssetLoader.LoadAsync<T>(address, scope)` ([LoadAsync](repo://Assets/Scripts/Core/Assets/AssetLoader.cs#L20-L39)).
A failed load is logged, the handle is released immediately and `null` is returned - callers must handle `null`.

## Ownership scopes 资源归属

Every handle belongs to a scope, usually the scene name. `ReleaseScope(scope)` releases all handles of that scope ([ReleaseScope](repo://Assets/Scripts/Core/Assets/AssetLoader.cs#L41-L52)),
and `SceneFlow` calls it for the previous scene on every warp, so a correct scope means no leak across warps.
UI panels that outlive a scene should use the `"global"` scope and release it explicitly.

## Config tables 配置表加载

`TableRegistry.LoadAllAsync` reads every exported table blob listed in the manifest ([LoadAllAsync](repo://Assets/Scripts/Core/Tables/TableRegistry.cs#L17-L31)).
Appended split files are merged by the exporter, so runtime code only sees merged tables. For the actual rows, ids and fields use the tables domain (data-driven: query with `kb_table_query`).
