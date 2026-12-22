#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy Hook：实时同步 Agent 状态到桌面信息牌。

由 stdin 接收 hook JSON，按事件写 agent_status.json：
  UserPromptSubmit -> working（附带用户指令摘要）
  PreToolUse / PostToolUse -> 仅刷新心跳（保持 working）
  Stop              -> idle（3 秒后）
  SessionEnd        -> idle
始终输出 {"continue": true}，不干扰会话。
"""
import json
import os
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
# --slot NAME 用于同一台电脑上区分多个 Agent（如 WorkBuddy 与 MiniMax Code），
# 每个槽位有独立状态文件，避免互相覆盖。
SLOT = ""
for _i, _arg in enumerate(sys.argv):
    if _arg == "--slot" and _i + 1 < len(sys.argv):
        SLOT = "".join(ch for ch in sys.argv[_i + 1] if ch.isalnum() or ch in "_-")
        break
STATUS_FILE = BASE / ("agent_status_" + SLOT + ".json" if SLOT else "agent_status.json")
LOG_FILE = BASE / ("agent_log_" + SLOT + ".json" if SLOT else "agent_log.json")
MAX_LOG = 8


def append_log(state, text):
    """记录一条活动，保留最近 MAX_LOG 条。"""
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            logs = json.load(f)
        if not isinstance(logs, list):
            logs = []
    except Exception:
        logs = []
    logs.insert(0, {
        "state": state,
        "text": text,
        "time": time.strftime("%H:%M", time.localtime()),
    })
    tmp = LOG_FILE.with_name(LOG_FILE.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(logs[:MAX_LOG], f, ensure_ascii=False, indent=2)
    os.replace(tmp, LOG_FILE)


def load_status():
    try:
        with open(STATUS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save(payload):
    tmp = STATUS_FILE.with_name(STATUS_FILE.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATUS_FILE)


def main():
    try:
        # 强制 UTF-8：Windows 下 sys.stdin 默认 locale 编码会破坏中文指令
        raw = sys.stdin.buffer.read()
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        data = {}
    event = data.get("hook_event_name", "")
    now = time.time()

    if event == "UserPromptSubmit":
        prompt = str(data.get("prompt", "")).strip().replace("\n", " ")
        detail = (prompt[:48] + ("…" if len(prompt) > 48 else "")) if prompt else "正在处理任务"
        payload = {"state": "working", "detail": detail, "ts": now,
                   "idle_after": 0, "explicit": False,
                   "ts_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())}
        save(payload)
        append_log("working", detail)

    elif event in ("PreToolUse", "PostToolUse"):
        # 有工具活动 = 正在干活：刷新心跳并撤销待转空闲的计时
        cur = load_status()
        if cur.get("state") in ("working", "thinking", "idle"):
            cur["ts"] = now
            cur["idle_after"] = 0
            cur["state"] = "working"
            cur["ts_iso"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            save(cur)

    elif event == "Stop":
        # 安排 3 秒后转空闲：期间若又有工具活动会撤销。
        # 空闲同步从原来的 120 秒缩短到 3 秒。
        cur = load_status()
        cur["state"] = "working"
        cur["idle_after"] = now + 3
        cur["ts_iso"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        save(cur)
        append_log("idle", "完成响应")

    elif event == "SessionStart":
        # idle_after=now 使 derive_agent 立即判为空闲，避免新鲜心跳被误判为工作中
        save({"state": "idle", "detail": "等待指令", "ts": now, "idle_after": now,
              "explicit": False,
              "ts_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())})

    elif event == "SessionEnd":
        # 会话结束 = 空闲而非离线：心跳继续，PC 在线状态仍可判断
        save({"state": "idle", "detail": "等待指令", "ts": now, "idle_after": now,
              "explicit": False,
              "ts_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())})

    print(json.dumps({"continue": True}))


if __name__ == "__main__":
    main()
