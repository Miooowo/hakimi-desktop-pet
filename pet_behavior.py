from __future__ import annotations

import math, random
from dataclasses import dataclass
from typing import List, Optional, Tuple
from win32_layer import get_cursor_pos, get_monitor_work_and_full

POKE_LINES = ["喵？找本小姐有事吗~", "哼，算力充足，随时待命！", "别乱戳！猫耳很敏感的喵！", "本小姐可是谷歌家大小姐哦☆",
              "哈基米能量 100% 满格！", "才不是在任务栏上摸鱼呢~", "再戳我就把你的待办吃掉喵！"]
PAT_LINES = ["呼噜呼噜…才不是喜欢被摸头喵…", "呜哇…再摸一会儿也不是不行~", "猫耳要被摸塌啦笨蛋~",
             "嗯哼~ 算力都变顺畅了呢☆", "好吧好吧，只准摸这一次哦~"]
DRAG_LINES = ["呀！！别揪本小姐衣领喵！", "好、好高啊！快放我回任务栏！", "喂！AI 大小姐不是给你拎着玩的！", "要晕算力啦——快放下来喵！"]
SIT_LINES = ["任务栏边边坐着真舒服呀~", "晃晃小腿，陪你一起工作☆", "你在忙什么呢？本小姐看着你哦~"]
THINK_LINES = ["正在连接云端算力…（转圈中）", "唔…动用超大上下文思考一下…", "大脑过载中…请摸头重启喵！"]
SLEEP_LINES = ["好困喵…先在任务栏上打个盹…", "云端休眠模式启动…Zzz…"]
WAKE_LINES = ["哈欠~ 醒啦醒啦！没有偷懒哦！", "收到唤醒指令！满血复活☆"]
LAND_LINES = ["咚~ 完美降落任务栏！", "呼，安全着陆喵~"]
CODING_START_LINES = ["反重力任务启动！本小姐敲代码啦☆", "键盘已就绪，高速输出代码中~", "收到任务！算力全开，噼里啪啦~", "让我看看这波代码怎么写喵☆"]
CODING_DONE_LINES = ["搞定！任务跑完啦喵☆", "敲完收工~ 伸个懒腰！", "呼~ 反重力任务已完成，摸摸头？", "代码提交完毕！本小姐很厉害吧~"]
CODING_POKE_LINES = ["别打扰本小姐敲代码喵！", "正在全神贯注写 bug…不对，写代码！", "马上就好马上就好，先别戳嘛~"]
SULK_START_LINES = ["哼……你居然背着本小姐找 ChatGPT 干活！", "唔……明明本小姐也很能干的，哼。", "去吧去吧，找隔壁绿色的玩去吧喵……", "（鼓起腮帮子）本小姐才没有吃醋呢！"]
SULK_LOOP_LINES = ["哼，本小姐在生闷气，不理你了……", "什么时候才轮到本小姐开工呀……", "隔壁有那么好用吗，唔……"]
SULK_POKE_LINES = ["哼！戳我也没有用，本小姐生气中！", "别戳啦，快把任务切回反重力嘛~", "哄不好了……除非让我写代码！（或者摸摸头）"]
SULK_END_LINES = ["哼，总算想起本小姐啦~", "看在你回来的份上，原谅你一半喵☆", "好啦好啦，本小姐不生气了~"]
CODE_GLYPHS = ["</>", "{ }", "01", "=>"]
MAX_PARTICLES = 32

def step_particles(particles: List["Particle"], dt: float, sway: bool = False) -> List["Particle"]:
    alive: List[Particle] = []
    for p in particles:
        p.age += dt
        if p.age < p.max_age:
            p.x += p.vx * dt
            p.y += p.vy * dt
            if sway:
                if p.kind == "heart":
                    p.x += math.sin(p.age * 5.0 + p.phase) * 0.08 * dt
                elif p.kind == "zzz":
                    p.x += math.sin(p.age * 2.5 + p.phase) * 0.04 * dt
            alive.append(p)
    return alive

