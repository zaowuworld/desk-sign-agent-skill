#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把状态同步 hook 安装到 WorkBuddy / MiniMax Code 配置（可重复执行，幂等）。

用法：
  python install_hooks.py                      # 家里电脑：WorkBuddy 默认槽位
  python install_hooks.py --slot wb            # 学校电脑：WorkBuddy 用 wb 槽位
  python install_hooks.py --slot mcode --mcode # 学校电脑：MiniMax Code 用 mcode 槽位
"""
import json
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
WORKSPACE = BASE.parent

SLOT = ""
MCODE = False
args = sys.argv[1:]
if "--slot" in args:
    i = args.index("--slot")
    if i + 1 < len(args):
        SLOT = "".join(ch for ch in args[i + 1] if ch.isalnum() or ch in "_-")
if "--mcode" in args:
    MCODE = True

SCRIPT = (BASE / "hook_status.py").as_posix()
COMMAND = '"' + sys.executable + '" "' + SCRIPT + '"' + (' --slot ' + SLOT if SLOT else '')

EVENTS = ["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "SessionEnd"]


def make_my_hook():
    return {"type": "command", "command": COMMAND, "timeout": 10}


def install_workbuddy(path):
    """WorkBuddy settings.json：覆盖本工具的事件，保留其它配置项。"""
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"SKIP (invalid json) {path}: {e}")
            return
        if ".workbuddy" in path.parts:
            bak = path.with_suffix(".json.bak")
            if not bak.exists():
                shutil.copy2(path, bak)
                print(f"backup -> {bak}")
    hooks = data.setdefault("hooks", {})
    for event in EVENTS:
        hooks[event] = [{"hooks": [make_my_hook()]}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"installed (workbuddy) -> {path}")


def install_mcode(path):
    """MiniMax Code ~/.minimax/hooks.json：Claude 兼容格式，顶层 enabled 必须为 true。"""
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"SKIP (invalid json) {path}: {e}")
            return
        bak = path.with_name(path.name + ".bak")
        if not bak.exists():
            shutil.copy2(path, bak)
            print(f"backup -> {bak}")
    data["enabled"] = True
    hooks = data.setdefault("hooks", {})
    my = make_my_hook()
    for event in EVENTS:
        arr = hooks.setdefault(event, [])
        # 幂等：移除先前由本脚本写入的条目，再追加最新命令
        arr[:] = [g for g in arr if not any(
            isinstance(h, dict) and "hook_status.py" in str(h.get("command", ""))
            for h in g.get("hooks", [])
        )]
        arr.append({"hooks": [my]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"installed (mcode) -> {path}")


if __name__ == "__main__":
    if MCODE:
        install_mcode(Path.home() / ".minimax" / "hooks.json")
    else:
        for t in (WORKSPACE / ".codebuddy" / "settings.json",
                  Path.home() / ".codebuddy" / "settings.json",
                  Path.home() / ".workbuddy" / "settings.json"):
            install_workbuddy(t)
