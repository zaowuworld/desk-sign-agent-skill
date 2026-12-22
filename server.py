#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桌面信息牌服务：零第三方依赖，Python 3.9+。

路由:
  /api/state   聚合状态 JSON（手机轮询）
  /            信息牌页面
  /app.js /style.css /favicon.svg  静态资源
"""
import ctypes
import json
import os
import shutil
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).resolve().parent
WEB = BASE / "web"
CONFIG_FILE = BASE / "config.json"
STATUS_FILE = BASE / "agent_status.json"
LOG_FILE = BASE / "agent_log.json"
TODOS_FILE = BASE / "todos.json"

DEFAULT_CONFIG = {
    "port": 8765,
    "lat": 35.2079,
    "lon": 105.2506,
    "timezone": "Asia/Shanghai",
    "stale_seconds": 120,
    "weather_cache_seconds": 600,
    "bemfa_uid": "",
    "bemfa_topic": "bathroom004",
    "bemfa_type": 1,
    "bemfa_cache_seconds": 60,
    "bemfa_agent_topic": "deskagent2026",
    "bemfa_agent_publish_seconds": 2,
    "agent_slots": [],
}

WMO = {
    0: "晴", 1: "大部晴", 2: "局部多云", 3: "多云",
    45: "雾", 48: "雾凇",
    51: "毛毛雨", 53: "毛毛雨", 55: "强毛毛雨",
    56: "冻雨", 57: "冻雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "阵雨", 82: "强阵雨",
    85: "阵雪", 86: "强阵雪",
    95: "雷雨", 96: "雷雨伴冰雹", 99: "强雷雨伴冰雹",
}

WMO_ICON = {
    0: "sun", 1: "sun", 2: "cloud-sun", 3: "cloud",
    45: "fog", 48: "fog",
    51: "drizzle", 53: "drizzle", 55: "drizzle",
    56: "drizzle", 57: "drizzle",
    61: "rain", 63: "rain", 65: "rain",
    66: "rain", 67: "rain",
    71: "snow", 73: "snow", 75: "snow", 77: "snow",
    80: "rain", 81: "rain", 82: "rain",
    85: "snow", 86: "snow",
    95: "storm", 96: "storm", 99: "storm",
}


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


CFG = load_json(CONFIG_FILE, {})
CONFIG = dict(DEFAULT_CONFIG)
CONFIG.update(CFG)
if not CONFIG_FILE.exists():
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(CONFIG, f, ensure_ascii=False, indent=2)

PORT = int(CONFIG["port"])
STALE = int(CONFIG["stale_seconds"])
W_CACHE = int(CONFIG["weather_cache_seconds"])

# 单机单 Agent 时保持默认槽位；同一台电脑挂多个 Agent 时在 config.json 配 agent_slots
SLOTS = CONFIG.get("agent_slots") or [{
    "name": "default",
    "topic": str(CONFIG.get("bemfa_agent_topic", "deskagent2026")),
    "status": str(STATUS_FILE),
    "log": str(LOG_FILE),
}]


# ---------- 天气（服务端代理，避免手机端 CORS / 老浏览器问题） ----------
class WeatherCache:
    def __init__(self):
        self.data = None
        self.ts = 0.0
        self.lock = threading.Lock()

    def get(self):
        with self.lock:
            now = time.time()
            if self.data is not None and now - self.ts < W_CACHE:
                return self.data
            data = self._fetch()
            if data is not None:
                self.data = data
                self.ts = now
            return self.data if self.data is not None else {"error": "weather unavailable"}

    @staticmethod
    def _fetch():
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={CONFIG['lat']}&longitude={CONFIG['lon']}"
            "&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
            "weather_code,wind_speed_10m"
            "&daily=temperature_2m_max,temperature_2m_min"
            f"&timezone={urllib.parse.quote(CONFIG['timezone'])}&forecast_days=1"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "desk-sign/1.0"})
            with urllib.request.urlopen(req, timeout=6) as r:
                j = json.loads(r.read().decode("utf-8"))
            cur = j["current"]
            daily = j["daily"]
            code = int(cur.get("weather_code", 0))
            return {
                "temp": round(cur.get("temperature_2m", 0), 1),
                "feels": round(cur.get("apparent_temperature", 0), 1),
                "humidity": int(cur.get("relative_humidity_2m", 0)),
                "wind": round(cur.get("wind_speed_10m", 0), 1),
                "code": code,
                "desc": WMO.get(code, "未知"),
                "icon": WMO_ICON.get(code, "cloud"),
                "high": round(daily["temperature_2m_max"][0], 1),
                "low": round(daily["temperature_2m_min"][0], 1),
                "updated": time.strftime("%H:%M", time.localtime()),
            }
        except Exception as e:
            print("[weather] fetch failed:", e, flush=True)
            return None


WEATHER = WeatherCache()


# ---------- 巴法云：老家卫生间温湿度（服务端代理 + 缓存） ----------
class BemfaCache:
    """GET /va/getmsg -> data[0].msg = "#温度#湿度#"（type=1 MQTT）"""

    def __init__(self):
        self.data = None
        self.ts = 0.0
        self.lock = threading.Lock()

    def get(self):
        with self.lock:
            now = time.time()
            if self.data is not None and now - self.ts < B_CACHE:
                return self.data
            data = self._fetch()
            if data is not None:
                self.data = data
                self.ts = now
            return self.data if self.data is not None else {"error": "bathroom unavailable"}

    @staticmethod
    def _fetch():
        uid = str(CONFIG.get("bemfa_uid", "")).strip()
        if not uid:
            return None
        topic = str(CONFIG.get("bemfa_topic", "bathroom004"))
        btype = int(CONFIG.get("bemfa_type", 1))
        url = (f"https://apis.bemfa.com/va/getmsg"
               f"?uid={urllib.parse.quote(uid)}&topic={urllib.parse.quote(topic)}&type={btype}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "desk-sign/1.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                j = json.loads(r.read().decode("utf-8"))
            if j.get("code") != 0 or not j.get("data"):
                return None
            item = j["data"][0]
            parts = [p.strip() for p in str(item.get("msg", "")).split("#") if p.strip()]
            if len(parts) < 2:
                return None
            temp, humi = float(parts[0]), float(parts[1])
            msg_time = str(item.get("time", ""))
            return {
                "temp": round(temp, 1),
                "humi": round(humi, 1),
                "time": msg_time[11:16] if len(msg_time) >= 16 else "",
                "updated": time.strftime("%H:%M", time.localtime()),
            }
        except Exception as e:
            print("[bemfa] fetch failed:", e, flush=True)
            return None


B_CACHE = int(CONFIG["bemfa_cache_seconds"])
BEMFA = BemfaCache()


# ---------- PC 状态（Windows API，后台采样，零依赖） ----------
class MemStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class FileTime(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


def _ft(v):
    return (v.high << 32) | v.low


IS_WIN = os.name == "nt"
if IS_WIN:
    ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
PC = {"cpu": None, "mem_percent": None, "mem_used_gb": None, "mem_total_gb": None,
      "disk_free_gb": None, "uptime_sec": None, "online": True}
_last_cpu = None


def sample_pc():
    global _last_cpu
    while True:
        try:
            if IS_WIN:
                # CPU: 两次 GetSystemTimes 差值
                def times():
                    idle, kernel, user = FileTime(), FileTime(), FileTime()
                    ctypes.windll.kernel32.GetSystemTimes(
                        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
                    return _ft(idle), _ft(kernel) + _ft(user)

                idle0, total0 = times()
                time.sleep(0.4)
                idle1, total1 = times()
                di, dt = idle1 - idle0, total1 - total0
                PC["cpu"] = round(max(0.0, min(100.0, (1 - di / dt) * 100))) if dt else None

                mem = MemStatus()
                mem.dwLength = ctypes.sizeof(MemStatus)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
                total = mem.ullTotalPhys / (1024 ** 3)
                PC["mem_total_gb"] = round(total, 1)
                PC["mem_percent"] = int(mem.dwMemoryLoad)
                PC["mem_used_gb"] = round(total - mem.ullAvailPhys / (1024 ** 3), 1)
                PC["uptime_sec"] = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
            else:
                PC["cpu"] = None
                with open("/proc/meminfo", "r", encoding="utf-8") as f:
                    lines = dict((x.split()[0], int(x.split()[1])) for x in f if ":" in x)
                total = lines.get("MemTotal", 0) / 1024 / 1024
                avail = lines.get("MemAvailable", lines.get("MemFree", 0)) / 1024 / 1024
                PC["mem_total_gb"] = round(total, 1)
                PC["mem_used_gb"] = round(total - avail, 1)
                PC["mem_percent"] = int((total - avail) / total * 100) if total else 0
                PC["uptime_sec"] = int(time.time() - (ctypes.c_ulong(0).value or 0))
            PC["disk_free_gb"] = round(shutil.disk_usage(str(BASE)).free / (1024 ** 3), 0)
            PC["online"] = True
        except Exception as e:
            print("[pc] sample failed:", e, flush=True)
            PC["online"] = False
        time.sleep(2)


threading.Thread(target=sample_pc, daemon=True, name="pc-sampler").start()


# ---------- 状态聚合 ----------
def derive_agent(raw):
    """心跳新鲜度 + idle_after 短延时窗口，返回 (display, detail, stale, age, ts)。"""
    ts = float(raw.get("ts", 0) or 0)
    age = max(0, int(time.time() - ts))
    state = raw.get("state", "offline")
    ACTIVE = 60
    idle_after = float(raw.get("idle_after", 0) or 0)
    if raw.get("explicit") and state == "offline":
        display, detail, stale = "offline", str(raw.get("detail", "")), False
    elif idle_after and time.time() >= idle_after:
        display, detail, stale = "idle", "等待指令", True
    elif age <= ACTIVE:
        display, detail, stale = "working", str(raw.get("detail", "")), False
    else:
        display, detail, stale = "idle", "等待指令", True
    return display, detail, stale, age, ts


def build_state():
    display, detail, stale, age, ts = derive_agent(load_json(STATUS_FILE, {}))
    return {
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "agent": {
            "state": display,
            "detail": detail,
            "age_sec": age,
            "stale": stale,
            "updated": time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "—",
        },
        "pc": dict(PC),
        "todos": load_json(TODOS_FILE, []),
        "agent_log": load_json(LOG_FILE, []),
        "weather": WEATHER.get(),
        "bathroom": BEMFA.get(),
    }


# ---------- 巴法云：Agent/PC/活动流上云（公网页面直连读取） ----------
SNAP_STATE = {"working": "w", "thinking": "t", "idle": "i", "offline": "o"}


def build_agent_snapshot(status_file=None, log_file=None):
    """压缩到 ~150B：巴法云 MQTT 对超长/高频消息会静默丢弃。"""
    sf = Path(status_file) if status_file else STATUS_FILE
    lf = Path(log_file) if log_file else LOG_FILE
    display, detail, stale, age, ts = derive_agent(load_json(sf, {}))
    p = PC
    return {
        "s": SNAP_STATE.get(display, "o"),
        "d": str(detail)[:10],
        "t": int(time.time()),
        "p": [p.get("cpu"), p.get("mem_used_gb"), p.get("mem_total_gb"),
              p.get("disk_free_gb"), p.get("uptime_sec")],
        "l": [[str(x.get("time", "")), SNAP_STATE.get(str(x.get("state", "")), "o"),
               str(x.get("text", ""))[:10]]
              for x in load_json(lf, [])[:2]],
    }


def mqtt_publish(topic, payload):
    """巴法云 MQTT：clientID=私钥，用户名密码留空；QoS0 PUBLISH 写入云端 getmsg。"""
    uid = str(CONFIG.get("bemfa_uid", "")).strip()
    if not uid:
        return False

    def enc(s):
        b = s.encode("utf-8") if isinstance(s, str) else s
        return struct.pack("!H", len(b)) + b

    def frame(hdr, data):
        out = bytearray([hdr])
        n = len(data)
        while True:
            d = n % 128
            n //= 128
            out.append(d | (0x80 if n else 0))
            if not n:
                break
        return bytes(out) + data

    s = socket.create_connection(("bemfa.com", 9501), timeout=5)
    try:
        s.sendall(frame(0x10, b"\x00\x04MQTT\x04\x02\x00\x3c" + enc(uid)))
        ack = s.recv(10)
        if not ack or ack[0] != 0x20:
            return False
        # 巴法云实测：同一连接先订阅成功（SUBACK 0x00），后续 PUBLISH 才写入 getmsg
        s.sendall(frame(0x82, b"\x00\x01" + enc(topic) + b"\x00"))
        suback = s.recv(10)
        if not suback or len(suback) < 5 or suback[-1] != 0x00:
            return False
        s.sendall(frame(0x30, enc(topic) + payload))
        return True
    finally:
        s.close()


def agent_publisher():
    interval = max(1, int(CONFIG.get("bemfa_agent_publish_seconds", 2)))
    MIN_GAP = 15  # 巴法云连发会触发约 60 秒冷却，节流到 >=15 秒/条
    last_by_slot = [("", 0.0) for _ in SLOTS]
    while True:
        try:
            now = time.time()
            for i, slot in enumerate(SLOTS):
                topic = str(slot.get("topic", "")).strip()
                if not topic:
                    continue
                snap = build_agent_snapshot(slot.get("status"), slot.get("log"))
                key = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
                last, last_ts = last_by_slot[i]
                # 内容变化或每 60 秒心跳一次；且距上次发布 >=15 秒
                if (key != last or now - last_ts >= 60) and now - last_ts >= MIN_GAP:
                    mqtt_publish(topic, key.encode("utf-8"))
                    # 失败也推进时间戳，避免连续重试触发巴法云限流
                    last_by_slot[i] = (key, now)
        except Exception as e:
            print("[bemfa-agent] loop err:", e, flush=True)
        time.sleep(interval)


threading.Thread(target=agent_publisher, daemon=True, name="bemfa-agent-pub").start()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # 只记录非 200，避免手机轮询刷屏
        if " 200 " not in (fmt % args):
            print("[http]", fmt % args, flush=True)

    def _send(self, code, body, ctype):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            body = json.dumps(build_state(), ensure_ascii=False).encode("utf-8")
            return self._send(200, body, "application/json; charset=utf-8")
        if path == "/":
            path = "/index.html"
        name = os.path.basename(path)
        target = WEB / name
        if target.is_file() and target.parent == WEB:
            ext = target.suffix.lower()
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml",
                ".json": "application/manifest+json; charset=utf-8",
                ".webmanifest": "application/manifest+json; charset=utf-8",
            }.get(ext, "application/octet-stream")
            return self._send(200, target.read_bytes(), ctype)
        return self._send(404, "Not Found", "text/plain; charset=utf-8")


def main():
    print(f"desk-sign serving on http://0.0.0.0:{PORT}", flush=True)
    print(f"status file: {STATUS_FILE}  | stale after {STALE}s", flush=True)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", flush=True)
        srv.server_close()


if __name__ == "__main__":
    main()
