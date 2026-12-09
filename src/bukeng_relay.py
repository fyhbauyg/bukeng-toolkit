#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BukengRelay - 不坑盒子 AI 中转（单文件：图形界面 + 后台服务）

用法：
  BukengRelay.exe            打开图形界面
  BukengRelay.exe --daemon   后台运行中转（不显示窗口，关掉界面也继续跑）

配置：同目录 ai_relay.config.json（界面保存即写入，服务端按 mtime 热加载）
"""
import json, os, socket, sys, subprocess, time, threading, datetime, urllib.request, urllib.error

if getattr(sys, "frozen", False):
    BASE = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE = os.path.dirname(os.path.abspath(__file__))

CFG = os.path.join(BASE, "ai_relay.config.json")
PIDF = os.path.join(BASE, "relay.pid")
SELF = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)

DEFAULTS = {
    "_说明": "ai_relay 配置：保存后下一个请求自动生效；也可用图形界面修改",
    "listen": "127.0.0.1",
    "port": 9099,
    "upstream_base": os.environ.get("BUKENG_AI_BASE") or "https://api.deepseek.com/v1",
    "api_key": os.environ.get("BUKENG_AI_KEY") or "",
    "auth_header": "Authorization",
    "auth_scheme": "Bearer",
    "model_map": {"*": os.environ.get("BUKENG_AI_MODEL") or "deepseek-chat"},
    "timeout": 180,
    "chat_path_override": "",
    "extra_headers": {},
    "extra_body": {},
    "drop_query_params": ["pad"],
    "log": "capture_ai_request.log",
}

PRESETS = {
    "小米 MiMo": dict(upstream_base="https://token-plan-cn.xiaomimimo.com/v1", model="mimo-v2.6-flash"),
    "DeepSeek": dict(upstream_base="https://api.deepseek.com/v1", model="deepseek-chat"),
    "OpenAI": dict(upstream_base="https://api.openai.com/v1", model="gpt-4o-mini"),
    "自定义": None,
}

CLIENT_ROOT = os.path.join(os.environ.get("APPDATA", ""), "BuKengLaoshi", "BKOffice2025")
COUNTDOWN_OFF = 0x10CA6                      # Library.dll: ldc.r8 120.0 的立即数（Auth2026AIClient 超时）
COUNTDOWN_EXPECT = bytes.fromhex("0000000000005e40")   # 120.0
COUNTDOWN_DEFAULT = 120.0

_lock = threading.RLock()
_cfg = dict(DEFAULTS)
_mtime = -1.0


def cfg_path():
    return CFG


def log_path():
    with _lock:
        name = _cfg.get("log") or "capture_ai_request.log"
    return name if os.path.isabs(name) else os.path.join(BASE, name)


def log(msg):
    try:
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.datetime.now().isoformat(), msg))
    except Exception:
        pass


def load_cfg():
    global _cfg, _mtime
    with _lock:
        try:
            st = os.stat(CFG)
            if st.st_mtime != _mtime:
                with open(CFG, "r", encoding="utf-8") as f:
                    data = json.load(f)
                merged = dict(DEFAULTS)
                merged.update(data)
                if os.environ.get("BUKENG_AI_KEY"):
                    merged["api_key"] = os.environ["BUKENG_AI_KEY"]
                if os.environ.get("BUKENG_AI_BASE"):
                    merged["upstream_base"] = os.environ["BUKENG_AI_BASE"]
                if os.environ.get("BUKENG_AI_MODEL"):
                    merged["model_map"] = {"*": os.environ["BUKENG_AI_MODEL"]}
                _cfg = merged
                _mtime = st.st_mtime
        except FileNotFoundError:
            pass
        except Exception as e:
            log("CFG_ERROR %s" % e)
        return dict(_cfg)


def save_cfg(c):
    out = dict(c)
    if os.environ.get("BUKENG_AI_KEY"):
        out["api_key"] = ""          # 密钥只留在环境变量里，不落盘
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")


def join_url(base, path):
    base = (base or "").rstrip("/")
    path = path or "/"
    if not path.startswith("/"):
        path = "/" + path
    if base.endswith("/v1") and path.startswith("/v1"):
        path = path[3:] or "/"
    return base + path


def strip_query(path, c):
    if "?" not in path:
        return path
    p, q = path.split("?", 1)
    drop = set(c.get("drop_query_params") or [])
    keep = [kv for kv in q.split("&") if kv and kv.split("=", 1)[0] not in drop]
    return p + ("?" + "&".join(keep) if keep else "")


def build_headers(c, client_ct):
    h = {"Content-Type": client_ct or "application/json", "Accept": "application/json"}
    key = (c.get("api_key") or "").strip()
    if key:
        name = c.get("auth_header") or "Authorization"
        sch = c.get("auth_scheme")
        h[name] = (sch + " " + key) if sch else key
    for k, v in (c.get("extra_headers") or {}).items():
        h[k] = v
    return h


def run_daemon():
    import http.server
    c = load_cfg()
    port = int(c.get("port") or 9099)
    host = c.get("listen") or "127.0.0.1"

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _json(self, code, obj):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            c = load_cfg()
            path = strip_query(self.path, c)
            req = urllib.request.Request(join_url(c.get("upstream_base"), path),
                                         method="GET", headers=build_headers(c, None))
            try:
                r = urllib.request.urlopen(req, timeout=c.get("timeout", 180))
                data = r.read()
                self.send_response(getattr(r, "status", 200))
                self.send_header("Content-Type", r.headers.get("Content-Type") or "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log("RELAY_GET %s -> %s" % (path, getattr(r, "status", 200)))
            except urllib.error.HTTPError as e:
                self._json(e.code, {"error": {"message": "upstream %s" % e.code}})
            except Exception as e:
                self._json(502, {"error": {"message": "relay upstream failed: %s" % e}})
                log("UPSTREAM_FAIL_GET %s %s" % (path, e))

        def do_POST(self):
            c = load_cfg()
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else b""
            path = strip_query(self.path, c)
            if c.get("chat_path_override"):
                path = c["chat_path_override"]
            model_in = None
            payload = None
            try:
                payload = json.loads(body.decode("utf-8")) if body else None
            except Exception:
                payload = None
            if isinstance(payload, dict):
                model_in = payload.get("model")
                mm = c.get("model_map") or {}
                target = mm.get(model_in) or mm.get("*")
                changed = False
                if target and target != model_in:
                    payload["model"] = target
                    changed = True
                eb = c.get("extra_body")
                if isinstance(eb, dict):
                    for k, v in eb.items():
                        payload[k] = v
                        changed = True
                if changed:
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            url = join_url(c.get("upstream_base"), path)
            headers = build_headers(c, self.headers.get("Content-Type"))
            stream = isinstance(payload, dict) and bool(payload.get("stream"))
            req = urllib.request.Request(url, data=body if body else None, method="POST", headers=headers)
            t0 = time.time()
            try:
                r = urllib.request.urlopen(req, timeout=c.get("timeout", 180))
            except urllib.error.HTTPError as e:
                data = e.read()
                self.send_response(e.code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log("UPSTREAM_ERR %s %s %s" % (path, e.code, data[:200].decode("utf-8", "replace")))
                return
            except Exception as e:
                self._json(502, {"error": {"message": "relay upstream failed: %s" % e}})
                log("UPSTREAM_FAIL %s %s" % (path, e))
                return
            status = getattr(r, "status", 200)
            rct = r.headers.get("Content-Type") or ("text/event-stream" if stream else "application/json")
            self.send_response(status)
            self.send_header("Content-Type", rct)
            self.send_header("Cache-Control", "no-cache")
            if stream:
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                total = 0
                try:
                    while True:
                        chunk = r.read(4096)
                        if not chunk:
                            break
                        total += len(chunk)
                        self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except Exception as e:
                    log("STREAM_ABORT %s %s" % (path, e))
                log("RELAY_STREAM %s -> %s bytes=%d ms=%d" % (path, status, total, int((time.time() - t0) * 1000)))
            else:
                data = r.read()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log("RELAY %s model_in=%s model_out=%s -> %s bytes=%d ms=%d" % (
                    path, model_in, (payload or {}).get("model") if isinstance(payload, dict) else None,
                    status, len(data), int((time.time() - t0) * 1000)))

    srv = http.server.ThreadingHTTPServer((host, port), H)
    try:
        with open(PIDF, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    log("DAEMON start %s:%s pid=%s" % (host, port, os.getpid()))
    try:
        srv.serve_forever()
    finally:
        try:
            if os.path.exists(PIDF):
                os.remove(PIDF)
        except Exception:
            pass
        log("DAEMON stop")


def port_open(port=9099):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def listener_pid(port=9099):
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=10,
                             creationflags=0x08000000).stdout
        for line in out.splitlines():
            if ":%d" % port in line and "LISTENING" in line:
                parts = line.split()
                if parts and parts[-1].isdigit():
                    return int(parts[-1])
    except Exception:
        return None
    return None


def kill_relay(port=9099):
    pid = None
    if os.path.exists(PIDF):
        try:
            pid = int(open(PIDF, encoding="utf-8").read().strip())
        except Exception:
            pid = None
    if not pid:
        pid = listener_pid(port)
    if pid:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True,
                       creationflags=0x08000000)
        return pid
    return None


def start_daemon(port=9099):
    if port_open(port):
        return "already"
    flags = 0x00000008 | 0x08000000 | 0x00000200  # DETACHED_PROCESS | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([SELF, "--daemon"], cwd=BASE, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        time.sleep(0.2)
        if port_open(port):
            return "started"
    return "failed"


def find_client_dll():
    """在 BuKengLaoshi\BKOffice2025 下找最新版本目录里的 Library.dll"""
    if not os.path.isdir(CLIENT_ROOT):
        return None
    best = None
    for name in sorted(os.listdir(CLIENT_ROOT)):
        p = os.path.join(CLIENT_ROOT, name, "Library.dll")
        if os.path.isfile(p):
            best = p
    return best


def countdown_state(path):
    """返回 (当前秒数, 是否可识别锚点)"""
    import struct
    try:
        with open(path, "rb") as f:
            f.seek(COUNTDOWN_OFF)
            raw = f.read(8)
        if raw == COUNTDOWN_EXPECT:
            return COUNTDOWN_DEFAULT, True
        sec, = struct.unpack("<d", raw)
        if 1 < sec < 100000:
            return sec, True
        return None, False
    except Exception:
        return None, False


def set_countdown(path, seconds):
    """把 AI 客户端超时秒数写成 seconds；expected 必须命中才写"""
    import struct
    with open(path, "r+b") as f:
        f.seek(COUNTDOWN_OFF)
        cur = f.read(8)
        try:
            cur_sec, = struct.unpack("<d", cur)
        except Exception:
            cur_sec = None
        if cur_sec is None or not (1 < cur_sec < 100000):
            raise ValueError("锚点校验失败：偏移 %s 不是合法的超时秒数（版本可能已更新）" % hex(COUNTDOWN_OFF))
        f.seek(COUNTDOWN_OFF)
        f.write(struct.pack("<d", float(seconds)))
    return True


def make_shortcut():
    desk = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                          capture_output=True, text=True, creationflags=0x08000000).stdout.strip()
    if not desk:
        return None
    lnk = os.path.join(desk, "不坑盒子AI中转.lnk")
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut('%s'); "
        "$s.TargetPath = '%s'; $s.WorkingDirectory = '%s'; $s.Description = '不坑盒子 AI 中转（界面/后台）'; $s.Save()"
    ) % (lnk, SELF, BASE)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, creationflags=0x08000000)
    return lnk if os.path.exists(lnk) else None


def run_gui():
    import tkinter as tk
    from tkinter import ttk, messagebox

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title("不坑盒子 AI 中转")
            self.geometry("760x600")
            self.resizable(False, False)
            self.cfg = load_cfg()
            self._build()
            self._fill(self.cfg)
            self._tick()

        def _build(self):
            pad = dict(padx=10, pady=4)
            frm = ttk.Frame(self)
            frm.pack(fill="both", expand=True)

            r = 0
            ttk.Label(frm, text="服务商预设").grid(row=r, column=0, sticky="w", **pad)
            self.preset = ttk.Combobox(frm, values=list(PRESETS.keys()), state="readonly", width=22)
            self.preset.grid(row=r, column=1, sticky="w", **pad)
            self.preset.bind("<<ComboboxSelected>>", self._on_preset)
            self.state_lbl = ttk.Label(frm, text="", font=("Segoe UI", 10, "bold"))
            self.state_lbl.grid(row=r, column=2, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="上游地址").grid(row=r, column=0, sticky="w", **pad)
            self.base = ttk.Entry(frm, width=62)
            self.base.grid(row=r, column=1, columnspan=2, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="API Key").grid(row=r, column=0, sticky="w", **pad)
            self.key = ttk.Entry(frm, width=62, show="*")
            self.key.grid(row=r, column=1, columnspan=2, sticky="w", **pad)
            self.show_key = tk.BooleanVar(value=False)
            ttk.Checkbutton(frm, text="显示", variable=self.show_key, command=self._toggle_key).grid(row=r, column=2, sticky="e", **pad)

            r += 1
            ttk.Label(frm, text="模型名").grid(row=r, column=0, sticky="w", **pad)
            self.model = ttk.Entry(frm, width=40)
            self.model.grid(row=r, column=1, sticky="w", **pad)
            ttk.Label(frm, text="客户端请求的模型统一改写成它", foreground="#888").grid(row=r, column=2, sticky="w", padx=10)

            r += 1
            ttk.Label(frm, text="额外映射").grid(row=r, column=0, sticky="nw", **pad)
            self.map_text = tk.Text(frm, height=3, width=58)
            self.map_text.grid(row=r, column=1, columnspan=2, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="鉴权头 / 前缀").grid(row=r, column=0, sticky="w", **pad)
            self.hdr = ttk.Entry(frm, width=24)
            self.hdr.grid(row=r, column=1, sticky="w", **pad)
            self.scheme = ttk.Entry(frm, width=14)
            self.scheme.grid(row=r, column=2, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="超时(秒) / 路径覆盖").grid(row=r, column=0, sticky="w", **pad)
            self.timeout = ttk.Entry(frm, width=8)
            self.timeout.grid(row=r, column=1, sticky="w", **pad)
            self.path_override = ttk.Entry(frm, width=40)
            self.path_override.grid(row=r, column=2, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="思考").grid(row=r, column=0, sticky="w", **pad)
            self.think = ttk.Combobox(frm, values=["禁用", "启用", "默认"], state="readonly", width=10)
            self.think.grid(row=r, column=1, sticky="w", **pad)
            ttk.Label(frm, text="思考强度").grid(row=r, column=2, sticky="w", padx=10)
            self.effort = ttk.Combobox(frm, values=["默认", "low", "high", "max"], state="readonly", width=8)
            self.effort.grid(row=r, column=3, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="温度").grid(row=r, column=0, sticky="w", **pad)
            self.temp = tk.DoubleVar(value=0.7)
            ttk.Scale(frm, from_=0.0, to=2.0, variable=self.temp, orient="horizontal", length=180).grid(row=r, column=1, sticky="w", **pad)
            self.temp_lbl = ttk.Label(frm, text="0.70")
            self.temp_lbl.grid(row=r, column=2, sticky="w", padx=10)
            self.temp.trace_add("write", lambda *a: self.temp_lbl.configure(text="%.2f" % self.temp.get()))

            r += 1
            ttk.Label(frm, text="top_p").grid(row=r, column=0, sticky="w", **pad)
            self.topp = tk.DoubleVar(value=1.0)
            ttk.Scale(frm, from_=0.0, to=1.0, variable=self.topp, orient="horizontal", length=180).grid(row=r, column=1, sticky="w", **pad)
            self.topp_lbl = ttk.Label(frm, text="1.00")
            self.topp_lbl.grid(row=r, column=2, sticky="w", padx=10)
            self.topp.trace_add("write", lambda *a: self.topp_lbl.configure(text="%.2f" % self.topp.get()))

            r += 1
            ttk.Label(frm, text="max_tokens").grid(row=r, column=0, sticky="w", **pad)
            self.maxtok = ttk.Entry(frm, width=10)
            self.maxtok.grid(row=r, column=1, sticky="w", **pad)
            ttk.Label(frm, text="0=不限制", foreground="#888").grid(row=r, column=2, sticky="w", padx=10)
            self.stream = tk.BooleanVar(value=True)
            ttk.Checkbutton(frm, text="流式输出", variable=self.stream).grid(row=r, column=3, sticky="w", **pad)

            r += 1
            ttk.Label(frm, text="客户端限时(秒)").grid(row=r, column=0, sticky="w", **pad)
            self.cd = ttk.Entry(frm, width=8)
            self.cd.grid(row=r, column=1, sticky="w", **pad)
            ttk.Button(frm, text="应用", command=self.do_countdown).grid(row=r, column=2, sticky="w", padx=6)
            ttk.Button(frm, text="还原120", command=self.do_countdown_restore).grid(row=r, column=3, sticky="w", **pad)

            r += 1
            b1 = ttk.Frame(frm)
            b1.grid(row=r, column=0, columnspan=3, sticky="w", **pad)
            ttk.Button(b1, text="保存配置", command=self.do_save).pack(side="left", padx=3)
            ttk.Button(b1, text="测试连接", command=self.do_test).pack(side="left", padx=3)
            ttk.Button(b1, text="开启中转（后台）", command=self.do_start).pack(side="left", padx=3)
            ttk.Button(b1, text="停止中转", command=self.do_stop).pack(side="left", padx=3)

            r += 1
            b2 = ttk.Frame(frm)
            b2.grid(row=r, column=0, columnspan=3, sticky="w", **pad)
            ttk.Button(b2, text="桌面快捷方式", command=self.do_shortcut).pack(side="left", padx=3)
            ttk.Button(b2, text="打开目录", command=lambda: os.startfile(BASE)).pack(side="left", padx=3)
            ttk.Button(b2, text="查看日志", command=self.do_log).pack(side="left", padx=3)

            self.log = tk.Text(self, height=9, width=96)
            self.log.pack(fill="both", expand=True, padx=10, pady=6)
            self.log.configure(state="disabled")

        def _toggle_key(self):
            self.key.configure(show="" if self.show_key.get() else "*")

        def _fill(self, c):
            mm = c.get("model_map") or {}
            self.base.delete(0, "end"); self.base.insert(0, c.get("upstream_base", ""))
            self.key.delete(0, "end"); self.key.insert(0, c.get("api_key", ""))
            self.model.delete(0, "end"); self.model.insert(0, mm.get("*", ""))
            self.map_text.delete("1.0", "end")
            self.map_text.insert("1.0", "\n".join("%s=%s" % (k, v) for k, v in mm.items() if k != "*"))
            self.hdr.delete(0, "end"); self.hdr.insert(0, c.get("auth_header", "Authorization"))
            self.scheme.delete(0, "end"); self.scheme.insert(0, c.get("auth_scheme", "Bearer"))
            self.timeout.delete(0, "end"); self.timeout.insert(0, str(c.get("timeout", 180)))
            self.path_override.delete(0, "end"); self.path_override.insert(0, c.get("chat_path_override", ""))
            eb = c.get("extra_body") or {}
            th = ((eb.get("thinking") or {}).get("type") or "").lower()
            self.think.set("禁用" if th == "disabled" else ("启用" if th == "enabled" else "默认"))
            ef = (eb.get("reasoning_effort") or "").lower()
            self.effort.set(ef if ef in ("low", "high", "max") else "默认")
            if isinstance(eb.get("temperature"), (int, float)):
                self.temp.set(float(eb["temperature"]))
            if isinstance(eb.get("top_p"), (int, float)):
                self.topp.set(float(eb["top_p"]))
            self.temp_lbl.configure(text="%.2f" % self.temp.get())
            self.topp_lbl.configure(text="%.2f" % self.topp.get())
            mt = eb.get("max_tokens")
            self.maxtok.delete(0, "end"); self.maxtok.insert(0, str(int(mt)) if isinstance(mt, int) else "0")
            self.stream.set(bool(eb.get("stream", True)))
            for name, p in PRESETS.items():
                if p and p["upstream_base"] == c.get("upstream_base"):
                    self.preset.set(name)
                    break
            else:
                self.preset.set("自定义")
            self._cd_refresh()

        def _on_preset(self, _e=None):
            p = PRESETS.get(self.preset.get())
            if not p:
                return
            self.base.delete(0, "end"); self.base.insert(0, p["upstream_base"])
            self.model.delete(0, "end"); self.model.insert(0, p["model"])

        def collect(self):
            mm = {"*": self.model.get().strip()}
            for line in self.map_text.get("1.0", "end").splitlines():
                line = line.strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() and v.strip():
                        mm[k.strip()] = v.strip()
            c = dict(self.cfg)
            c.update({
                "upstream_base": self.base.get().strip(),
                "api_key": self.key.get().strip(),
                "auth_header": self.hdr.get().strip() or "Authorization",
                "auth_scheme": self.scheme.get().strip(),
                "model_map": mm,
                "timeout": int(self.timeout.get().strip() or "180"),
                "chat_path_override": self.path_override.get().strip(),
            })
            eb = {
                "temperature": round(float(self.temp.get()), 2),
                "top_p": round(float(self.topp.get()), 2),
                "stream": bool(self.stream.get()),
            }
            st = self.think.get()
            if st == "禁用":
                eb["thinking"] = {"type": "disabled"}
            elif st == "启用":
                eb["thinking"] = {"type": "enabled"}
            ef = self.effort.get()
            if ef in ("low", "high", "max"):
                eb["reasoning_effort"] = ef
            mt = self.maxtok.get().strip()
            if mt.isdigit() and int(mt) > 0:
                eb["max_tokens"] = int(mt)
            c["extra_body"] = eb
            c.setdefault("listen", "127.0.0.1")
            c.setdefault("port", 9099)
            c.setdefault("drop_query_params", ["pad"])
            c.setdefault("log", "capture_ai_request.log")
            return c

        def say(self, msg):
            self.log.configure(state="normal")
            self.log.insert("end", time.strftime("%H:%M:%S ") + msg + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")

        def _tick(self):
            ok = port_open(int(self.cfg.get("port") or 9099))
            self.state_lbl.configure(text=("● 中转运行中" if ok else "● 中转未运行"),
                                     foreground=("#0a7" if ok else "#c33"))
            self.after(2000, self._tick)

        def do_save(self):
            try:
                c = self.collect()
            except Exception as e:
                messagebox.showerror("保存失败", str(e)); return
            self.cfg = c
            save_cfg(c)
            self.say("已保存（运行中的中转会自动读取新配置）")

        def do_test(self):
            c = self.collect()
            self.say("测试中… " + c["upstream_base"])
            threading.Thread(target=self._test, args=(c,), daemon=True).start()

        def _test(self, c):
            url = join_url(c["upstream_base"], "/chat/completions")
            body = json.dumps({"model": c["model_map"].get("*") or "model",
                               "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
                               "stream": False}).encode()
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers=build_headers(c, "application/json"))
            try:
                r = urllib.request.urlopen(req, timeout=min(60, c.get("timeout", 60)))
                d = json.loads(r.read().decode())
                txt = (d.get("choices") or [{}])[0].get("message", {}).get("content", "")
                self.after(0, lambda: self.say("成功 HTTP %s 模型 %s 回复 %s" % (r.status, d.get("model"), str(txt)[:60])))
            except urllib.error.HTTPError as e:
                b = e.read()[:200].decode("utf-8", "replace")
                self.after(0, lambda: self.say("失败 HTTP %s：%s" % (e.code, b)))
            except Exception as e:
                self.after(0, lambda: self.say("失败：%s" % e))

        def do_start(self):
            self.do_save()
            port = int(self.cfg.get("port") or 9099)
            res = start_daemon(port)
            self.say({"already": "中转已在运行", "started": "中转已在后台启动（关掉本窗口也继续跑）",
                      "failed": "启动失败，请看目录下日志"}[res])

        def do_stop(self):
            pid = kill_relay(int(self.cfg.get("port") or 9099))
            self.say("已停止后台中转" if pid else "没有找到运行中的中转")

        def _cd_refresh(self):
            p = find_client_dll()
            if not p:
                self.cd.delete(0, "end"); self.cd.insert(0, "120")
                self.say("未找到 Library.dll（检查 BuKengLaoshi 安装目录）")
                return
            sec, ok = countdown_state(p)
            self.cd.delete(0, "end")
            self.cd.insert(0, str(int(sec)) if (ok and sec) else "120")
            if not ok:
                self.say("当前 DLL 锚点不匹配，无法修改限时")

        def do_countdown(self):
            p = find_client_dll()
            if not p:
                self.say("未找到 Library.dll"); return
            try:
                sec = int(self.cd.get().strip())
            except Exception:
                self.say("请输入整数秒（如 120 / 300 / 600）"); return
            if not (10 <= sec <= 86400):
                self.say("范围 10–86400 秒"); return
            try:
                set_countdown(p, sec)
            except PermissionError:
                self.say("写入失败：文件被占用，请先关闭 Word/BKOffice 再应用")
                return
            except Exception as e:
                self.say("写入失败：%s" % e); return
            self.say("已把客户端 AI 限时改为 %d 秒（重开 Word 生效）" % sec)

        def do_countdown_restore(self):
            p = find_client_dll()
            if not p:
                self.say("未找到 Library.dll"); return
            try:
                set_countdown(p, COUNTDOWN_DEFAULT)
            except PermissionError:
                self.say("写入失败：请先关闭 Word/BKOffice")
                return
            except Exception as e:
                self.say("写入失败：%s" % e); return
            self.cd.delete(0, "end"); self.cd.insert(0, "120")
            self.say("已还原为 120 秒")

        def do_shortcut(self):
            lnk = make_shortcut()
            self.say("桌面快捷方式已创建：" + (lnk or "失败"))

        def do_log(self):
            p = os.path.join(BASE, "capture_ai_request.log")
            if os.path.exists(p):
                os.startfile(p)
            else:
                self.say("还没有日志")

    App().mainloop()


if __name__ == "__main__":
    if "--daemon" in sys.argv:
        run_daemon()
    else:
        run_gui()
