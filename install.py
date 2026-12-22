#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面信息牌 · Agent 状态上报端一键安装器（Windows，零第三方依赖）。

用法示例：
  python install.py --uid <巴法云UID> --topic deskagent2026school --agent workbuddy
  python install.py --uid <巴法云UID> --topic deskagent2026mcode  --agent mcode

做四件事：
  1. 把脚本复制到固定目录（默认 %USERPROFILE%\\desk-sign-agent），写入 config.json
  2. 给对应 Agent 安装 hooks（WorkBuddy 或 MiniMax Code）
  3. 写入开机自启
  4. 立即启动后台发布器
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["hook_status.py", "install_hooks.py", "publish_only.py", "server.py", "config.example.json"]


def check_bemfa():
    try:
        s = socket.create_connection(("bemfa.com", 9501), timeout=4)
        s.close()
        return True
    except Exception:
        return False


def write_startup(target_dir, python_exe):
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    if not startup.exists():
        return None
    vbs = startup / "desk-sign-agent.vbs"
    cmd = '"{py}" "{app}"'.format(py=python_exe, app=target_dir / "publish_only.py")
    content = 'Set ws = CreateObject("WScript.Shell")\nws.Run "{cmd}", 0, False\n'.format(cmd=cmd.replace('"', '""'))
    vbs.write_text(content, encoding="utf-8")
    return vbs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", required=True, help="巴法云用户私钥 UID")
    ap.add_argument("--topic", required=True, help="本 Agent 专属 MQTT topic（仅字母数字）")
    ap.add_argument("--agent", choices=["workbuddy", "mcode"], default="workbuddy")
    ap.add_argument("--slot", default="", help="状态槽位名，默认随 --agent 取 wb / mcode")
    ap.add_argument("--path", default=str(Path.home() / "desk-sign-agent"), help="安装目录")
    ap.add_argument("--no-start", action="store_true", help="只安装不启动")
    ap.add_argument("--no-autostart", action="store_true", help="不写开机自启")
    args = ap.parse_args()

    uid = args.uid.strip()
    topic = args.topic.strip()
    if not topic.isalnum():
        print("ERROR: topic 只能包含字母和数字，例如 deskagent2026school")
        return 2
    slot = args.slot.strip() or ("wb" if args.agent == "workbuddy" else "mcode")
    if not all(c.isalnum() or c in "_-" for c in slot):
        print("ERROR: slot 只能包含字母、数字、下划线或连字符")
        return 2

    target = Path(args.path).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        src = HERE / name
        if not src.is_file():
            print("ERROR: 缺少文件 " + str(src))
            return 2
        shutil.copy2(src, target / name)

    cfg = json.loads((target / "config.example.json").read_text(encoding="utf-8"))
    cfg["bemfa_uid"] = uid
    cfg["bemfa_agent_topic"] = ""
    cfg["agent_slots"] = [{
        "name": slot,
        "topic": topic,
        "status": "agent_status_" + slot + ".json",
        "log": "agent_log_" + slot + ".json",
    }]
    (target / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    print("[1/4] 文件已安装到:", target, flush=True)

    hook_cmd = [sys.executable, str(target / "install_hooks.py"), "--slot", slot]
    if args.agent == "mcode":
        hook_cmd.append("--mcode")
    r = subprocess.run(hook_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (r.stdout or "").splitlines():
        print("      " + line, flush=True)
    if r.returncode != 0:
        print("ERROR: hooks 安装失败:", r.stderr, flush=True)
        return 3
    print("[2/4] hooks 已安装（agent=%s, slot=%s）" % (args.agent, slot), flush=True)

    if not args.no_autostart:
        vbs = write_startup(target, sys.executable)
        print("[3/4] 开机自启:", vbs if vbs else "未找到 Startup 目录，跳过", flush=True)
    else:
        print("[3/4] 开机自启: 已跳过", flush=True)

    if not check_bemfa():
        print("WARN: 暂时连不上 bemfa.com:9501，请检查校园网是否放行该端口出站。", flush=True)
    else:
        print("      bemfa.com:9501 连通正常", flush=True)

    if not args.no_start:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([sys.executable, str(target / "publish_only.py")],
                         cwd=str(target), creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        print("[4/4] 后台发布器已启动", flush=True)
    else:
        print("[4/4] 后台发布器: 已跳过（--no-start）", flush=True)

    print("完成。给该 Agent 发一条消息，然后检查：", flush=True)
    print("  https://apis.bemfa.com/va/getmsg?uid=" + uid + "&topic=" + topic + "&type=1", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
