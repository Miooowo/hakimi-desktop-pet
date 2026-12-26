"""与克劳德桌宠（Claude-girl）的联动。

只走本机 127.0.0.1，只传状态和台词，不传任何对话内容：
  克劳德 -> Gemini：GET 47322/status，POST 47322/link
  Gemini -> 克劳德：POST 47321/link
网络收发都在后台线程里；动作统一由 tick() 在主线程执行，不会卡住动画。
"""

from __future__ import annotations

import http.client, json, queue, random, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from pet_behavior import PetBehavior as PB

GEMINI_PORT, CLAUDE_PORT = 47322, 47321
MAX_BODY = 4096
ONLINE_SECONDS = 15.0   # 克劳德每 4 秒来问一次状态，超过这么久没来就算不在

# 克劳德那边发生的事 -> Gemini娘 的反应：(台词, 姿势)
CLAUDE_LINES = {
    "busy": [("克劳德开工啦，加油喵☆", "poke"), ("哼，本小姐帮你盯着她~", "sit")],
    "busy_both": [("来比比谁写得快喵！", ""), ("两位大小姐同时开工☆", "")],
    "done": [("克劳德写完啦，撒花☆", "pat"), ("干得不错嘛…才没夸你！", "poke")],
    "error": [("报错了？别慌喵，再试试~", "think"), ("克劳德别哭，bug 而已喵", "poke")],
    "needs-you": [("喂~ 克劳德在等你确认喵！", "poke"), ("快去点头，她等着呢喵~", "poke")],
    "poke": [("喂！不许欺负克劳德喵！", "poke"), ("怎么不来戳本小姐…", "sulk")],
    "low_quota": [("克劳德快没额度啦，换我上！", "pat"), ("茶壶见底了？交给本小姐☆", "pat")],
}
POSES = {
    "idle": (PB.STATE_IDLE, (0.94, 1.07), ()),
    "sit": (PB.STATE_SIT, (1.04, 0.96), ()),
    "pat": (PB.STATE_PAT, (1.08, 0.93), (("sparkle", 4),)),
    "poke": (PB.STATE_POKE, (0.88, 1.14), (("sparkle", 3),)),
    "think": (PB.STATE_THINK, (0.96, 1.05), ()),
    "sulk": (PB.STATE_SULK, (1.06, 0.94), (("sulk", 2),)),
}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上打开它会让两个进程同时占用一个端口
    allow_reuse_address = False


