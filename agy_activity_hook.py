from __future__ import annotations

import ctypes, json, os, re, subprocess, sys, tempfile, time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE_DIR, "antigravity_activity.json")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
STALE_S, SUB_STALE_S, MAX_ROLES, MAX_DONE = 180.0, 300.0, 30, 40
AUTO_LAUNCH_COOLDOWN_S = 8.0
MUTEX_NAME = "Local\\GeminiChanDesktopPetMutex"
WIN_CLASS = "GeminiChanDesktopPetWindow"
_CID_RE = re.compile(r'"conversationId"\s*:\s*"([^"]+)"')
_SND_RE = re.compile(r"sender=([0-9a-fA-F-]{8,})")

def _unquote(v: Any) -> str:
    s = "" if v is None else str(v).strip()
    if len(s) >= 2 and s[0] == s[-1] == '"':
        try:
            d = json.loads(s)
            if isinstance(d, str):
                return d.strip()
        except Exception:
            pass
    return s

def _parse_ts(v: Any) -> Optional[float]:
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        dt = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    except Exception:
        return None

def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default

def _trim(d: Dict[str, Any], cap: int) -> None:
    while len(d) > cap:
        d.pop(next(iter(d)), None)

def _read_state() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return {
                "active": d["active"] if isinstance(d.get("active"), dict) else {},
                "subagents": d["subagents"] if isinstance(d.get("subagents"), dict) else {},
                "subagentRoles": d["subagentRoles"] if isinstance(d.get("subagentRoles"), dict) else {},
                "finishedSubagents": d["finishedSubagents"] if isinstance(d.get("finishedSubagents"), dict) else {},
                "lastFinishedAt": _safe_float(d.get("lastFinishedAt")),
                "lastAutoLaunchAt": _safe_float(d.get("lastAutoLaunchAt")),
            }
    except Exception:
        pass
    return {"active": {}, "subagents": {}, "subagentRoles": {}, "finishedSubagents": {}, "lastFinishedAt": 0.0, "lastAutoLaunchAt": 0.0}

def _write_atomic(state: dict) -> None:
    data = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".agy_act_", suffix=".tmp", dir=BASE_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        for i in range(4):
            try:
                os.replace(tmp, STATE_PATH)
                tmp = None
                return
            except PermissionError:
                if i < 3:
                    time.sleep(0.015 * (i + 1))
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass

def _tail_jsonl(path: str, max_bytes: int = 65536) -> List[dict]:
    if not path or not os.path.isfile(path):
        return []
    out: List[dict] = []
    try:
        sz = os.path.getsize(path)
        with open(path, "rb") as f:
            if sz > max_bytes:
                f.seek(sz - max_bytes)
                raw = f.read()
                nl = raw.find(b"\n")
                raw = raw[nl + 1:] if nl >= 0 else b""
            else:
                raw = f.read()
        for ln in raw.decode("utf-8", errors="ignore").splitlines():
            if ln.strip():
                try:
                    o = json.loads(ln)
                    if isinstance(o, dict):
                        out.append(o)
                except Exception:
                    pass
    except Exception:
        return []
    return out

def _parse_id_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [s for x in raw if (s := _unquote(x))]
    if isinstance(raw, str):
        try:
            p = json.loads(raw)
            if isinstance(p, list):
                return [s for x in p if (s := _unquote(x))]
        except Exception:
            pass
    return []

