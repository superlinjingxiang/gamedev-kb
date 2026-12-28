---
title: Net subsystem
description: Game-instance subsystem that owns the backend connection, its state machine and reconnect with backoff.
tags: [network, subsystem, reconnect, connection state, 断线重连, 网络]
---

# Net subsystem

## Lifetime 生命周期

`USFNetSubsystem` is a `UGameInstanceSubsystem`, so the connection survives map travel ([header](repo://Source/StarfallNet/Public/SFNetSubsystem.h#L18-L41)).

## Reconnect 断线重连

On socket close the subsystem retries up to 3 times with a growing delay; after that it goes `Offline` and the UI returns to the title screen ([HandleSocketClosed](repo://Source/StarfallNet/Private/SFNetSubsystem.cpp#L28-L43)).
Listen to `OnStateChanged` instead of polling `GetState()`.