class ClaudeLink:
    def __init__(self, config: dict, behavior: PB, port: int = GEMINI_PORT, claude_port: int = CLAUDE_PORT) -> None:
        self.config, self.behavior = config, behavior
        self.port, self.claude_port = port, claude_port
        self._inbox: deque = deque(maxlen=16)
        self._outbox: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=16)
        self._server: Optional[_Server] = None
        self._stopped = threading.Event()
        self._last_seen = 0.0
        self._prev_coding = self._prev_sulk = False
        self._status = {"app": "gemini-pet", "enabled": self.enabled, "busy": False, "dragging": False, "walking": False}

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("link_claude", True))

    @property
    def online(self) -> bool:
        return self._last_seen > 0 and time.monotonic() - self._last_seen < ONLINE_SECONDS

    # ---------- 启动 / 停止 ----------
    def start(self) -> None:
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._send_loop, daemon=True).start()

    def stop(self) -> None:
        self._stopped.set()
        try:
            self._outbox.put_nowait(None)
        except queue.Full:
            pass
        server, self._server = self._server, None
        if server:
            threading.Thread(target=server.shutdown, daemon=True).start()
            server.server_close()

    def _serve(self) -> None:
        link = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 3

            def log_message(self, *args) -> None:
                pass

            def _reply(self, code: int, data: dict) -> None:
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path != "/status":
                    return self._reply(404, {"error": "not found"})
                link._last_seen = time.monotonic()
                self._reply(200, link._status)

            def do_POST(self) -> None:
                # 网页发来的请求都带 Origin，桌宠之间不带；挡掉网页，免得被随便指挥
                if self.headers.get("Origin"):
                    return self._reply(403, {"error": "forbidden"})
                try:
                    size = int(self.headers.get("Content-Length") or 0)
                    if self.path != "/link" or not 0 < size <= MAX_BODY:
                        raise ValueError
                    msg = json.loads(self.rfile.read(size).decode("utf-8"))
                    if not isinstance(msg, dict):
                        raise ValueError
                except (ValueError, UnicodeDecodeError):
                    return self._reply(400, {"error": "bad request"})
                link._last_seen = time.monotonic()
                res = dict(link._status)
                if link.enabled:
                    if msg.get("type") == "visit":
                        res["walking"] = link.can_walk()
                        link._status = dict(link._status, walking=res["walking"])
                    link._inbox.append((time.monotonic(), msg))
                self._reply(200, res)

        # 重启桌宠时旧进程可能还没放开端口，多试几次
        for _ in range(20):
            if self._stopped.is_set():
                return
            try:
                self._server = _Server(("127.0.0.1", self.port), Handler)
                break
            except OSError:
                self._stopped.wait(1.0)
        if self._server and not self._stopped.is_set():
            try:
                self._server.serve_forever(poll_interval=0.5)
            except (OSError, ValueError, AttributeError):
                pass  # 退出时端口先被关掉了

    # ---------- 发给克劳德 ----------
    def notify(self, event: str) -> None:
        if self.enabled and self.online:
            try:
                self._outbox.put_nowait(event)
            except queue.Full:
                pass

    def _send_loop(self) -> None:
        while not self._stopped.is_set():
            event = self._outbox.get()
            if event is None:
                return
            conn = http.client.HTTPConnection("127.0.0.1", self.claude_port, timeout=1.5)
            try:
                conn.request("POST", "/link", json.dumps({"from": "gemini", "event": event}), {"Content-Type": "application/json"})
                conn.getresponse().read()
            except (OSError, http.client.HTTPException):
                pass  # 克劳德没开，忽略
            finally:
                conn.close()

    # ---------- 主线程 ----------
    def can_walk(self) -> bool:
        b = self.behavior
        return (bool(self.config.get("auto_walk", True)) and bool(self.config.get("snap_to_taskbar", True))
                and not self._is_busy() and b.state not in (PB.STATE_DRAG, PB.STATE_FALL))

    def _is_busy(self) -> bool:
        return self.behavior.external_coding_active or self.behavior.external_sulking_active

    def tick(self) -> None:
        b = self.behavior
        now = time.monotonic()
        while self._inbox:
            ts, msg = self._inbox.popleft()
            if now - ts < 8.0 and self.enabled:
                self._handle(msg)
        # 自己开始 / 结束写代码、吃醋时告诉克劳德
        if b.external_coding_active != self._prev_coding:
            self._prev_coding = b.external_coding_active
            self.notify("work_start" if self._prev_coding else "work_done")
        if b.external_sulking_active != self._prev_sulk:
            self._prev_sulk = b.external_sulking_active
            if self._prev_sulk:
                self.notify("sulk")
        # 收件箱里还有没处理的 visit 时保持 walking，免得对方以为已经走到了
        self._status = {"app": "gemini-pet", "enabled": self.enabled, "busy": self._is_busy(),
                        "dragging": b.state in (PB.STATE_DRAG, PB.STATE_FALL),
                        "walking": b.visit_x is not None or any(m.get("type") == "visit" for _, m in list(self._inbox))}

    def _handle(self, msg: dict) -> None:
        b, kind = self.behavior, msg.get("type")
        if kind == "visit":
            x, y, gap = msg.get("x"), msg.get("y"), msg.get("gap")
            if all(isinstance(v, (int, float)) and abs(v) < 100000 for v in (x, y, gap)) and self.can_walk():
                b.start_visit(float(x), float(y), max(80.0, min(600.0, float(gap))))
        elif kind == "act":
            ms = msg.get("ms")
            sec = max(1.0, min(10.0, ms / 1000.0)) if isinstance(ms, (int, float)) else 3.2
            self._act(str(msg.get("text") or "")[:40], str(msg.get("pose") or ""), sec)
        elif kind == "claude":
            event = str(msg.get("event") or "")
            if event == "busy" and b.external_coding_active:
                event = "busy_both"
            if event in CLAUDE_LINES:
                text, pose = random.choice(CLAUDE_LINES[event])
                self._act(text, pose, 3.6)
        elif kind == "bye":
            b.guest_timer = min(b.guest_timer, 2.0)

    def _act(self, text: str, pose: str, sec: float) -> None:
        b = self.behavior
        if text:
            b.say(text, sec)
        # 写代码、生闷气、被拎着的时候只说话，不打断动作
        if self._is_busy() or b.state in (PB.STATE_DRAG, PB.STATE_FALL, PB.STATE_CODING):
            return
        b.idle_since_interaction = 0.0
        b.guest_timer = sec + 4.0
        if pose in POSES:
            b.visit_x = None
            state, squash, fx = POSES[pose]
            b.set_state(state, sec)
            b.squash_x, b.squash_y = squash
            for name, count in fx:
                b._emit(name, count)