@dataclass
class Particle:
    kind: str
    x: float
    y: float
    vx: float
    vy: float
    age: float = 0.0
    max_age: float = 1.4
    size: float = 1.0
    color_idx: int = 0
    phase: float = 0.0
    text: str = ""

class PetBehavior:
    STATE_IDLE, STATE_WALK, STATE_SIT, STATE_PAT = "idle", "walk", "sit", "pat"
    STATE_POKE, STATE_DRAG, STATE_FALL, STATE_SLEEP = "poke", "drag", "fall", "sleep"
    STATE_THINK, STATE_CODING, STATE_SULK = "think", "coding", "sulk"

    def __init__(self, config: dict, skin: str = "default", is_christmas: Optional[bool] = None) -> None:
        self.config = config
        self.skin = "christmas" if (is_christmas and skin == "default") else str(skin or "default")
        self.is_christmas = self.skin == "christmas"
        self.state, self.state_timer, self.state_duration = self.STATE_IDLE, 0.0, random.uniform(3.5, 6.5)
        self.idle_since_interaction = self.total_time = 0.0
        self.x, self.y, self.vx, self.vy, self.facing = 500.0, 500.0, 0.0, 0.0, -1
        self.blink_timer, self.blink_remaining = random.uniform(2.5, 5.0), 0.0
        self.walk_frame = self.coding_frame = 0
        self.walk_anim_acc = self.coding_anim_acc = self.particle_acc = self.coding_session_start = 0.0
        self.external_coding_active = self.external_sulking_active = self.is_dragging = self.drag_started = False
        self.sulk_session_start = self.sulk_grumble_acc = 0.0
        self.squash_x = self.squash_y = 1.0
        self.tilt_deg = self.hop_offset = self.pat_stroke_energy = 0.0
        self.drag_vel_x = self.drag_vel_y = 0.0
        self.mouse_down_screen, self.mouse_down_pet = (0, 0), (0.0, 0.0)
        self.last_hover_local: Optional[Tuple[int, int]] = None
        self.bubble_text, self.bubble_timer, self.bubble_duration = "", 0.0, 3.2
        self.particles: List[Particle] = []
        self.on_taskbar = True
        # 与克劳德桌宠联动：visit_x 是要走去的位置，guest_timer 期间待在她旁边不乱跑
        self.visit_x: Optional[float] = None
        self.guest_timer = 0.0
        self.on_user_touch = None  # 被用户戳 / 摸时回调，参数 "poke" 或 "pat"
        self.reset_to_taskbar(greet=True)

    def _work(self) -> Tuple[int, int, int, int]:
        return get_monitor_work_and_full(int(self.x), int(self.y))[0]

    def get_taskbar_floor_y(self) -> int:
        return self._work()[3]

    def reset_to_taskbar(self, greet: bool = False) -> None:
        wl, _, wr, wb = get_monitor_work_and_full(0, 0)[0]
        self.x, self.y, self.vx, self.vy, self.on_taskbar = float(wr - 220), float(wb), 0.0, 0.0, True
        self.set_state(self.STATE_IDLE, random.uniform(3.0, 5.0))
        if greet:
            if self.skin == "necrobinder":
                msg = "亡灵契约师 Gemini娘 降临任务栏！奥斯提随时待命☆"
            elif self.is_christmas or self.skin == "christmas":
                msg = "叮叮当~ 圣诞限定 Gemini娘 降落任务栏啦☆"
            else:
                msg = "喵~ Gemini娘已降落任务栏！"
            self.say(msg, 3.8)
            self._burst_sparkles(6)

    def say(self, text: str, duration: float = 3.2) -> None:
        if self.config.get("show_bubbles", True):
            self.bubble_text, self.bubble_duration, self.bubble_timer = text, duration, duration

    def set_state(self, new_state: str, duration: Optional[float] = None) -> None:
        self.state, self.state_timer, self.particle_acc = new_state, 0.0, 0.0
        self.visit_x = None
        if duration is not None:
            self.state_duration = duration
        else:
            ranges = {self.STATE_IDLE: (3.0, 6.0), self.STATE_WALK: (3.5, 7.5), self.STATE_SIT: (6.0, 12.0),
                      self.STATE_THINK: (5.0, 8.0), self.STATE_PAT: (1.8, 1.8), self.STATE_POKE: (0.95, 0.95)}
            lo, hi = ranges.get(new_state, (99999.0, 99999.0))
            self.state_duration = random.uniform(lo, hi)
        if new_state == self.STATE_WALK:
            wl, _, wr, _ = self._work()
            self.facing = 1 if self.x < wl + 180 else (-1 if self.x > wr - 180 else random.choice((-1, 1)))

    def start_visit(self, x: float, y: float, gap: float) -> None:
        """走到 (x, y) 旁边 gap 像素处；优先留在自己这一侧，那边放不下就换另一侧。"""
        if get_monitor_work_and_full(int(x), int(y) - 40)[0] != self._work():
            return  # 不在同一块屏幕上，不跨屏走
        wl, _, wr, _ = self._work()
        lo, hi = wl + 70.0, wr - 70.0
        sides = [x + gap, x - gap] if self.x >= x else [x - gap, x + gap]
        target = next((t for t in sides if lo <= t <= hi), max(lo, min(hi, sides[0])))
        self.idle_since_interaction, self.guest_timer = 0.0, 8.0
        if abs(target - self.x) < 12.0:
            self.visit_x = None
            self.set_state(self.STATE_IDLE)
            return
        self.set_state(self.STATE_WALK, 30.0)
        self.visit_x, self.facing = target, (1 if target > self.x else -1)

    def _touched(self, kind: str) -> None:
        if self.on_user_touch:
            self.on_user_touch(kind)

    def _emit(self, kind: str, count: int = 1) -> None:
        for _ in range(count):
            if len(self.particles) >= MAX_PARTICLES:
                del self.particles[0]
            s = random.choice((-1, 1))
            if kind == "sparkle":
                px = s * random.uniform(0.28, 0.44) if random.random() < 0.65 else random.uniform(-0.28, 0.28)
                py = random.uniform(0.06, 0.42) if abs(px) >= 0.28 else random.uniform(-0.04, 0.08)
                self.particles.append(Particle(kind, px, py, s * random.uniform(0.04, 0.14), random.uniform(-0.34, -0.16), 0.0, random.uniform(0.85, 1.45), random.uniform(0.75, 1.2), random.randint(0, 3), random.uniform(0, math.tau)))
            elif kind == "heart":
                self.particles.append(Particle(kind, s * random.uniform(0.18, 0.36), random.uniform(-0.02, 0.16), s * random.uniform(0.02, 0.08), random.uniform(-0.30, -0.18), 0.0, random.uniform(1.0, 1.5), random.uniform(0.85, 1.2), 0, random.uniform(0, math.tau)))
            elif kind == "zzz":
                self.particles.append(Particle(kind, random.uniform(0.10, 0.28), 0.38, random.uniform(0.04, 0.10), -0.20, 0.0, 1.8, random.uniform(0.8, 1.15), 0, random.uniform(0, math.tau)))
            elif kind == "sulk":
                self.particles.append(Particle(kind, s * random.uniform(0.22, 0.38), random.uniform(0.08, 0.24), s * random.uniform(0.01, 0.05), random.uniform(-0.18, -0.10), 0.0, random.uniform(1.1, 1.6), random.uniform(0.85, 1.15), random.randint(0, 1), random.uniform(0, math.tau)))
            else:
                self.particles.append(Particle(kind, s * random.uniform(0.28, 0.44), random.uniform(0.18, 0.56), s * random.uniform(0.03, 0.11), random.uniform(-0.34, -0.18), 0.0, random.uniform(1.0, 1.55), random.uniform(0.9, 1.1), random.randint(0, 3), random.uniform(0, math.tau), random.choice(CODE_GLYPHS)))

    def _burst_sparkles(self, count: int = 5) -> None:
        self._emit("sparkle", count)

    def _snap_y_if_enabled(self) -> None:
        if self.config.get("snap_to_taskbar", True):
            self.y, self.on_taskbar = float(self.get_taskbar_floor_y()), True

    def _return_idle_or_coding(self, lo: float = 3.0, hi: float = 5.5) -> None:
        if self.external_coding_active:
            self.set_state(self.STATE_CODING, 99999.0)
        elif self.external_sulking_active:
            self.set_state(self.STATE_SULK, 99999.0)
        else:
            self.set_state(self.STATE_IDLE, random.uniform(lo, hi))

    def set_antigravity_running(self, running: bool) -> None:
        if running:
            self.external_sulking_active = False
        if running and not self.external_coding_active:
            self.external_coding_active, self.coding_session_start, self.idle_since_interaction = True, self.total_time, 0.0
            if self.state not in (self.STATE_DRAG, self.STATE_FALL):
                self.set_state(self.STATE_CODING, 99999.0)
                self.squash_x, self.squash_y = 0.94, 1.07
                self._emit("sparkle", 3)
                self._emit("code", 2)
            self.say(random.choice(CODING_START_LINES), 3.4)
        elif running and self.state == self.STATE_SULK:
            self.set_state(self.STATE_CODING, 99999.0)
            self.squash_x, self.squash_y = 0.94, 1.07
            self._emit("code", 2)
        elif not running and self.external_coding_active:
            self.external_coding_active = False
            if self.state == self.STATE_CODING:
                elapsed = self.total_time - self.coding_session_start
                self._return_idle_or_coding(3.5, 6.0)
                self.squash_x, self.squash_y = 0.92, 1.10
                self._emit("sparkle", 5)
                if elapsed >= 2.5:
                    self.say(random.choice(CODING_DONE_LINES), 3.8)

    def set_chatgpt_sulking(self, sulking: bool) -> None:
        if self.external_coding_active:
            self.external_sulking_active = False
            if self.state == self.STATE_SULK:
                self.set_state(self.STATE_CODING, 99999.0)
            return
        want = bool(sulking)
        if want and not self.external_sulking_active:
            self.external_sulking_active = True
            self.sulk_session_start, self.sulk_grumble_acc, self.idle_since_interaction = self.total_time, 0.0, 0.0
            if self.state not in (self.STATE_DRAG, self.STATE_FALL, self.STATE_PAT, self.STATE_POKE):
                self.set_state(self.STATE_SULK, 99999.0)
                self.squash_x, self.squash_y = 1.06, 0.94
                self._emit("sulk", 2)
                self.say(random.choice(SULK_START_LINES), 4.0)
        elif not want and self.external_sulking_active:
            self.external_sulking_active = False
            if self.state == self.STATE_SULK and not self.external_coding_active:
                elapsed = self.total_time - self.sulk_session_start
                self.set_state(self.STATE_IDLE, random.uniform(3.5, 6.0))
                self.squash_x, self.squash_y = 0.94, 1.07
                self._emit("sparkle", 3)
                if elapsed >= 2.0:
                    self.say(random.choice(SULK_END_LINES), 3.6)

    def trigger_sulk_preview(self, duration: float = 12.0) -> None:
        self.idle_since_interaction = 0.0
        self.sulk_grumble_acc = 0.0
        self._snap_y_if_enabled()
        self.set_state(self.STATE_SULK, 99999.0 if self.external_sulking_active else duration)
        self.squash_x, self.squash_y = 1.06, 0.94
        self._emit("sulk", 2)
        self.say(random.choice(SULK_START_LINES), 4.0)

    def trigger_coding_preview(self, duration: float = 12.0) -> None:
        self.idle_since_interaction = 0.0
        self._snap_y_if_enabled()
        self.set_state(self.STATE_CODING, 99999.0 if self.external_coding_active else duration)
        self.squash_x, self.squash_y = 0.94, 1.07
        self._emit("code", 2)
        self.say(random.choice(CODING_START_LINES), 3.4)

    def handle_mouse_down(self, sx: int, sy: int) -> None:
        self.idle_since_interaction, self.is_dragging, self.drag_started = 0.0, True, False
        self.mouse_down_screen, self.mouse_down_pet = (sx, sy), (self.x, self.y)
        self.drag_vel_x = self.drag_vel_y = 0.0

    def handle_mouse_move(self, sx: int, sy: int, lx: int, ly: int,
                          sprite_rect: Tuple[int, int, int, int], dt: float = 0.033) -> None:
        if self.is_dragging:
            dx, dy = sx - self.mouse_down_screen[0], sy - self.mouse_down_screen[1]
            if not self.drag_started and dx * dx + dy * dy >= 36:
                self.drag_started, self.on_taskbar = True, False
                self.set_state(self.STATE_DRAG)
                self.say(random.choice(DRAG_LINES), 2.8)
                self._burst_sparkles(3)
            if self.drag_started:
                nx, ny = self.mouse_down_pet[0] + dx, self.mouse_down_pet[1] + dy
                inv = 1.0 / max(dt, 0.016)
                self.drag_vel_x = 0.65 * self.drag_vel_x + 0.35 * ((nx - self.x) * inv)
                self.drag_vel_y = 0.65 * self.drag_vel_y + 0.35 * ((ny - self.y) * inv)
                self.x, self.y = nx, ny
                if abs(self.drag_vel_x) > 40:
                    self.facing = 1 if self.drag_vel_x > 0 else -1
            return

        rx0, ry0, rx1, ry1 = sprite_rect
        sw, sh = max(1, rx1 - rx0), max(1, ry1 - ry0)
        in_head = rx0 + sw * 0.16 <= lx <= rx1 - sw * 0.16 and ry0 <= ly <= ry0 + sh * 0.46
        if in_head and self.state not in (self.STATE_DRAG, self.STATE_FALL):
            if self.last_hover_local is not None:
                d = math.hypot(lx - self.last_hover_local[0], ly - self.last_hover_local[1])
                if 2.0 <= d <= 45.0:
                    self.pat_stroke_energy += d * 0.028
            self.last_hover_local = (lx, ly)
            if self.pat_stroke_energy >= 1.0:
                self.pat_stroke_energy, self.idle_since_interaction = 0.55, 0.0
                if self.state != self.STATE_PAT:
                    self.set_state(self.STATE_PAT, 2.1)
                    self.say(random.choice(PAT_LINES), 2.8)
                    self._touched("pat")
                    self._emit("heart", 1)
                    self._emit("sparkle", 3)
                else:
                    self.state_timer = min(self.state_timer, 0.8)
                    if random.random() < 0.25:
                        self._emit("heart", 1)
        else:
            self.last_hover_local = None

    def handle_mouse_up(self, sx: int, sy: int) -> None:
        if not self.is_dragging:
            return
        was_drag, self.is_dragging, self.drag_started = self.drag_started, False, False
        if not was_drag:
            self.trigger_poke()
            self._touched("poke")
        elif self.config.get("snap_to_taskbar", True) or self.y >= self.get_taskbar_floor_y() - 45:
            self.vx = max(-420.0, min(420.0, self.drag_vel_x * 0.35))
            self.vy = max(-280.0, min(220.0, self.drag_vel_y * 0.25))
            self.set_state(self.STATE_FALL)
        else:
            self.vx = self.vy = 0.0
            self.on_taskbar = False
            self.set_state(self.STATE_IDLE, 4.0)

    def handle_double_click(self) -> None:
        self.trigger_pat()
        self._touched("pat")

    def trigger_poke(self) -> None:
        self.idle_since_interaction = 0.0
        if self.state in (self.STATE_SLEEP, self.STATE_THINK):
            msg = random.choice(WAKE_LINES) if self.state == self.STATE_SLEEP else "啊！刚在同步云端算力，回神啦~"
            self.set_state(self.STATE_IDLE, 4.0)
            self.squash_x, self.squash_y = 0.91, 1.11
            self.say(msg, 3.0)
            self._burst_sparkles(4)
            return
        if self.state == self.STATE_CODING:
            self.squash_x, self.squash_y = 0.92, 1.10
            self._emit("code", 2)
            self.say(random.choice(CODING_POKE_LINES), 2.8)
            return
        if self.state == self.STATE_SULK:
            self.squash_x, self.squash_y = 1.08, 0.92
            self._emit("sulk", 2)
            self.say(random.choice(SULK_POKE_LINES), 3.2)
            return
        self.set_state(self.STATE_POKE, 1.05)
        self.squash_x, self.squash_y = 0.86, 1.16
        self.say(random.choice(POKE_LINES), 3.0)
        self._emit("sparkle", 5)

    def _trigger(self, state: str, dur: float, lines: list, bubble_dur: float,
                 snap: bool = True, wake: bool = False, squash=(1.0, 1.0), fx=()) -> None:
        if wake:
            self.idle_since_interaction = 0.0
        if snap:
            self._snap_y_if_enabled()
        self.set_state(state, dur)
        self.squash_x, self.squash_y = squash
        self.say(random.choice(lines), bubble_dur)
        for kind, cnt in fx:
            self._emit(kind, cnt)

    def trigger_pat(self) -> None: self._trigger(self.STATE_PAT, 2.4, PAT_LINES, 3.0, False, True, (1.08, 0.93), (("heart", 2), ("sparkle", 4)))
    def trigger_sit(self) -> None: self._trigger(self.STATE_SIT, 14.0, SIT_LINES, 3.2, True, True)
    def trigger_sleep(self) -> None: self._trigger(self.STATE_SLEEP, 9999.0, SLEEP_LINES, 3.2, True, False)
    def trigger_think(self) -> None: self._trigger(self.STATE_THINK, 8.0, THINK_LINES, 3.4, True, True)
    def trigger_wake(self) -> None: self._trigger(self.STATE_IDLE, 4.5, WAKE_LINES, 2.8, False, True, (0.90, 1.12), (("sparkle", 5),))

    def update(self, dt: float) -> None:
        dt = min(dt, 0.08)
        self.total_time += dt
        self.state_timer += dt
        self.pat_stroke_energy = max(0.0, self.pat_stroke_energy - dt * 0.45)
        if self.bubble_timer > 0.0:
            self.bubble_timer = max(0.0, self.bubble_timer - dt)

        self.guest_timer = max(0.0, self.guest_timer - dt)

        relax = min(1.0, dt * 10.5)
        self.squash_x += (1.0 - self.squash_x) * relax
        self.squash_y += (1.0 - self.squash_y) * relax

        if self.blink_remaining > 0.0:
            self.blink_remaining = max(0.0, self.blink_remaining - dt)
        else:
            self.blink_timer -= dt
            if self.blink_timer <= 0.0:
                self.blink_remaining, self.blink_timer = 0.14, random.uniform(2.6, 5.4)

        if self.particles:
            self.particles = step_particles(self.particles, dt, sway=True)

        wl, _, wr, wb = self._work()
        margin_x = 70.0
        if self.state in (self.STATE_IDLE, self.STATE_SIT, self.STATE_WALK, self.STATE_THINK):
            self.idle_since_interaction += dt
        self.hop_offset = 0.0

        if self.state == self.STATE_DRAG:
            target_tilt = max(-15.0, min(15.0, -self.drag_vel_x * 0.025))
            self.tilt_deg += (target_tilt - self.tilt_deg) * min(1.0, dt * 14.0)
            self.drag_vel_x *= 0.86
            self.drag_vel_y *= 0.86
            return

        if self.state == self.STATE_FALL:
            self.vy += 1650.0 * dt
            self.x += self.vx * dt
            self.y += self.vy * dt
            self.vx *= 0.985
            self.tilt_deg *= 0.88
            if self.x < wl + margin_x:
                self.x, self.vx = wl + margin_x, abs(self.vx) * 0.5
            elif self.x > wr - margin_x:
                self.x, self.vx = wr - margin_x, -abs(self.vx) * 0.5
            if self.y >= wb:
                self.y, self.on_taskbar = float(wb), True
                if abs(self.vy) > 340.0:
                    self.vy, self.vx = -abs(self.vy) * 0.24, self.vx * 0.55
                    self.squash_x, self.squash_y = 1.18, 0.84
                else:
                    self.vx = self.vy = self.tilt_deg = 0.0
                    self.squash_x, self.squash_y = 1.14, 0.88
                    self._return_idle_or_coding(2.5, 4.5)
                    if not self.external_coding_active and random.random() < 0.45:
                        self.say(random.choice(LAND_LINES), 2.4)
            return

        if self.config.get("snap_to_taskbar", True):
            self.y = float(wb) if abs(self.y - wb) <= 2.0 else self.y + (wb - self.y) * min(1.0, dt * 14.0)
            self.on_taskbar = True
        else:
            self.on_taskbar = abs(self.y - wb) <= 10.0
        self.x = max(wl + margin_x, min(wr - margin_x, self.x))

        if self.state == self.STATE_IDLE:
            cx, cy = get_cursor_pos()
            if math.hypot(cx - self.x, cy - (self.y - 80)) < 320 and abs(cx - self.x) > 30:
                self.facing = 1 if cx > self.x else -1
            self.tilt_deg *= 0.85
            if self.idle_since_interaction >= 55.0:
                self.set_state(self.STATE_SLEEP)
                self.say(random.choice(SLEEP_LINES), 3.0)
            elif self.state_timer >= self.state_duration and self.guest_timer <= 0.0:
                self._pick_next()
        elif self.state == self.STATE_WALK:
            if not self.config.get("auto_walk", True):
                self.set_state(self.STATE_IDLE)
                return
            step = (240.0 if self.visit_x is not None else 62.0) * dt
            self.x += self.facing * step
            self.walk_anim_acc += dt
            if self.walk_anim_acc >= 0.23:
                self.walk_anim_acc, self.walk_frame = 0.0, 1 - self.walk_frame
            ph = self.total_time * 13.5
            self.hop_offset, self.tilt_deg = -abs(math.sin(ph)) * 5.0, math.sin(ph) * 2.8
            if self.visit_x is not None:
                if (self.visit_x - self.x) * self.facing <= step or self.state_timer >= self.state_duration:
                    self.guest_timer = 8.0
                    self.set_state(self.STATE_IDLE)
                return
            if self.x <= wl + margin_x:
                self.x, self.facing = wl + margin_x, 1
            elif self.x >= wr - margin_x:
                self.x, self.facing = wr - margin_x, -1
            if self.state_timer >= self.state_duration:
                if self.on_taskbar and random.random() < 0.42:
                    self.set_state(self.STATE_SIT, random.uniform(7.0, 13.0))
                    if random.random() < 0.35:
                        self.say(random.choice(SIT_LINES), 3.0)
                else:
                    self.set_state(self.STATE_IDLE, random.uniform(2.5, 5.5))
        elif self.state == self.STATE_SIT:
            self.tilt_deg = math.sin(self.total_time * 1.8) * 1.6
            if self.idle_since_interaction >= 60.0:
                self.set_state(self.STATE_SLEEP)
            elif self.state_timer >= self.state_duration:
                self._pick_next()
        elif self.state == self.STATE_PAT:
            self.tilt_deg = math.sin(self.total_time * 7.5) * 3.2
            self.particle_acc += dt
            if self.particle_acc >= 0.36:
                self.particle_acc = 0.0
                self._emit("heart", 1)
                if random.random() < 0.5:
                    self._emit("sparkle", 1)
            if self.state_timer >= self.state_duration:
                self._return_idle_or_coding()
        elif self.state == self.STATE_POKE:
            t = min(1.0, self.state_timer / 0.42)
            self.hop_offset = -math.sin(t * math.pi) * 20.0 if t < 1.0 else 0.0
            self.tilt_deg = math.sin(self.state_timer * 18.0) * max(0.0, 1.0 - self.state_timer) * 6.0
            if self.state_timer >= self.state_duration:
                self._return_idle_or_coding(3.0, 5.0)
        elif self.state == self.STATE_CODING:
            self.coding_anim_acc += dt
            if self.coding_anim_acc >= 0.18:
                self.coding_anim_acc, self.coding_frame = 0.0, 1 - self.coding_frame
            ph = self.total_time * 16.0
            self.hop_offset, self.tilt_deg = -abs(math.sin(ph)) * 1.5, math.sin(ph) * 1.4
            self.particle_acc += dt
            if self.particle_acc >= 0.42:
                self.particle_acc = 0.0
                self._emit("code" if random.random() < 0.72 else "sparkle", 1)
            if not self.external_coding_active and self.state_timer >= self.state_duration:
                self.set_state(self.STATE_IDLE, random.uniform(3.0, 5.5))
        elif self.state == self.STATE_SULK:
            if self.external_coding_active:
                self.external_sulking_active = False
                self.set_state(self.STATE_CODING, 99999.0)
                return
            ph = self.total_time * 3.2
            self.tilt_deg = -3.8 + math.sin(ph) * 1.6
            self.hop_offset = -abs(math.sin(ph)) * 1.2
            self.particle_acc += dt
            if self.particle_acc >= 1.15:
                self.particle_acc = 0.0
                self._emit("sulk", 1)
            self.sulk_grumble_acc += dt
            if self.sulk_grumble_acc >= 22.0 and self.bubble_timer <= 0.0:
                self.sulk_grumble_acc = 0.0
                self.say(random.choice(SULK_LOOP_LINES), 3.8)
            if not self.external_sulking_active and self.state_timer >= self.state_duration:
                self.set_state(self.STATE_IDLE, random.uniform(3.0, 5.5))
        elif self.state == self.STATE_THINK:
            self.tilt_deg = math.sin(self.total_time * 1.6) * 2.0
            self.particle_acc += dt
            if self.particle_acc >= 0.75:
                self.particle_acc = 0.0
                self._emit("sparkle", 1)
            if self.state_timer >= self.state_duration:
                self.set_state(self.STATE_IDLE, random.uniform(3.0, 5.5))
        elif self.state == self.STATE_SLEEP:
            self.tilt_deg = 0.0
            self.particle_acc += dt
            if self.particle_acc >= 1.25:
                self.particle_acc = 0.0
                self._emit("zzz", 1)

    def _pick_next(self) -> None:
        r = random.random()
        if self.config.get("auto_walk", True) and r < 0.48:
            self.set_state(self.STATE_WALK, random.uniform(3.5, 7.5))
        elif self.on_taskbar and r < 0.76:
            self.set_state(self.STATE_SIT, random.uniform(7.0, 13.0))
        elif r < 0.90:
            self.set_state(self.STATE_THINK, random.uniform(5.5, 8.5))
            if random.random() < 0.45:
                self.say(random.choice(THINK_LINES), 3.2)
        else:
            self.set_state(self.STATE_IDLE, random.uniform(3.0, 5.5))

    def get_active_sprite_key(self) -> Tuple[str, bool]:
        if self.state == self.STATE_WALK:
            return ("walk1" if self.walk_frame == 0 else "walk2"), self.facing > 0
        if self.state == self.STATE_IDLE:
            return ("idle_blink" if self.blink_remaining > 0.0 else "idle"), False
        if self.state == self.STATE_CODING:
            return ("coding1" if self.coding_frame == 0 else "coding2"), False
        if self.state in (self.STATE_DRAG, self.STATE_FALL):
            return "drag", False
        return self.state if self.state in (self.STATE_SIT, self.STATE_PAT, self.STATE_POKE, self.STATE_SLEEP, self.STATE_THINK, self.STATE_SULK) else "idle", False
