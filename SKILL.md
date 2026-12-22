---
name: desk-sign-agent
description: 把本机 WorkBuddy 或 MiniMax Code 的实时工作状态上报到巴法云，显示在桌面信息牌上。当用户要求安装桌面信息牌状态上报、接入 deskagent 系列 topic、或给出 --uid / --topic 让它安装本技能时触发。
---

# 桌面信息牌 · Agent 状态上报

把当前 Agent 的工作状态、指令摘要与本机 PC 指标（CPU/内存/磁盘/开机时长）实时发到巴法云指定 topic，供手机上的桌面信息牌显示。零第三方依赖，Windows + Python 3.9+。

## 一句话安装

在本仓库根目录执行（把 UID 和 topic 换成实际值）：

- WorkBuddy：
  `python install.py --uid <巴法云UID> --topic deskagent2026school --agent workbuddy`
- MiniMax Code：
  `python install.py --uid <巴法云UID> --topic deskagent2026mcode --agent mcode`

安装器会自动完成：复制脚本到 `%USERPROFILE%\desk-sign-agent`、写 `config.json`、安装对应 Agent 的 hooks、写开机自启、启动后台发布器、检测 `bemfa.com:9501` 连通性。

## 规则

1. **一个 Agent 一个 topic**。巴法云每个 topic 只保留最新一条消息，多个 Agent 共用会互相覆盖。topic 仅字母数字，且必须先在巴法云控制台「MQTT 设备云」建好。
2. **同一台电脑装两个 Agent 时用不同 `--agent`**：WorkBuddy 写 `~/.workbuddy/settings.json`，MiniMax Code 写 `~/.minimax/hooks.json`（顶层 `enabled: true`）。安装器用 `--slot wb` / `--slot mcode` 隔离状态文件，不会冲突。
3. **不启动 HTTP 服务**：`publish_only.py` 只采集状态并发布，不占用 8765 端口。
4. **网络前提**：出站 TCP `bemfa.com:9501` 必须放行。若安装器报连通失败，先让网络管理员放行该端口；不要改用 HTTP 发布接口（实测不写入 getmsg）。
5. **勿把真实 UID 提交到公开仓库**：仓库内 `config.example.json` 使用占位符，真实 UID 只写在本机 `config.json`。

## 验证

给该 Agent 发一条消息，然后请求：

```
https://apis.bemfa.com/va/getmsg?uid=<UID>&topic=<TOPIC>&type=1
```

返回 `{"s":"w",...}` 表示正常；`s` 取值 `w`=工作中、`t`=思考中、`i`=空闲、`o`=离线。

## 文件说明

| 文件 | 作用 |
|---|---|
| `install.py` | 一键安装器 |
| `hook_status.py` | 状态钩子，由 `--slot` 区分槽位 |
| `install_hooks.py` | 写入 WorkBuddy / MiniMax Code 的 hook 配置 |
| `publish_only.py` | 纯发布器（复用 `server.py` 的采集与 MQTT 线程） |
| `server.py` | 状态采集、巴法云 MQTT 发布核心逻辑 |
| `config.example.json` | 配置模板 |

## 卸载

删除 `%USERPROFILE%\desk-sign-agent`、开机自启项 `desk-sign-agent.vbs`，并按 `install_hooks.py` 中 `hook_status.py` 关键字清除对应 hook 条目。
