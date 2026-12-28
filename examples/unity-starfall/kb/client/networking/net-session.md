---
title: Net session 连接、登录握手与断线重连
description: Client connection lifecycle - connect, login handshake, heartbeat, reconnect with session ticket, request/reply dispatch.
tags: [network, session, login, heartbeat, reconnect, opcode, rpc, 网络, 登录, 心跳, 断线重连, 协议]
---

# Net session 连接、登录握手与断线重连

## Login handshake 登录握手

`NetSession.LoginAsync` connects, sends `LoginRequest` and stores the session ticket from `LoginReply` ([LoginAsync](repo://Assets/Scripts/Net/NetSession.cs#L35-L55)).
The gateway side is documented in [gateway login](../../server/gateway/login.md).

## Heartbeat 心跳

While online the client sends a `Heartbeat` every 5 seconds from `Tick` ([Tick](repo://Assets/Scripts/Net/NetSession.cs#L57-L64)).

## Reconnect 断线重连

When the transport closes while online, the client retries up to 3 times with growing delays and sends `ResumeRequest` with the ticket ([OnTransportClosed](repo://Assets/Scripts/Net/NetSession.cs#L66-L86)).
If the gateway answers `session_expired` the client must return to the login screen - the server has already released the session.

## Message dispatch 协议分发

`MessageRouter` dispatches frames by opcode; requests carry a sequence number and time out after 10 seconds ([Request](repo://Assets/Scripts/Net/MessageRouter.cs#L27-L36), [Dispatch](repo://Assets/Scripts/Net/MessageRouter.cs#L38-L50)).
