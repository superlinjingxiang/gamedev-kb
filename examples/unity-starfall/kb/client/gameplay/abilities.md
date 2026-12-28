---
title: Abilities (client) 技能释放与预测
description: Client-side ability casting - predictive cooldown, energy and range checks, cast request and rollback on rejection.
tags: [ability, skill, cast, cooldown, energy, prediction, 技能, 技能释放, 冷却, 能量, 预测]
---

# Abilities (client) 技能释放与预测

## Predictive checks 客户端预判

`AbilityRunner.TryCast` looks up the ability in the `AbilityDef` table and checks, in order: unknown id, cooldown, energy, range ([TryCast](repo://Assets/Scripts/Gameplay/Combat/AbilityRunner.cs#L25-L49)).
These checks only give instant feedback - the server re-validates everything in [ability resolution](../../server/world/ability-resolution.md).

## Sending the cast 发起释放

On success the client starts the cooldown locally, plays the cast animation (`AnimationKey`) and sends `CastRequest` ([send](repo://Assets/Scripts/Gameplay/Combat/AbilityRunner.cs#L45-L48)).

## Server rejection and rollback 服务端拒绝与回滚

If the server answers `CastRejected` (stale energy, cooldown drift), the predicted cooldown is reset ([OnCastRejected](repo://Assets/Scripts/Gameplay/Combat/AbilityRunner.cs#L51-L55)).
A unit test covers the local cooldown rule ([test](repo://Assets/Tests/Editor/AbilityRunnerTests.cs#L8-L14)).

## Data-driven boundary 数据驱动边界

Cooldowns, energy cost, range and damage are data-driven: they come from the `AbilityDef` table, not from code. Query the row with `kb_table_query(table="AbilityDef", pk="<id>")`.
