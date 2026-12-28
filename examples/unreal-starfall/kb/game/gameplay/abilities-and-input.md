---
title: Abilities and input
description: Enhanced Input actions bound to ability slots, server-authoritative activation, DataTable rows and replicated cooldowns.
tags: [ability, input, enhanced input, slot, cooldown, replication, rpc, 技能, 按键绑定, 冷却, 同步]
---

# Abilities and input

## Input binding 按键绑定

`ASFPlayerController` adds the mapping context on the owning client only ([BeginPlay](repo://Source/Starfall/Private/SFPlayerController.cpp#L7-L19))
and binds each `AbilitySlotActions[i]` to `HandleAbilitySlot(i)` ([SetupInputComponent](repo://Source/Starfall/Private/SFPlayerController.cpp#L21-L30)).

## Activation on the server 服务端激活

`UAKAbilityComponent::TryActivateSlot` forwards to the `ServerActivateSlot` RPC unless the caller already has authority ([TryActivateSlot](repo://Plugins/AbilityKit/Source/AbilityKit/Private/AKAbilityComponent.cpp#L10-L19)).
The server looks up the slot's `DT_Weapons` row, ignores the request while cooling down and stores the new cooldown end time ([ServerActivateSlot](repo://Plugins/AbilityKit/Source/AbilityKit/Private/AKAbilityComponent.cpp#L21-L40)).

## Cooldown replication 冷却同步

`CooldownEndTimes` replicates to the owner only (`COND_OwnerOnly`) and drives the cooldown UI ([replication](repo://Plugins/AbilityKit/Source/AbilityKit/Private/AKAbilityComponent.cpp#L42-L46)).

## Data-driven boundary 数据驱动边界

Damage, fire rate and cooldown are data-driven `DT_Weapons` values (`FAKWeaponRow`, [row struct](repo://Plugins/AbilityKit/Source/AbilityKit/Public/AKAbilityComponent.h#L8-L19)); query them with `kb_table_query(table="DT_Weapons")`.
