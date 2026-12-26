from __future__ import annotations

import json, os, subprocess, sys, tempfile, threading, time
from typing import Dict, Optional

from claude_link import ClaudeLink
from monitors import (AntigravityActivityMonitor, ChatGPTActivityMonitor, QuotaBucket, QuotaMonitor,
                      QuotaSnapshot, Sts2GameMonitor, UpdateMonitor, is_christmas_season, resolve_active_skin,
                      resolve_quota_tier)
from pet_behavior import PetBehavior
from pet_renderer import MiniPetManager, PetRenderer
from win32_layer import (LayeredPetWindow, acquire_single_instance_mutex, enable_high_dpi,
                         get_cursor_pos, release_single_instance_mutex, show_confirm_dialog)

IS_FROZEN = bool(getattr(sys, "frozen", False))
BASE_DIR = os.path.dirname(os.path.abspath(sys.executable)) if IS_FROZEN else os.path.dirname(os.path.abspath(__file__))
RESOURCE_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
SPRITE_DIR = os.path.join(RESOURCE_DIR, "assets", "sprites")
ICON_PATH = os.path.join(SPRITE_DIR, "gemini_pet.ico")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
QUOTA_DEBUG_LOG = os.path.join(BASE_DIR, "quota_debug.log")
ACTIVITY_FILE = os.path.join(BASE_DIR, "antigravity_activity.json")
if IS_FROZEN and not os.path.exists(ACTIVITY_FILE):
    _fallback_activity = os.path.join(os.path.expanduser("~"), ".gemini", "antigravity", "scratch", "gemini-desktop-pet", "antigravity_activity.json")
    if os.path.exists(_fallback_activity):
        ACTIVITY_FILE = _fallback_activity

DEFAULT_CONFIG: Dict[str, object] = {
    "size": "medium", "snap_to_taskbar": True, "auto_walk": True, "topmost": True, "show_bubbles": True,
    "watch_antigravity_tasks": True, "quota_enabled": True, "quota_show_hud": True, "quota_low_alert": True,
    "quota_low_threshold": 20, "quota_periodic_remind": False, "quota_periodic_minutes": 30,
    "quota_poll_minutes": 3, "agy_path": "", "update_check_enabled": True, "update_auto_prompt": True,
    "show_subagent_minis": True, "watch_chatgpt_desktop": True, "chatgpt_process_names": ["chatgpt.exe"],
    "skin": "auto", "watch_sts2_game": True, "quota_outfit_enabled": True, "link_claude": True,
    "auto_launch_on_antigravity": True,
    "sts2_process_names": ["slaythespire2.exe", "slay the spire 2.exe", "sts2.exe"],
}

CMD_SIZE = {101: "small", 102: "medium", 103: "large"}
CMD_SKIN = {111: "auto", 112: "default", 113: "christmas", 114: "necrobinder"}
CMD_SNAP, CMD_WALK, CMD_TOP, CMD_BUB, CMD_WATCH, CMD_MINIS, CMD_WATCH_GPT, CMD_WATCH_STS2, CMD_QUOTA_OUTFIT, CMD_LINK_CLAUDE, CMD_AUTO_LAUNCH = 201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211
CMD_PAT, CMD_SIT, CMD_SLEEP, CMD_THINK, CMD_WAKE, CMD_CODE, CMD_PREV_MINIS, CMD_PREV_SULK, CMD_CLAUDE_CHAT = 301, 302, 303, 304, 305, 306, 307, 308, 309
CMD_RESET, CMD_Q_REF, CMD_Q_HUD, CMD_Q_LOW, CMD_Q_PER, CMD_Q_GUIDE = 401, 501, 502, 503, 504, 505
CMD_Q_PREV = {510: 0, 511: 1, 512: 2, 513: 3}
CMD_UPD_CHK, CMD_UPD_ASK, CMD_RESTART, CMD_EXIT = 601, 602, 998, 999
AGY_GUIDE = (
    "桌宠通过调用 Google 官方 Antigravity CLI 命令 `agy usage --json` 安全读取你的 5 小时滚动用量和周剩余额度。\n\n"
    "配置只需 2 步：\n"
    "1. 打开 Windows PowerShell，运行官方安装命令：\n   irm https://antigravity.google/cli/install.ps1 | iex\n\n"
    "2. 重开终端并运行 `agy`，使用你的 Google 账号完成一次登录。\n\n"
    "完成后回到桌宠，右键 -> Gemini 额度提醒 -> 立即刷新并播报额度 即可看到实时 5h / 周剩余额度！\n"
    "（如果 agy 安装在自定义路径，可在 config.json 中填写 agy_path。）"
)