def _sync_transcript(pid: str, tpath: str, subs: dict, active: dict, roles: dict, done: dict, now: float) -> None:
    pending_roles: List[str] = []
    cands: Dict[str, dict] = {}
    for obj in _tail_jsonl(tpath):
        et, si, ts = obj.get("type"), obj.get("step_index"), _parse_ts(obj.get("created_at"))
        sv = si if isinstance(si, int) else -1
        if et == "PLANNER_RESPONSE":
            for tc in (obj.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                tn, ta = str(tc.get("name") or ""), tc.get("args") if isinstance(tc.get("args"), dict) else {}
                if tn == "invoke_subagent":
                    pending_roles.append(_unquote(ta.get("Role")) or _unquote(ta.get("TypeName")) or "子智能体")
                elif tn == "manage_subagents":
                    act = _unquote(ta.get("Action")).lower()
                    if act == "kill_all":
                        for cm in cands.values():
                            cm["done"] = True
                    elif act == "kill":
                        for cid in _parse_id_list(ta.get("ConversationIds")):
                            if cid in cands:
                                cands[cid]["done"] = True
                elif tn == "send_message":
                    rec = _unquote(ta.get("Recipient"))
                    if rec and rec != pid and (rec in cands or rec in roles) and ts is not None and now - ts <= SUB_STALE_S:
                        r = cands[rec]["role"] if rec in cands else str(roles.get(rec) or "子智能体")
                        cands[rec] = {"role": r, "step": sv, "ts": ts, "done": False}
        elif et == "GENERIC" and "Created the following subagent:" in (c := str(obj.get("content", ""))):
            m = _CID_RE.search(c)
            if m and m.group(1) != pid:
                cid = m.group(1)
                role = pending_roles.pop(0) if pending_roles else str(roles.get(cid) or "子智能体")
                roles[cid] = role
                cands[cid] = {"role": role, "step": sv, "ts": ts if ts is not None else now, "done": False}
        elif et == "SYSTEM_MESSAGE" and (m := _SND_RE.search(str(obj.get("content", "")))):
            sid = m.group(1)
            if sid in cands and sv > cands[sid]["step"]:
                cands[sid]["done"] = True
            elif isinstance(subs.get(sid), dict) and subs[sid].get("parentId") == pid and sv > int(subs[sid].get("createdStepIdx", -1)):
                subs.pop(sid, None)
                active.pop(sid, None)
                done[sid] = now

    for cid, cm in cands.items():
        if cm["done"]:
            if cid in subs:
                subs.pop(cid, None)
                active.pop(cid, None)
            done[cid] = max(_safe_float(done.get(cid)), now)
        elif now - cm["ts"] <= SUB_STALE_S and cm["ts"] > _safe_float(done.get(cid)):
            prev = subs.get(cid) if isinstance(subs.get(cid), dict) else {}
            subs[cid] = {"parentId": pid, "role": cm["role"], "typeName": str(prev.get("typeName") or ""),
                         "createdStepIdx": cm["step"], "startedAt": _safe_float(prev.get("startedAt"), cm["ts"]), "updatedAt": now}
            roles[cid] = cm["role"]
    _trim(roles, MAX_ROLES)
    _trim(done, MAX_DONE)

def _drop_child(cid: str, subs: dict, active: dict, done: dict, now: float) -> None:
    subs.pop(cid, None)
    active.pop(cid, None)
    done[cid] = now

def _read_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _auto_launch_enabled() -> bool:
    return bool(_read_config().get("auto_launch_on_antigravity", True))

def _is_pet_running() -> bool:
    if os.name != "nt":
        return False
    try:
        k32 = ctypes.windll.kernel32
        u32 = ctypes.windll.user32
        k32.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k32.OpenMutexW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int
        u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.FindWindowW.restype = ctypes.c_void_p
        h = k32.OpenMutexW(0x00100000, False, MUTEX_NAME)
        if h:
            k32.CloseHandle(h)
            return True
        return bool(u32.FindWindowW(WIN_CLASS, None))
    except Exception:
        return False

def _resolve_launch_cmd() -> Optional[List[str]]:
    cfg_exe = str(_read_config().get("auto_launch_exe") or "").strip()
    if cfg_exe and os.path.isfile(cfg_exe):
        return [cfg_exe]
    pet_py = os.path.join(BASE_DIR, "pet_app.py")
    if os.path.isfile(pet_py):
        pw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        return [pw if os.path.isfile(pw) else sys.executable, pet_py]
    for exe in (os.path.join(BASE_DIR, "Gemini桌宠.exe"), os.path.join(BASE_DIR, "dist", "Gemini桌宠", "Gemini桌宠.exe")):
        if os.path.isfile(exe):
            return [exe]
    return None

def _maybe_auto_launch(st: dict, now: float) -> bool:
    if not _auto_launch_enabled():
        return False
    if now - _safe_float(st.get("lastAutoLaunchAt")) < AUTO_LAUNCH_COOLDOWN_S:
        return False
    if _is_pet_running():
        return False
    cmd = _resolve_launch_cmd()
    if not cmd:
        return False
    try:
        cwd = os.path.dirname(cmd[-1]) or BASE_DIR
        subprocess.Popen(
            cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=0x00000200 | 0x00000008 | 0x08000000,
        )
        st["lastAutoLaunchAt"] = now
        return True
    except Exception:
        return False

def main() -> None:
    ev = sys.argv[1].strip() if len(sys.argv) > 1 else ""
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        p = json.loads(raw) if raw else {}
        p = p if isinstance(p, dict) else {}
        ev = str(p.get("hookEventName") or ev)
        cid, tpath, now = str(p.get("conversationId") or "default"), str(p.get("transcriptPath") or ""), time.time()
        si = int(p["stepIdx"]) if isinstance(p.get("stepIdx"), (int, float)) else None
        st = _read_state()
        active, subs, roles, done = st["active"], st["subagents"], st["subagentRoles"], st["finishedSubagents"]
        for d, ttl in ((active, STALE_S), (subs, SUB_STALE_S)):
            for k in [k for k, v in list(d.items()) if not isinstance(v, dict) or now - _safe_float(v.get("updatedAt")) > ttl]:
                d.pop(k, None)

        if ev in ("PreInvocation", "PostToolUse"):
            prev = active.get(cid) if isinstance(active.get(cid), dict) else {}
            tc = p.get("toolCall") if isinstance(p.get("toolCall"), dict) else {}
            tn, ta = (str(tc.get("name", "")) if tc else str(prev.get("lastTool", ""))), (tc.get("args") if isinstance(tc.get("args"), dict) else {})
            active[cid] = {"startedAt": _safe_float(prev.get("startedAt"), now), "updatedAt": now, "event": ev, "lastTool": tn}
            if cid in subs:
                subs[cid]["updatedAt"] = now
            elif tpath:
                _sync_transcript(cid, tpath, subs, active, roles, done, now)
            if ev == "PostToolUse":
                if tn == "send_message":
                    rec = _unquote(ta.get("Recipient"))
                    if rec and rec != cid and cid not in subs and rec in roles:
                        ps = subs.get(rec) if isinstance(subs.get(rec), dict) else {}
                        subs[rec] = {"parentId": cid, "role": str(ps.get("role") or roles[rec] or "子智能体"),
                                     "typeName": str(ps.get("typeName") or ""),
                                     "createdStepIdx": si if si is not None else int(ps.get("createdStepIdx", -1)),
                                     "startedAt": _safe_float(ps.get("startedAt"), now), "updatedAt": now}
                        done.pop(rec, None)
                elif tn == "manage_subagents":
                    act = _unquote(ta.get("Action")).lower()
                    targets = [k for k, v in list(subs.items()) if isinstance(v, dict) and v.get("parentId") == cid] if act == "kill_all" else (
                        _parse_id_list(ta.get("ConversationIds")) if act == "kill" else []
                    )
                    for t in targets:
                        _drop_child(t, subs, active, done, now)
                    _trim(done, MAX_DONE)
            _write_atomic(st)
            if _maybe_auto_launch(st, now):
                _write_atomic(st)
        elif ev == "Stop":
            if p.get("fullyIdle", True):
                active.pop(cid, None)
                if cid in subs:
                    subs.pop(cid, None)
                    done[cid] = now
                for k in [k for k, v in list(subs.items()) if isinstance(v, dict) and v.get("parentId") == cid]:
                    _drop_child(k, subs, active, done, now)
                _trim(done, MAX_DONE)
                st["lastFinishedAt"] = now
            else:
                prev = active.get(cid) if isinstance(active.get(cid), dict) else {}
                active[cid] = {"startedAt": _safe_float(prev.get("startedAt"), now), "updatedAt": now, "event": ev, "lastTool": str(prev.get("lastTool", ""))}
                if cid in subs:
                    subs[cid]["updatedAt"] = now
                elif tpath:
                    _sync_transcript(cid, tpath, subs, active, roles, done, now)
            _write_atomic(st)
    except Exception:
        pass
    sys.stdout.write(('{"injectSteps":[],"terminationBehavior":""}' if ev == "PreInvocation" else '{"decision":"allow"}' if ev == "Stop" else "{}") + "\n")
    sys.stdout.flush()

if __name__ == "__main__":
    main()
