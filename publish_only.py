#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯发布器：不启动 8765 HTTP 服务，只采集本机 PC 状态并把 Agent 快照发到巴法云。

用于学校办公电脑等只需要「上报状态」、不需要本机信息牌页面的机器。
依赖同目录 config.json 中的 bemfa_uid / bemfa_agent_topic / bemfa_agent_publish_seconds。
"""
import time
import server  # 导入即启动 pc-sampler 与 agent_publisher 两个后台线程

if __name__ == "__main__":
    print("desk-sign publish-only mode (no HTTP server)", flush=True)
    print(f"status file : {server.STATUS_FILE}", flush=True)
    print(f"bemfa uid   : {server.CONFIG.get('bemfa_uid')}", flush=True)
    for s in server.SLOTS:
        print(f"slot {s.get('name', 'default'):10s} -> {s.get('topic')} ({s.get('status')})", flush=True)
    while True:
        time.sleep(3600)
