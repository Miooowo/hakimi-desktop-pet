from __future__ import annotations

import ast, json, os, re, shutil, subprocess, threading, time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

_OTHER_RE = re.compile(r"claude|gpt|openai|anthropic|third[_ -]?party", re.I)
_GEMINI_RE = re.compile(r"gemini|neon|carbon|hydrogen", re.I)
_FIVE_H_RE = re.compile(r"five_hour|5_hour|5hour|5h|rolling|short_term|hourly|5\s*小时", re.I)
_WEEK_RE = re.compile(r"weekly|week|7d|7_day|seven_day|周额度|本周", re.I)
_PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_RESET_IN_RE = re.compile(r"(?:resets?\s*(?:in)?\s+|重置[倒计时]*[:：]?\s*)(?:(\d+)\s*d(?:ays?)?\s*)?(?:(\d+)\s*h(?:ours?|r)?\s*)?(?:(\d+)\s*m(?:in)?)?", re.I)
_EXCLUDED = {"config.json", "antigravity_activity.json", "quota_debug.log", "__pycache__"}

def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default

def _parse_iso(val: str) -> Optional[datetime]:
    try:
        dt = datetime.fromisoformat(val.strip().replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except Exception:
        return None

def is_christmas_season(today: Optional[date] = None) -> bool:
    d = today or date.today()
    return (d.month == 12 and 18 <= d.day <= 31) or (d.month == 1 and d.day == 1)

def resolve_quota_tier(weekly_pct: Optional[float], enabled: bool = True, preview_tier: int = 0) -> int:
    if preview_tier in (1, 2, 3):
        return preview_tier
    if not enabled or weekly_pct is None or weekly_pct > 60.0:
        return 0
    if weekly_pct <= 10.0:
        return 3
    if weekly_pct <= 30.0:
        return 2
    return 1

def resolve_active_skin(skin_mode: str, today: Optional[date] = None, sts2_running: bool = False, quota_tier: int = 0) -> str:
    if quota_tier in (1, 2, 3):
        return f"quota_t{quota_tier}"
    if sts2_running:
        return "necrobinder"
    mode = str(skin_mode or "auto").strip().lower()
    if mode in ("christmas", "default", "necrobinder"):
        return mode
    return "christmas" if is_christmas_season(today) else "default"

@dataclass
class QuotaBucket:
    remaining_pct: Optional[float] = None
    used: Optional[float] = None
    limit: Optional[float] = None
    remaining: Optional[float] = None
    reset_iso: Optional[str] = None
    reset_seconds: Optional[int] = None

    def format_pct(self) -> str:
        return "--" if self.remaining_pct is None else f"{int(round(max(0.0, min(100.0, self.remaining_pct))))}%"

    def seconds_until_reset(self) -> Optional[int]:
        if self.reset_iso and (dt := _parse_iso(self.reset_iso)):
            return max(0, int((dt - datetime.now(timezone.utc)).total_seconds()))
        return max(0, int(self.reset_seconds)) if self.reset_seconds is not None else None

    def format_countdown(self) -> str:
        s = self.seconds_until_reset()
        if s is None:
            return ""
        if s <= 60:
            return "即将重置"
        h, m = divmod(s // 60, 60)
        if h >= 24:
            d, rh = divmod(h, 24)
            return f"{d}天{rh}h后重置" if rh else f"{d}天后重置"
        return f"{h}h{m}m后重置" if (h and m) else (f"{h}h后重置" if h else f"{m}m后重置")

@dataclass
class QuotaSnapshot:
    five_hour: QuotaBucket = field(default_factory=QuotaBucket)
    weekly: QuotaBucket = field(default_factory=QuotaBucket)
    status: str = "idle"
    error_msg: str = ""
    updated_at: float = 0.0
    source: str = ""
    def has_data(self) -> bool: return self.five_hour.remaining_pct is not None or self.weekly.remaining_pct is not None

def _extract_bucket(d: Dict[str, Any]) -> QuotaBucket:
    def _first(keys):
        return next((d[k] for k in keys if _is_num(d.get(k))), None)
    b = QuotaBucket(used=_first(("used", "consumed")), limit=_first(("limit", "total", "max", "quota")),
                    remaining=_first(("remaining", "available", "left")))
    if (v := _first(("remaining_percent", "remainingPercent", "remaining_pct", "pct_remaining", "percent_remaining"))) is not None:
        b.remaining_pct = float(v)
    elif (v := _first(("remainingFraction", "remaining_fraction", "fraction_remaining"))) is not None:
        b.remaining_pct = float(v) * (100.0 if float(v) <= 1.0 else 1.0)
    elif (v := _first(("used_percent", "usedPercent", "used_pct"))) is not None:
        b.remaining_pct = 100.0 - float(v)
    elif (v := _first(("usedFraction", "used_fraction"))) is not None:
        b.remaining_pct = 100.0 - float(v) * (100.0 if float(v) <= 1.0 else 1.0)
    elif b.limit and b.limit > 0:
        b.remaining_pct = (b.remaining / b.limit * 100.0) if b.remaining is not None else ((1.0 - b.used / b.limit) * 100.0 if b.used is not None else None)
    if b.remaining_pct is not None:
        b.remaining_pct = max(0.0, min(100.0, b.remaining_pct))
    b.reset_iso = next((d[k].strip() for k in ("reset_time", "resetTime", "resetAt", "reset_at", "resetsAt", "resets_at", "next_reset")
                        if isinstance(d.get(k), str) and d[k].strip()), None)
    if (v := _first(("reset_in_seconds", "resetInSeconds", "seconds_until_reset", "ttl_seconds"))) is not None:
        b.reset_seconds = int(v)
    return b

def _is_gemini(s: str) -> bool:
    return bool(_GEMINI_RE.search(s)) and not _OTHER_RE.search(s)

def parse_agy_usage_json(raw_text: str) -> Optional[QuotaSnapshot]:
    text = raw_text.strip()
    if not text:
        return None
    idx = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if idx < 0:
        return None
    try:
        data = json.loads(text[idx:])
    except Exception:
        return None
    snap = QuotaSnapshot(status="ok", updated_at=time.time(), source="agy usage --json")

    def _assign(lbl: str, d: dict) -> None:
        ln = lbl.lower().replace("-", "_").replace(" ", "_")
        if (b := _extract_bucket(d)).remaining_pct is not None:
            if _FIVE_H_RE.search(ln) and snap.five_hour.remaining_pct is None:
                snap.five_hour = b
            elif _WEEK_RE.search(ln) and snap.weekly.remaining_pct is None:
                snap.weekly = b

    def inspect_node(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, dict):
                    _assign(k, v)

    def walk(obj: Any, path: str = "", in_gem: bool = False) -> None:
        if isinstance(obj, dict):
            lbl = " ".join(str(obj.get(k, "")) for k in ("id", "name", "model", "modelGroup", "model_group", "pool", "bucket", "window", "period", "type"))
            if not _OTHER_RE.search(lbl + " " + path):
                lg = in_gem or _is_gemini(lbl) or _is_gemini(path)
                if lg:
                    inspect_node(obj)
                    _assign(lbl, obj)
                for k, v in obj.items():
                    if not _OTHER_RE.search(k):
                        walk(v, f"{path}.{k}" if path else k, lg or _is_gemini(k))
        elif isinstance(obj, list):
            for item in obj:
                walk(item, path, in_gem)

    walk(data)
    if not snap.has_data() and isinstance(data, dict):
        inspect_node(data)
        for w in ("usage", "quota", "quotas", "data", "summary"):
            inspect_node(data.get(w))
    return snap if snap.has_data() else None

def parse_agy_usage_text(raw_text: str) -> Optional[QuotaSnapshot]:
    if not raw_text:
        return None
    snap = QuotaSnapshot(status="ok", updated_at=time.time(), source="agy usage")
    in_other = in_gem = False
    for line in (ln.strip() for ln in re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", raw_text).splitlines() if ln.strip()):
        if _OTHER_RE.search(line):
            in_other, in_gem = True, False
            continue
        if _is_gemini(line):
            in_gem, in_other = True, False
        if in_other:
            continue
        lbl = re.split(r"[\(（]|resets?\b|重置", line, maxsplit=1, flags=re.I)[0]
        is_w, is_5 = bool(_WEEK_RE.search(lbl)), bool(_FIVE_H_RE.search(lbl))
        if not (is_w or is_5):
            continue
        m = _PCT_RE.search(line)
        if not m:
            continue
        val = float(m.group(1))
        if re.search(r"used|已用", line, re.I) and not re.search(r"remain|剩余", line, re.I):
            val = max(0.0, 100.0 - val)
        b = QuotaBucket(remaining_pct=max(0.0, min(100.0, val)))
        rm = _RESET_IN_RE.search(line)
        if rm and any(rm.groups()):
            b.reset_seconds = int(rm.group(1) or 0) * 86400 + int(rm.group(2) or 0) * 3600 + int(rm.group(3) or 0) * 60
        if is_w and (snap.weekly.remaining_pct is None or in_gem):
            snap.weekly = b
        elif is_5 and (snap.five_hour.remaining_pct is None or in_gem):
            snap.five_hour = b
    return snap if snap.has_data() else None

def find_agy_executable(custom_path: str = "") -> Optional[str]:
    if custom_path and os.path.isfile(custom_path):
        return custom_path
    if found := (shutil.which("agy") or shutil.which("agy.exe")):
        return found
    la, up = os.environ.get("LOCALAPPDATA", ""), os.environ.get("USERPROFILE", "")
    for c in (os.path.join(la, "agy", "bin", "agy.exe"), os.path.join(la, "Programs", "agy", "agy.exe"),
              os.path.join(up, "AppData", "Local", "agy", "bin", "agy.exe"), os.path.join(up, ".agy", "bin", "agy.exe")):
        if c and os.path.isfile(c):
            return c
    return None

class QuotaMonitor:
    def __init__(self, config: dict, debug_log_path: Optional[str] = None) -> None:
        self.config, self.debug_log_path = config, debug_log_path
        self._lock = threading.Lock()
        self.snapshot = QuotaSnapshot(status="idle")
        self._alerts: List[Tuple[str, str]] = []
        self._fetching = False
        self._last_poll_ts, self._last_periodic_ts = 0.0, time.time()
        self._tier_5h = self._tier_wk = 100
        self._prev_5h: Optional[float] = None

    def get_snapshot(self) -> QuotaSnapshot:
        with self._lock:
            return self.snapshot

    def pop_alerts(self) -> List[Tuple[str, str]]:
        with self._lock:
            out, self._alerts = list(self._alerts), []
            return out

    def tick(self) -> None:
        if not self.config.get("quota_enabled", True):
            return
        now = time.time()
        interval = max(60.0, _safe_float(self.config.get("quota_poll_minutes", 3), 3.0) * 60.0)
        if not self._fetching and (self._last_poll_ts == 0.0 or now - self._last_poll_ts >= interval):
            self.refresh_async(False)
        if self.config.get("quota_periodic_remind", False):
            period = max(300.0, _safe_float(self.config.get("quota_periodic_minutes", 30), 30.0) * 60.0)
            if now - self._last_periodic_ts >= period:
                self._last_periodic_ts = now
                snap = self.get_snapshot()
                if snap.status == "ok" and snap.has_data():
                    with self._lock:
                        self._alerts.append(("info", self.format_summary_bubble(snap)))

    def refresh_async(self, announce_on_complete: bool = False) -> None:
        with self._lock:
            if self._fetching:
                return
            self._fetching, self._last_poll_ts = True, time.time()
            if self.snapshot.status == "idle":
                self.snapshot = QuotaSnapshot(status="loading")
        threading.Thread(target=self._worker, args=(announce_on_complete,), daemon=True).start()

    def _worker(self, announce: bool) -> None:
        try:
            self._apply_snapshot(self._fetch(), announce)
        finally:
            with self._lock:
                self._fetching = False

    def _fetch(self) -> QuotaSnapshot:
        exe = find_agy_executable(str(self.config.get("agy_path", "")))
        if not exe:
            return QuotaSnapshot(status="no_cli", error_msg="未检测到官方 agy CLI，请先安装并登录一次 agy", updated_at=time.time())
        raw_outputs, login_hint = [], False
        for args in ([exe, "usage", "--json"], [exe, "usage"]):
            try:
                proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=15, creationflags=0x08000000)
            except subprocess.TimeoutExpired:
                return QuotaSnapshot(status="error", error_msg="查询 agy 额度超时，稍后会自动重试", updated_at=time.time())
            except Exception as exc:
                return QuotaSnapshot(status="error", error_msg=f"调用 agy 失败：{exc}", updated_at=time.time())
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            raw_outputs.append((args, proc.returncode, combined))
            if "--json" in args and (parsed := parse_agy_usage_json(proc.stdout or "")):
                return parsed
            if parsed := parse_agy_usage_text(combined):
                return parsed
            if re.search(r"not signed in|sign in|login|authenticate|unauthenticated", combined, re.I):
                login_hint = True
        if login_hint:
            return QuotaSnapshot(status="not_logged_in", error_msg="agy 尚未登录，请在终端运行 agy 完成登录", updated_at=time.time())
        if self.debug_log_path:
            try:
                with open(self.debug_log_path, "w", encoding="utf-8") as f:
                    for args, rc, out in raw_outputs:
                        f.write(f"CMD: {args} (rc={rc})\n{out}\n{'='*40}\n")
            except Exception:
                pass
        return QuotaSnapshot(status="parse_error", error_msg="已调用 agy，但未识别到 5h/周额度字段（已记录日志）", updated_at=time.time())

    def _check_bucket_alert(self, pct: float, tier: int, thresh: float, cd: str, label: str) -> Tuple[int, Optional[Tuple[str, str]]]:
        tail = f"（{cd}）" if cd else ""
        if pct <= 0.5 and tier > 0:
            return 0, ("low", f"警报喵！Gemini {label}已用尽{tail}")
        if pct <= min(10.0, thresh) and tier > 10:
            return 10, ("low", f"注意喵！{label}仅剩 {int(round(pct))}%{tail}")
        if pct <= thresh and tier > int(thresh):
            return int(thresh), ("low", f"提醒~ Gemini {label}还剩 {int(round(pct))}%{tail}")
        return (100 if pct > thresh + 5.0 else tier), None

    def _apply_snapshot(self, snap: QuotaSnapshot, announce: bool) -> None:
        alerts: List[Tuple[str, str]] = []
        if snap.status == "ok" and snap.has_data():
            if announce:
                alerts.append(("info", self.format_summary_bubble(snap)))
            if self.config.get("quota_low_alert", True):
                thresh = _safe_float(self.config.get("quota_low_threshold", 20), 20.0)
                if (p5 := snap.five_hour.remaining_pct) is not None:
                    if self._prev_5h is not None and self._prev_5h < 85.0 and p5 >= 98.0:
                        alerts.append(("celebrate", "叮咚☆ Gemini 5小时额度已满血刷新！"))
                        self._tier_5h = 100
                    self._tier_5h, a = self._check_bucket_alert(p5, self._tier_5h, thresh, snap.five_hour.format_countdown(), "5小时额度")
                    if a:
                        alerts.append(a)
                    self._prev_5h = p5
                if (pw := snap.weekly.remaining_pct) is not None:
                    self._tier_wk, a = self._check_bucket_alert(pw, self._tier_wk, thresh, "", "本周额度")
                    if a:
                        alerts.append(a)
        elif announce:
            msg = {"no_cli": "未找到 agy CLI，右键可看一步安装教程~", "not_logged_in": "请先在终端运行 agy 登录账号喵~"}.get(
                snap.status, snap.error_msg or "暂时没查到额度，稍后再试~"
            )
            alerts.append(("warn", msg))
        with self._lock:
            self.snapshot = snap
            self._alerts.extend(alerts)

    @staticmethod
    def format_summary_bubble(snap: QuotaSnapshot) -> str:
        parts = []
        if snap.five_hour.remaining_pct is not None:
            cd = snap.five_hour.format_countdown().replace("后重置", "")
            parts.append(f"5h剩{snap.five_hour.format_pct()}" + (f"({cd})" if cd else ""))
        if snap.weekly.remaining_pct is not None:
            parts.append(f"周剩{snap.weekly.format_pct()}")
        return "Gemini额度: " + " | ".join(parts) if parts else "暂无 Gemini 额度数据~"

class AntigravityActivityMonitor:
    def __init__(self, state_path: str, stale_seconds: float = 180.0, subagent_stale_seconds: float = 300.0) -> None:
        self.state_path, self.stale_seconds, self.subagent_stale_seconds = state_path, stale_seconds, subagent_stale_seconds
        self._last_sig = None
        self._active: dict = {}
        self._subs: dict = {}
        self.is_running, self.active_count, self.last_tool = False, 0, ""
        self.subagents: List[Dict[str, object]] = []

    def poll(self) -> bool:
        try:
            if not os.path.exists(self.state_path):
                self._last_sig, self._active, self._subs = None, {}, {}
                self.is_running, self.active_count, self.last_tool, self.subagents = False, 0, "", []
                return False
            st = os.stat(self.state_path)
            sig = (st.st_mtime_ns, st.st_size)
            if sig != self._last_sig:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self._active = d["active"] if isinstance(d, dict) and isinstance(d.get("active"), dict) else {}
                self._subs = d["subagents"] if isinstance(d, dict) and isinstance(d.get("subagents"), dict) else {}
                self._last_sig = sig
            elif not self.is_running and not self.subagents:
                return False
            now, cnt, latest_ts, latest_tool, live_subs = time.time(), 0, -1.0, "", []
            for e in self._active.values():
                if isinstance(e, dict) and now - (u := _safe_float(e.get("updatedAt"))) <= self.stale_seconds:
                    cnt += 1
                    if u >= latest_ts:
                        latest_ts, latest_tool = u, str(e.get("lastTool") or "")
            for cid, e in self._subs.items():
                if isinstance(e, dict) and now - (u := _safe_float(e.get("updatedAt"))) <= self.subagent_stale_seconds:
                    live_subs.append({"id": str(cid), "role": str(e.get("role") or "子智能体"),
                                      "parentId": str(e.get("parentId") or ""),
                                      "startedAt": _safe_float(e.get("startedAt"), u), "updatedAt": u})
            live_subs.sort(key=lambda item: (float(item["startedAt"]), str(item["id"])))
            self.active_count, self.subagents = cnt, live_subs
            self.is_running = cnt > 0 or bool(live_subs)
            self.last_tool = latest_tool if cnt > 0 else ""
            return self.is_running
        except Exception:
            return self.is_running

class UpdateMonitor:
    def __init__(self, base_dir: str, debounce_seconds: float = 2.0) -> None:
        self.base_dir = os.path.abspath(base_dir)
        self.sprites_dir = os.path.join(self.base_dir, "assets", "sprites")
        self.debounce_seconds = max(0.0, float(debounce_seconds))
        self.baseline = self._scan()
        self._seen = dict(self.baseline)
        self._change_ts = 0.0
        self._notified_sig = self._dismissed_sig = None
        self.update_available = False
        self.changed_files: List[str] = []

    def _scan(self) -> Dict[str, Tuple[int, int]]:
        snap: Dict[str, Tuple[int, int]] = {}
        for folder, prefix, exts in (
            (self.base_dir, "", (".py",)),
            (self.sprites_dir, "assets/sprites/", (".png", ".ico")),
            (os.path.join(self.sprites_dir, "christmas"), "assets/sprites/christmas/", (".png",)),
            (os.path.join(self.sprites_dir, "necrobinder"), "assets/sprites/necrobinder/", (".png",)),
            (os.path.join(self.sprites_dir, "necrobinder", "mini"), "assets/sprites/necrobinder/mini/", (".png",)),
            (os.path.join(self.sprites_dir, "quota_t1"), "assets/sprites/quota_t1/", (".png",)),
            (os.path.join(self.sprites_dir, "quota_t2"), "assets/sprites/quota_t2/", (".png",)),
            (os.path.join(self.sprites_dir, "quota_t3"), "assets/sprites/quota_t3/", (".png",)),
        ):
            if os.path.isdir(folder):
                try:
                    with os.scandir(folder) as it:
                        for e in it:
                            if e.name not in _EXCLUDED and not e.name.endswith(".tmp") and e.name.lower().endswith(exts) and e.is_file():
                                st = e.stat(); snap[prefix + e.name] = (int(st.st_size), int(st.st_mtime_ns))
                except OSError: pass
        return snap
    def _syntax_ok(self, changed: List[str]) -> bool:
        for rel in changed:
            fp = os.path.join(self.base_dir, rel.replace("/", os.sep))
            if rel.endswith(".py") and os.path.exists(fp):
                try:
                    with open(fp, "r", encoding="utf-8-sig") as f: ast.parse(f.read(), filename=rel)
                except (OSError, SyntaxError, ValueError, UnicodeDecodeError): return False
        return True

    def _diff(self, cur: Dict[str, Tuple[int, int]]) -> List[str]:
        return sorted(k for k in set(self.baseline) | set(cur) if self.baseline.get(k) != cur.get(k))

    def poll(self, defer_notification: bool = False) -> Tuple[bool, List[str]]:
        cur = self._scan()
        if cur == self.baseline:
            self._seen, self._change_ts, self.update_available, self.changed_files = dict(cur), 0.0, False, []
            return False, []
        changed = self._diff(cur)
        if cur != self._seen:
            self._seen, self._change_ts = dict(cur), time.monotonic()
            return False, changed
        if time.monotonic() - self._change_ts < self.debounce_seconds or not self._syntax_ok(changed):
            return False, changed
        self.update_available, self.changed_files = True, changed
        sig = tuple(sorted(cur.items()))
        if not defer_notification and sig != self._notified_sig and sig != self._dismissed_sig:
            self._notified_sig = sig
            return True, changed
        return False, changed

    def check_now(self) -> Tuple[bool, List[str], bool]:
        cur = self._scan()
        self._seen, self._change_ts = dict(cur), time.monotonic()
        if cur == self.baseline:
            self.update_available, self.changed_files = False, []
            return False, [], True
        changed = self._diff(cur)
        self.changed_files, self.update_available = changed, (ok := self._syntax_ok(changed))
        return True, changed, ok

    def dismiss_current(self) -> None:
        self._dismissed_sig = tuple(sorted(self._seen.items()))

class ChatGPTActivityMonitor:
    def __init__(self, config: dict, cpu_threshold: float = 0.12, fg_idle_limit: float = 60.0,
                 hold_seconds: float = 6.0, fg_cpu_threshold: float = 0.05, required_streak: int = 3) -> None:
        names = config.get("chatgpt_process_names") or ("chatgpt.exe",)
        self.exe_names = tuple(str(n).strip().lower() for n in names if str(n).strip()) or ("chatgpt.exe",)
        self.path_hints = ("openai.chatgpt", "openai.codex")
        self.cpu_threshold = float(cpu_threshold)
        self.fg_cpu_threshold = float(fg_cpu_threshold)
        self.fg_idle_limit = float(fg_idle_limit)
        self.hold_seconds = float(hold_seconds)
        self.required_streak = max(1, int(required_streak))
        self.is_running = self.is_working = False
        self.reason = ""
        self.cpu_ratio = 0.0
        self._prev_cpu: Dict[int, float] = {}
        self._prev_ts = 0.0
        self._cpu_streak = 0
        self._last_active_ts = 0.0

    def _reset(self) -> None:
        self.is_running = self.is_working = False
        self.reason, self.cpu_ratio = "", 0.0
        self._prev_cpu.clear()
        self._prev_ts = self._last_active_ts = 0.0
        self._cpu_streak = 0

    def poll(self, sampler=None, fg_getter=None, idle_getter=None, now: Optional[float] = None) -> bool:
        if sampler is None or fg_getter is None or idle_getter is None:
            from win32_layer import get_foreground_process_info, get_idle_seconds, sample_matching_processes
            sampler = sampler or sample_matching_processes
            fg_getter = fg_getter or get_foreground_process_info
            idle_getter = idle_getter or get_idle_seconds
        ts = time.monotonic() if now is None else float(now)
        procs = sampler(self.exe_names, self.path_hints)
        if not procs:
            self._reset()
            return False

        self.is_running = True
        new_worker = False
        cpu_ratio = 0.0
        if self._prev_cpu:
            dt = ts - self._prev_ts
            if dt >= 0.25:
                delta_cpu = sum(max(0.0, cpu - self._prev_cpu[pid]) for pid, (_, cpu) in procs.items() if pid in self._prev_cpu)
                cpu_ratio = delta_cpu / dt
            else:
                cpu_ratio = self.cpu_ratio
            new_worker = any(exe == "codex.exe" and pid not in self._prev_cpu for pid, (exe, _) in procs.items())
        self.cpu_ratio = cpu_ratio
        self._cpu_streak = (self._cpu_streak + 1) if (cpu_ratio >= self.cpu_threshold or new_worker) else 0

        fg_pid, _, _ = fg_getter()
        fg_match = fg_pid in procs
        # Require real task activity even when foregrounded (merely keeping ChatGPT open/silent does not count).
        fg_active = fg_match and (cpu_ratio >= self.fg_cpu_threshold or new_worker)
        bg_active = self._cpu_streak >= self.required_streak

        if fg_active or bg_active:
            self._last_active_ts = ts
            self.is_working = True
            self.reason = "foreground_busy" if fg_active else "active_cpu"
        elif self.is_working and (ts - self._last_active_ts) <= self.hold_seconds:
            self.reason = "cooldown"
        else:
            self.is_working = False
            self.reason = ""

        self._prev_cpu = {pid: cpu for pid, (_, cpu) in procs.items()}
        self._prev_ts = ts
        return self.is_working

class Sts2GameMonitor:
    def __init__(self, config: dict) -> None:
        names = config.get("sts2_process_names") or ("slaythespire2.exe", "slay the spire 2.exe", "sts2.exe")
        self.exe_names = tuple(str(n).strip().lower() for n in names if str(n).strip()) or ("slaythespire2.exe", "slay the spire 2.exe", "sts2.exe")
        self.is_running = False

    def poll(self, sampler=None) -> bool:
        if sampler is None:
            from win32_layer import sample_matching_processes
            sampler = sample_matching_processes
        self.is_running = bool(sampler(self.exe_names))
        return self.is_running
