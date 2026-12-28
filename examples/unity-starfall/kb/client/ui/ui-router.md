---
title: UI router 界面栈与弹窗
description: How panels open and close on layers (HUD, Window, Popup, Toast), back navigation and panel lifecycle rules.
tags: [ui, panel, popup, window, layer, back, 界面, 弹窗, 面板, 返回键, 界面栈]
---

# UI router 界面栈与弹窗

## Layers and opening panels 层级与打开

`UIRouter.Open` instantiates a panel under its layer root ([Open](repo://Assets/Scripts/UI/UIRouter.cs#L17-L30)).
Opening a **Window** hides the previous Window; **Popup** and **Toast** stack on top without hiding anything.

## Closing and back navigation 关闭与返回键

- `Close(panel)` removes it from the stack, calls `OnClose`, destroys it and re-shows the top Window ([Close](repo://Assets/Scripts/UI/UIRouter.cs#L32-L41)).
- `Back()` closes the top-most panel whose `Closable` flag is set; non-closable panels (e.g. the HUD) are skipped ([Back](repo://Assets/Scripts/UI/UIRouter.cs#L43-L54)).

## Panel lifecycle 面板生命周期

Panels derive from `PanelBase` and override `OnOpen(args)` / `OnClose()` ([PanelBase](repo://Assets/Scripts/UI/PanelBase.cs#L16-L31)).
Panels are destroyed, not pooled, so every event subscribed in `OnOpen` **must** be removed in `OnClose`,
otherwise closed panels keep receiving events (a common source of null reference exceptions).
