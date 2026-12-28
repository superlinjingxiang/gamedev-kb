---
title: Gateway login 网关登录与会话
description: Token validation, one session per account (newest login wins), session tickets with a short TTL and resume after disconnect.
tags: [login, gateway, session, ticket, resume, 登录, 顶号, 会话, 重连]
---

# Gateway login 网关登录与会话

## Login 登录校验

`LoginHandler.HandleAsync` validates the platform token, creates a session and asks the world directory for the player's shard ([HandleAsync](repo://Server/Gateway/LoginHandler.cs#L23-L42)).

## One session per account 顶号

The newest login wins: an existing session of the same account is closed with `logged_in_elsewhere` before the new one is created ([duplicate login](repo://Server/Gateway/LoginHandler.cs#L31-L36)).

## Resume after disconnect 会话恢复

Tickets live for two minutes so mobile clients can reconnect; `ResumeAsync` rebinds the ticket to the new connection or answers `session_expired` ([ResumeAsync](repo://Server/Gateway/LoginHandler.cs#L44-L52)).
The client half of this flow is in [Net session](../../client/networking/net-session.md#reconnect-断线重连).
