---
title: Inventory mirror 客户端背包同步
description: The client inventory is a read-only mirror of the server; sequenced deltas, gap detection and snapshot resync.
tags: [inventory, item, delta, snapshot, sync, 背包, 物品, 背包同步, 不同步]
---

# Inventory mirror 客户端背包同步

## Snapshot and deltas 快照与增量

`InventoryCache` never mutates locally. A full `InventorySnapshot` replaces all slots ([OnSnapshot](repo://Assets/Scripts/Gameplay/Inventory/InventoryCache.cs#L25-L33));
each `InventoryDelta` must carry `Seq == lastSeq + 1` and is applied slot by slot ([OnDelta](repo://Assets/Scripts/Gameplay/Inventory/InventoryCache.cs#L35-L55)).

## Gaps and resync 丢包与重新同步

If a delta arrives out of sequence (typically after a reconnect) the cache requests a new snapshot instead of guessing ([gap check](repo://Assets/Scripts/Gameplay/Inventory/InventoryCache.cs#L37-L42)).
"Bag shows wrong items" bugs are almost always a missing snapshot request on the server side; see [item grants](../../server/world/inventory-and-loot.md).
