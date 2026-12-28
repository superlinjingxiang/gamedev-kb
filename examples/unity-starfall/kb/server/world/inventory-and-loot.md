---
title: Inventory and loot 物品发放与掉落
description: Server-owned inventory grants with stack limits, overflow to mailbox, sequenced deltas, and weighted loot group rolls.
tags: [inventory, item, grant, loot, drop, mailbox, 背包, 发放物品, 背包满, 掉落, 补给箱]
---

# Inventory and loot 物品发放与掉落

## Item grants 发放物品

`InventoryService.GrantAsync` checks each item against `ItemDef.MaxStack`, persists the inventory and pushes a sequenced `InventoryDelta` ([GrantAsync](repo://Server/World/InventoryService.cs#L23-L45)).
When the bag is full the overflow is mailed instead of dropped ([overflow](repo://Server/World/InventoryService.cs#L34-L38)).

## Loot rolls 掉落

`LootRoller.Roll(groupId)` always grants `Guaranteed` rows, then picks one weighted row from the rest ([Roll](repo://Server/World/LootRoller.cs#L17-L54)).
Loot is fully data-driven: designers edit `LootDrop` rows (query with `kb_table_query(table="LootDrop", where="GroupId=500")`).

## Client sync 客户端同步

Deltas are applied by the client mirror described in [Inventory mirror](../../client/gameplay/inventory-mirror.md).