def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except Exception:
        pass
    return cfg

def save_config(cfg: dict) -> None:
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".cfg_", suffix=".tmp", dir=BASE_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
        tmp = None
    except Exception:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass

class GeminiDesktopPetApp:
    def __init__(self, fps: int = 30, start_quota_poll: bool = True, instance_mutex: Optional[int] = None) -> None:
        self._instance_mutex: Optional[int] = instance_mutex
        self.config = load_config()
        self.sts2_monitor = Sts2GameMonitor(self.config)
        if self.config.get("watch_sts2_game", True):
            self.sts2_monitor.poll()
        sts2_on = bool(self.config.get("watch_sts2_game", True)) and self.sts2_monitor.is_running
        self.active_skin = resolve_active_skin(str(self.config.get("skin", "auto")), sts2_running=sts2_on)
        self.renderer = PetRenderer(SPRITE_DIR, size_preset=str(self.config.get("size", "medium")), skin=self.active_skin)
        self.behavior = PetBehavior(self.config, skin=self.active_skin)
        self.claude_link = ClaudeLink(self.config, self.behavior)
        self.behavior.on_user_touch = self.claude_link.notify
        self.quota_monitor = QuotaMonitor(self.config, debug_log_path=QUOTA_DEBUG_LOG)
        self.activity_monitor = AntigravityActivityMonitor(ACTIVITY_FILE)
        self.chatgpt_monitor = ChatGPTActivityMonitor(self.config)
        self.update_monitor = UpdateMonitor(BASE_DIR, debounce_seconds=2.0)
        self.mini_manager = MiniPetManager(self.renderer.atlas, self.renderer.sprite_size,
                                           on_context_menu=self._on_context_menu, topmost=bool(self.config.get("topmost", True)))
        self.window = LayeredPetWindow(self.renderer.canvas_w, self.renderer.canvas_h, fps=fps,
                                       icon_path=ICON_PATH, tooltip="Gemini娘 桌面宠物（右键查看额度与菜单）")
        self.window.set_topmost(bool(self.config.get("topmost", True)))
        self._last_tick = time.perf_counter()
        self._zorder_acc = self._activity_acc = self._chatgpt_acc = self._update_acc = 0.0
        self._last_sub_cnt = 0
        self._quota_preview_tier = 0
        self._update_prompt_open = self._pending_restart = self._pending_dismiss = False

        w = self.window
        w.on_tick, w.on_context_menu = self._on_tick, self._on_context_menu
        w.on_mouse_down = lambda lx, ly: (w.capture_mouse(), self.behavior.handle_mouse_down(*get_cursor_pos()))
        w.on_mouse_move = lambda lx, ly: self.behavior.handle_mouse_move(*get_cursor_pos(), lx, ly, self.renderer.sprite_rect)
        w.on_mouse_up = lambda lx, ly: (w.release_mouse(), self.behavior.handle_mouse_up(*get_cursor_pos()))
        w.on_mouse_leave = lambda: setattr(self.behavior, "last_hover_local", None)
        w.on_double_click = lambda lx, ly: self.behavior.handle_double_click()
        w.on_tray_left_click = lambda: (w.set_topmost(bool(self.config.get("topmost", True))), self.behavior.trigger_wake())
        if start_quota_poll and self.config.get("quota_enabled", True):
            self.quota_monitor.refresh_async(False)
        self._render_now()

    def _render_now(self) -> None:
        show_hud = bool(self.config.get("quota_enabled", True)) and bool(self.config.get("quota_show_hud", True))
        frame, wx, wy = self.renderer.render(self.behavior, quota=self.quota_monitor.get_snapshot(), show_quota_hud=show_hud)
        self.window.render_frame(frame, wx, wy)

    def _process_quota_alerts(self) -> None:
        alerts = self.quota_monitor.pop_alerts()
        if not alerts:
            return
        kind, msg = alerts[-1]
        if kind == "low":
            self.claude_link.notify("low_quota")
        if kind == "low" and self.behavior.state not in (PetBehavior.STATE_DRAG, PetBehavior.STATE_FALL):
            self.behavior.set_state(PetBehavior.STATE_POKE, 1.15)
            self.behavior.squash_x, self.behavior.squash_y = 0.88, 1.14
        elif kind == "celebrate" and self.behavior.state not in (PetBehavior.STATE_DRAG, PetBehavior.STATE_FALL):
            self.behavior.set_state(PetBehavior.STATE_PAT, 2.2)
            self.behavior._burst_sparkles(8)
        self.behavior.say(msg, {"low": 5.5, "celebrate": 5.0, "warn": 4.5}.get(kind, 4.2))

    def _on_tick(self) -> None:
        if self._pending_restart:
            self._pending_restart = False
            self._restart_app()
            return
        if self._pending_dismiss:
            self._pending_dismiss = False
            self.update_monitor.dismiss_current()
            self.behavior.say("好哒~ 想更新时随时右键点重启桌宠哦~", 3.2)

        now = time.perf_counter()
        dt, self._last_tick = now - self._last_tick, now
        self._zorder_acc += dt
        check_z = False
        if self._zorder_acc >= 0.25:
            self._zorder_acc, check_z = 0.0, not self.window._menu_open
            if check_z:
                self.window.ensure_above_taskbar()

        self._activity_acc += dt
        ag_polled = False
        if self._activity_acc >= 0.35:
            self._activity_acc, ag_polled = 0.0, True
            if self.config.get("watch_antigravity_tasks", True):
                self.activity_monitor.poll()
                subs = self.activity_monitor.subagents if self.config.get("show_subagent_minis", True) else []
                if len(subs) > self._last_sub_cnt > -1:
                    if self.active_skin == "necrobinder":
                        msg = "契约召唤奥斯提来帮忙啦☆" if len(subs) == 1 else f"契约召唤 {len(subs)} 只奥斯提帮忙啦☆"
                    else:
                        msg = "召唤小Gemini娘来帮忙啦☆" if len(subs) == 1 else f"召唤 {len(subs)} 只小Gemini娘帮忙啦☆"
                    self.behavior.say(msg, 3.1)
                    self.behavior._burst_sparkles(4)
                self._last_sub_cnt = len(subs)
                self.mini_manager.sync_subagents(subs, self.behavior.x, self.behavior.y)
            else:
                self._last_sub_cnt = 0
                self.mini_manager.sync_subagents([], self.behavior.x, self.behavior.y)

        self._chatgpt_acc += dt
        gpt_polled = False
        if self._chatgpt_acc >= 1.2:
            self._chatgpt_acc, gpt_polled = 0.0, True
            if self.config.get("watch_chatgpt_desktop", True):
                self.chatgpt_monitor.poll()
            if self.config.get("watch_sts2_game", True):
                self.sts2_monitor.poll()
            self._apply_skin(announce=True)

        if ag_polled or gpt_polled:
            ag_running = bool(self.config.get("watch_antigravity_tasks", True)) and self.activity_monitor.is_running
            gpt_working = bool(self.config.get("watch_chatgpt_desktop", True)) and self.chatgpt_monitor.is_working
            self.behavior.set_antigravity_running(ag_running)
            self.behavior.set_chatgpt_sulking(gpt_working and not ag_running)

        self._update_acc += dt
        if self._update_acc >= 3.0:
            self._update_acc = 0.0
            if str(self.config.get("skin", "auto")) == "auto":
                self._apply_skin(announce=True)
            if self.config.get("update_check_enabled", True):
                notify, changed = self.update_monitor.poll(defer_notification=self.behavior.external_coding_active or self._update_prompt_open)
                if notify:
                    self.behavior.say("检测到桌宠有新更新☆ 是否重启应用更新？", 5.0)
                    self.behavior._burst_sparkles(5)
                    if self.config.get("update_auto_prompt", True):
                        self._prompt_update_async(changed)

        self.quota_monitor.tick()
        self._process_quota_alerts()
        self.claude_link.tick()
        self.behavior.update(dt)
        self.mini_manager.update_and_render(dt, self.behavior.x, self.behavior.y, bool(self.config.get("topmost", True)), check_z)
        self._render_now()

    def _prompt_update_async(self, changed: list) -> None:
        if self._update_prompt_open:
            return
        self._update_prompt_open = True
        lines = "\n".join(f"• {n}" for n in changed[:6]) + (f"\n等共 {len(changed)} 个文件" if len(changed) > 6 else "")
        msg = f"检测到 Gemini娘 桌宠有新的程序或素材更新：\n\n{lines}\n\n是否立即重启桌宠以应用更新？\n（选择“否”可在稍后通过右键菜单随时重启更新）"

        def worker() -> None:
            try:
                if show_confirm_dialog("Gemini娘 桌宠检测到更新", msg, None):
                    self._pending_restart = True
                else:
                    self._pending_dismiss = True
            finally:
                self._update_prompt_open = False

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _build_restart_command() -> list:
        if IS_FROZEN:
            return [sys.executable, "--delay", "0.35"]
        pw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        return [pw if os.path.isfile(pw) else sys.executable, os.path.abspath(__file__), "--delay", "0.35"]

    def _restart_app(self) -> None:
        save_config(self.config)
        release_single_instance_mutex(self._instance_mutex)
        self._instance_mutex = None
        try:
            subprocess.Popen(self._build_restart_command(), cwd=BASE_DIR, close_fds=True,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS)
        except Exception as exc:
            self._instance_mutex = acquire_single_instance_mutex()
            self.behavior.say(f"重启失败喵：{exc}", 4.0)
            return
        self.claude_link.stop()
        self.mini_manager.close_all()
        self.window.close()

    def _on_context_menu(self, sx: int, sy: int) -> None:
        c, snap, cur_sz = self.config, self.quota_monitor.get_snapshot(), str(self.config.get("size", "medium"))
        if snap.status == "ok" and snap.has_data():
            cd5, cdw = snap.five_hour.format_countdown(), snap.weekly.format_countdown()
            qinfo = [("info", f"5小时剩余: {snap.five_hour.format_pct()}" + (f"（{cd5}）" if cd5 else "")),
                     ("info", f"本周剩余: {snap.weekly.format_pct()}" + (f"（{cdw}）" if cdw else ""))]
        else:
            qinfo = [("info", {"loading": "状态: 正在查询 agy 额度...", "no_cli": "状态: 未检测到 agy CLI",
                               "not_logged_in": "状态: agy CLI 尚未登录"}.get(snap.status, f"状态: {snap.error_msg or '等待查询'}"))]
        qsub = qinfo + [None, (CMD_Q_REF, "立即刷新并播报额度", False), (CMD_Q_HUD, "头顶常驻迷你额度条", bool(c.get("quota_show_hud", True))),
                        (CMD_Q_LOW, f"低额度主动气泡预警 (<={int(c.get('quota_low_threshold', 20))}%)", bool(c.get("quota_low_alert", True))),
                        (CMD_Q_PER, f"每{int(c.get('quota_periodic_minutes', 30))}分钟定时气泡播报", bool(c.get("quota_periodic_remind", False))),
                        None, (CMD_Q_GUIDE, "查看 agy CLI 安装与登录指引", False)]
        usub = [("info", f"状态: 检测到 {len(self.update_monitor.changed_files)} 个文件已更新" if self.update_monitor.update_available else "状态: 当前已是最新版本"),
                None, (CMD_UPD_CHK, "立即检测更新", False), (CMD_UPD_ASK, "检测到更新时弹窗询问重启", bool(c.get("update_auto_prompt", True)))]
        items = ([(CMD_RESTART, "发现新更新！立即重启应用更新", False), None] if self.update_monitor.update_available else []) + [
            ("submenu", "Gemini 额度提醒", qsub), ("submenu", "检查更新", usub),
            ("submenu", "宠物大小", [(101, "小巧 (152px)", cur_sz == "small"), (102, "标准 (198px)", cur_sz == "medium"), (103, "大号 (250px)", cur_sz == "large")]),
            ("submenu", "换装皮肤", [
                (111, "自动（圣诞前后一周换装）", str(c.get("skin", "auto")) == "auto"),
                (112, "默认·星辰大小姐", str(c.get("skin", "auto")) == "default"),
                (113, "圣诞限定服饰", str(c.get("skin", "auto")) == "christmas"),
                (114, "杀戮尖塔2·亡灵契约师（分身奥斯提）", str(c.get("skin", "auto")) == "necrobinder"),
                None,
                (CMD_QUOTA_OUTFIT, "按周额度自动减配服装", bool(c.get("quota_outfit_enabled", True))),
                None,
                (510, "恢复按实时额度/正常服装", self._quota_preview_tier == 0),
                (511, "试看 60% 轻装省电装", self._quota_preview_tier == 1),
                (512, "试看 30% 极简白T居家服", self._quota_preview_tier == 2),
                (513, "试看 10% 纸箱吃土装", self._quota_preview_tier == 3),
            ]),
            None, (CMD_SNAP, "吸附在任务栏上方", bool(c.get("snap_to_taskbar", True))), (CMD_WALK, "自由巡游走动", bool(c.get("auto_walk", True))),
            (CMD_TOP, "始终置顶显示", bool(c.get("topmost", True))), (CMD_BUB, "显示互动气泡", bool(c.get("show_bubbles", True))),
            (CMD_WATCH, "反重力运行时自动写代码", bool(c.get("watch_antigravity_tasks", True))),
            (CMD_AUTO_LAUNCH, "反重力任务运行时自动启动桌宠", bool(c.get("auto_launch_on_antigravity", True))),
            (CMD_MINIS, "子智能体生成小Gemini娘", bool(c.get("show_subagent_minis", True))),
            (CMD_WATCH_GPT, "ChatGPT 工作时生闷气", bool(c.get("watch_chatgpt_desktop", True))),
            (CMD_WATCH_STS2, "启动杀戮尖塔2自动换亡灵契约师", bool(c.get("watch_sts2_game", True))),
            (CMD_LINK_CLAUDE, "和克劳德桌宠联动" + ("" if self.claude_link.online else "（她不在）"), bool(c.get("link_claude", True))),
            None, (CMD_CLAUDE_CHAT, "找克劳德聊聊", False), (CMD_PAT, "摸摸头", False), (CMD_SIT, "坐到任务栏边歇会儿", False), (CMD_CODE, "试看写代码动画", False),
            (CMD_PREV_MINIS,
             ("收起奥斯提预览" if self.mini_manager.is_previewing else "试看召唤奥斯提") if self.active_skin == "necrobinder"
             else ("收起小Gemini娘预览" if self.mini_manager.is_previewing else "试看召唤小Gemini娘"), False),
            (CMD_PREV_SULK, "试看生闷气动画", False),
            (CMD_THINK, "云端思考（转圈彩蛋）", False), (CMD_SLEEP, "哄她打盹睡觉", False), (CMD_WAKE, "立刻唤醒", False),
            None, (CMD_RESET, "回到任务栏默认位置", False), (CMD_RESTART, "重启桌宠", False), (CMD_EXIT, "退出 Gemini娘 桌宠", False),
        ]
        self._handle_cmd(self.window.show_popup_menu(items, sx, sy))

    def _apply_skin(self, announce: bool = False) -> bool:
        sts2_on = bool(self.config.get("watch_sts2_game", True)) and self.sts2_monitor.is_running
        snap = self.quota_monitor.get_snapshot()
        weekly_pct = snap.weekly.remaining_pct if (snap.status == "ok" and snap.has_data()) else None
        q_tier = resolve_quota_tier(weekly_pct, bool(self.config.get("quota_outfit_enabled", True)), self._quota_preview_tier)
        target = resolve_active_skin(str(self.config.get("skin", "auto")), sts2_running=sts2_on, quota_tier=q_tier)
        if target == self.active_skin:
            return False
        prev = self.active_skin
        self.active_skin = target
        self.behavior.skin = target
        self.behavior.is_christmas = (target == "christmas")
        self.renderer.set_skin(target)
        self._render_now()
        if announce:
            self.behavior._burst_sparkles(6)
            if target == "quota_t1":
                msg = "周额度跌破 60% 啦…先卸下外搭换轻装省点算力~"
            elif target == "quota_t2":
                msg = "周额度告急（≤30%）！换上极简宽松白T省电模式喵…"
            elif target == "quota_t3":
                msg = "经费不足啦！！周额度≤10%，本小姐只能套纸箱度日了呜呜…"
            elif prev.startswith("quota_t") and not target.startswith("quota_t"):
                msg = "周额度恢复啦☆ 本小姐重新换回盛装登场！"
            elif target == "necrobinder" and sts2_on:
                msg = "检测到《杀戮尖塔2》启动！换上亡灵契约师外观，分身已切换为奥斯提☆"
            elif target == "necrobinder":
                msg = "契约成立~ 换上亡灵契约师皮肤，分身是奥斯提啦☆"
            elif target == "christmas":
                msg = "叮叮当~ 换上圣诞限定新衣服啦☆"
            else:
                msg = "换回星辰大小姐常服啦~"
            self.behavior.say(msg, 3.8)
        return True

    def _toggle(self, key: str, default: bool = True) -> bool:
        val = not bool(self.config.get(key, default))
        self.config[key] = val
        save_config(self.config)
        return val

    def _handle_cmd(self, cmd: int) -> None:
        if cmd in CMD_SIZE:
            self.config["size"] = CMD_SIZE[cmd]
            save_config(self.config)
            self.renderer.set_size_preset(CMD_SIZE[cmd])
            self.mini_manager.set_main_size(self.renderer.sprite_size)
            self._render_now()
        elif cmd in CMD_SKIN:
            mode = CMD_SKIN[cmd]
            self.config["skin"] = mode
            save_config(self.config)
            changed = self._apply_skin(announce=True)
            if not changed and mode == "auto":
                label = {"christmas": "圣诞限定服饰", "necrobinder": "亡灵契约师"}.get(self.active_skin, "默认常服")
                self.behavior.say(f"已设为自动换装（当前：{label}）", 3.0)
        elif cmd == CMD_SNAP:
            v = self._toggle("snap_to_taskbar")
            if v:
                self.behavior.set_state(PetBehavior.STATE_FALL)
            self.behavior.say("开启任务栏吸附！回到轨道啦~" if v else "关闭吸附啦，可以把我放在任意位置哦~", 2.8)
        elif cmd == CMD_WALK:
            v = self._toggle("auto_walk")
            if not v and self.behavior.state == PetBehavior.STATE_WALK:
                self.behavior.set_state(PetBehavior.STATE_IDLE)
            self.behavior.say("自由散步模式已" + ("开启~" if v else "暂停~"), 2.4)
        elif cmd == CMD_TOP:
            v = self._toggle("topmost")
            self.window.set_topmost(v)
            self.mini_manager.set_topmost(v)
        elif cmd == CMD_BUB:
            v = self._toggle("show_bubbles")
            setattr(self.behavior, "bubble_timer", self.behavior.bubble_timer if v else 0.0)
            if v:
                self.behavior.say("气泡台词回来啦喵~", 2.4)
        elif cmd == CMD_WATCH:
            v = self._toggle("watch_antigravity_tasks")
            if not v:
                self.behavior.set_antigravity_running(False)
                self._last_sub_cnt = 0
                self.mini_manager.sync_subagents([], self.behavior.x, self.behavior.y)
            self.behavior.say("反重力任务联动已" + ("开启~" if v else "关闭~"), 2.4)
        elif cmd == CMD_AUTO_LAUNCH:
            v = self._toggle("auto_launch_on_antigravity")
            self.behavior.say("反重力自动启动桌宠已" + ("开启☆" if v else "关闭~"), 2.4)
        elif cmd == CMD_MINIS:
            v = self._toggle("show_subagent_minis")
            if not v:
                self._last_sub_cnt = 0
                self.mini_manager.sync_subagents([], self.behavior.x, self.behavior.y)
            self.behavior.say("小Gemini娘召唤已" + ("开启☆" if v else "关闭~"), 2.4)
        elif cmd == CMD_WATCH_GPT:
            v = self._toggle("watch_chatgpt_desktop")
            if not v:
                self.behavior.set_chatgpt_sulking(False)
            self.behavior.say("ChatGPT 工作监测已" + ("开启~" if v else "关闭~"), 2.4)
        elif cmd == CMD_QUOTA_OUTFIT:
            v = self._toggle("quota_outfit_enabled")
            if not v:
                self._quota_preview_tier = 0
            if not self._apply_skin(announce=True):
                self.behavior.say("按周额度减配服装已" + ("开启~" if v else "关闭~"), 2.6)
        elif cmd in CMD_Q_PREV:
            self._quota_preview_tier = CMD_Q_PREV[cmd]
            if not self._apply_skin(announce=True) and self._quota_preview_tier == 0:
                self.behavior.say("已恢复按实时周额度显示服装~", 2.6)
        elif cmd == CMD_WATCH_STS2:
            v = self._toggle("watch_sts2_game")
            if v:
                self.sts2_monitor.poll()
            changed = self._apply_skin(announce=True)
            if not changed:
                self.behavior.say("《杀戮尖塔2》联动换装已" + ("开启~" if v else "关闭~"), 2.4)
        elif cmd == CMD_LINK_CLAUDE:
            v = self._toggle("link_claude")
            self.behavior.say("和克劳德的联动已" + ("开启☆" if v else "关闭~"), 2.4)
        elif cmd == CMD_CLAUDE_CHAT:
            if not self.config.get("link_claude", True):
                self.behavior.say("联动关着呢，先在右键菜单里打开喵~", 2.8)
            elif not self.claude_link.online:
                self.behavior.say("克劳德不在家喵…", 2.8)
            else:
                self.claude_link.notify("want_chat")
        elif cmd == CMD_Q_REF:
            self.behavior.say("正在向官方 agy 查询 Gemini 额度...", 2.2)
            self.quota_monitor.refresh_async(True)
        elif cmd == CMD_Q_HUD:
            self._toggle("quota_show_hud")
            self._render_now()
        elif cmd == CMD_Q_LOW:
            self.behavior.say("低额度自动提醒已" + ("开启~" if self._toggle("quota_low_alert") else "关闭~"), 2.4)
        elif cmd == CMD_Q_PER:
            self.behavior.say(f"每{int(self.config.get('quota_periodic_minutes', 30))}分钟定时播报已" + ("开启~" if self._toggle("quota_periodic_remind", False) else "关闭~"), 2.4)
        elif cmd == CMD_Q_GUIDE:
            self.window.show_info_dialog("Gemini 额度提醒配置指引（官方 agy CLI）", AGY_GUIDE)
        elif cmd in (CMD_PAT, CMD_SIT, CMD_THINK, CMD_SLEEP, CMD_WAKE):
            {CMD_PAT: self.behavior.trigger_pat, CMD_SIT: self.behavior.trigger_sit,
             CMD_THINK: self.behavior.trigger_think, CMD_SLEEP: self.behavior.trigger_sleep,
             CMD_WAKE: self.behavior.trigger_wake}[cmd]()
        elif cmd == CMD_CODE:
            self.behavior.trigger_coding_preview(12.0)
        elif cmd == CMD_PREV_MINIS:
            on = self.mini_manager.trigger_preview(2, 12.0, self.behavior.x, self.behavior.y)
            if self.active_skin == "necrobinder":
                msg = "契约召唤 2 只奥斯提演示啦☆" if on else "奥斯提收队啦~"
            else:
                msg = "召唤 2 只小Gemini娘演示啦☆" if on else "小Gemini娘收队啦~"
            self.behavior.say(msg, 2.8)
            if on:
                self.behavior._burst_sparkles(4)
        elif cmd == CMD_PREV_SULK:
            self.behavior.trigger_sulk_preview(12.0)
        elif cmd == CMD_UPD_CHK:
            has_u, chg, ok = self.update_monitor.check_now()
            self._prompt_update_async(chg) if (has_u and ok) else self.behavior.say(
                "检测到代码正在修改中，请稍后再试喵~" if has_u else "当前已经是最新版本啦喵☆", 3.2)
        elif cmd == CMD_UPD_ASK:
            self.behavior.say("更新弹窗提醒已" + ("开启~" if self._toggle("update_auto_prompt") else "关闭~"), 2.4)
        elif cmd == CMD_RESET:
            self.behavior.reset_to_taskbar(False)
            self.behavior.say("咻——闪现回任务栏啦！", 2.6)
        elif cmd == CMD_RESTART:
            self._restart_app()
        elif cmd == CMD_EXIT:
            self.mini_manager.close_all()
            self.window.close()

    def run(self) -> None:
        self.claude_link.start()
        try:
            self.window.run_loop()
        finally:
            self.claude_link.stop()
            release_single_instance_mutex(self._instance_mutex)
            self._instance_mutex = None

