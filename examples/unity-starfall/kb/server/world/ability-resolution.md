---
title: Ability resolution 技能结算与伤害公式
description: Authoritative cast validation (cooldown, energy, range tolerance) and the damage formula with armor mitigation and crits.
tags: [ability, damage, armor, crit, resolve, 技能结算, 伤害计算, 伤害公式, 暴击, 护甲]
---

# Ability resolution 技能结算与伤害公式

## Validation 校验

`AbilityResolver.Resolve` re-checks cooldown, energy and range; the range check adds `GameConstants.RangeTolerance` to absorb latency ([Resolve](repo://Server/World/AbilityResolver.cs#L21-L47)).
Rejections are sent back as `CastRejected`, which makes the client roll back its predicted cooldown.

## Damage formula 伤害公式

`damage = BaseDamage * (1 + Power / 100) * (1 - Armor / (Armor + ArmorCurveK))`, multiplied by `CritMultiplier` on a crit roll against `CritChance` ([ComputeDamage](repo://Server/World/AbilityResolver.cs#L49-L59)).

## Data-driven boundary 数据驱动边界

`BaseDamage`, `CritChance` (AbilityDef) and `ArmorCurveK`, `CritMultiplier`, `RangeTolerance` (GameConstants) are data-driven table values - use `kb_table_query` to read them.