def run_smoke_test(preview_out: str) -> None:
    from PIL import Image, ImageDraw
    enable_high_dpi()
    app = GeminiDesktopPetApp(fps=30, start_quota_poll=False)
    snap = QuotaSnapshot(QuotaBucket(82.0, reset_seconds=8100), QuotaBucket(64.0, reset_seconds=273600), "ok")
    sw, sh = 620, app.renderer.canvas_h + 16
    scene = Image.new("RGBA", (sw, sh), (24, 30, 48, 255))
    d, tb_y = ImageDraw.Draw(scene, "RGBA"), app.renderer.foot_anchor_y
    d.rectangle([0, tb_y, sw, sh], fill=(32, 34, 44, 245))
    d.line([(0, tb_y), (sw, tb_y)], fill=(95, 105, 138, 220), width=1)
    app.behavior.set_antigravity_running(True)
    app.behavior.say("召唤 2 只小Gemini娘帮忙啦☆", 4.0)
    app.mini_manager.sync_subagents([{"id": "sub-1", "role": "研究员"}, {"id": "sub-2", "role": "画师"}], app.behavior.x, app.behavior.y)
    for _ in range(22):
        app.behavior.update(0.05)
        app.mini_manager.update_and_render(0.05, app.behavior.x, app.behavior.y, True, False)
    mf, mwx, mwy = app.renderer.render(app.behavior, quota=snap, show_quota_hud=True)
    ox, oy = int(round(sw / 2.0 - app.behavior.x)), int(round(tb_y - app.behavior.y))
    scene.alpha_composite(mf, (mwx + ox, mwy + oy))
    for m in app.mini_manager.minis.values():
        img, x, y, _ = m.render_image()
        scene.alpha_composite(img, (x + ox, y + oy))
    app.mini_manager.close_all()
    if (out_dir := os.path.dirname(preview_out)):
        os.makedirs(out_dir, exist_ok=True)
    scene.convert("RGB").save(preview_out, "PNG")
    app.window.close()
    print(f"SMOKE_TEST_OK: saved {preview_out}")

def main() -> None:
    has_delay = "--delay" in sys.argv
    if has_delay and (i := sys.argv.index("--delay")) + 1 < len(sys.argv):
        try:
            time.sleep(max(0.0, min(5.0, float(sys.argv[i + 1]))))
        except ValueError:
            pass
    enable_high_dpi()
    if "--smoke-test" in sys.argv:
        i = sys.argv.index("--smoke-test")
        run_smoke_test(sys.argv[i + 1] if i + 1 < len(sys.argv) else os.path.join(BASE_DIR, "smoke_preview.png"))
        return
    mutex = acquire_single_instance_mutex()
    if mutex is None and has_delay:
        for _ in range(15):
            time.sleep(0.1)
            mutex = acquire_single_instance_mutex()
            if mutex is not None:
                break
    if mutex is None:
        return
    GeminiDesktopPetApp(fps=30, instance_mutex=mutex).run()

if __name__ == "__main__":
    main()
