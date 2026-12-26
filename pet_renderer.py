from __future__ import annotations

import math, os, random, time
from typing import Callable, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
from monitors import QuotaSnapshot
from pet_behavior import CODE_GLYPHS, Particle, PetBehavior, step_particles
from win32_layer import LayeredPetWindow, get_monitor_work_and_full

GEMINI_COLORS = [(49, 134, 255), (252, 65, 61), (251, 188, 4), (0, 185, 92)]
CODE_COLORS = [(112, 232, 255), (96, 172, 255), (204, 168, 255), (102, 238, 178)]
SCALE_PRESETS = {"small": 152, "medium": 198, "large": 250}
SPRITE_NAMES = ("idle", "idle_blink", "walk1", "walk2", "poke", "pat", "drag", "sit", "think", "sleep", "coding1", "coding2", "sulk")
MINI_NAMES = ("coding1", "coding2", "walk1", "walk2", "pat", "poke", "idle")
FLIP_NAMES = ("walk1", "walk2")
BASELINE_RATIO = 488.0 / 512.0
MAX_MINI_PETS = 8
_CLEAR = (0, 0, 0, 0)
_measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1), _CLEAR))

def _cache_get(cache: dict, key, limit: int, builder):
    if key not in cache:
        if len(cache) > limit:
            cache.clear()
        cache[key] = builder()
    return cache[key]

def _place_sprite(base: Image.Image, s: int, sx: float, sy: float, tilt: float,
                  cx: int, anchor_y: int, hop: float, drop: float = 0.0):
    nw, nh = max(12, int(round(s * sx))), max(12, int(round(s * sy)))
    spr = base.resize((nw, nh), Image.Resampling.BILINEAR) if (abs(nw - s) > 1 or abs(nh - s) > 1) else base
    if abs(tilt) > 0.35:
        spr = spr.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=True)
    return spr, cx - spr.width // 2, int(round(anchor_y - int(round(spr.height * BASELINE_RATIO)) + hop + drop))


def _load_font(paths: Tuple[str, ...], size: int):
    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()

_CN_FONTS = (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf")
_MONO_FONTS = (r"C:\Windows\Fonts\consolab.ttf", r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\msyh.ttc")

def _star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_out: float, r_in: float, fill, ang: float = 0.0) -> None:
    draw.polygon([(cx + math.cos(ang + i * 0.785398) * (r_out if i % 2 == 0 else r_in),
                   cy + math.sin(ang + i * 0.785398) * (r_out if i % 2 == 0 else r_in)) for i in range(8)], fill=fill)

def _heart(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float, fill) -> None:
    k = size / 18.0
    pts = [(cx + 16.0 * (math.sin(t) ** 3) * k,
            cy - (13.0 * math.cos(t) - 5.0 * math.cos(2 * t) - 2.0 * math.cos(3 * t) - math.cos(4 * t)) * k)
           for t in (i * math.tau / 16 for i in range(16))]
    draw.polygon(pts, fill=fill)

def _draw_particles(draw: ImageDraw.ImageDraw, particles: List[Particle], cx: int, top_y: int,
                    s: int, t: float, font_code, font_zzz, accent=None, mini: bool = False) -> None:
    for p in particles:
        prog = p.age / max(0.01, p.max_age)
        af = (prog / 0.2 if prog < 0.2 else max(0.0, 1.0 - (prog - 0.2) / 0.8)) if not mini else max(0.0, 1.0 - prog)
        alpha = int(round(af * (235 if mini else 240)))
        if alpha <= 5:
            continue
        px, py = cx + p.x * s, top_y + p.y * s
        if p.kind == "sparkle":
            col = accent if accent is not None else GEMINI_COLORS[p.color_idx % 4]
            ro = ((5.0 if mini else 6.5) + (0.0 if mini else math.sin(t * 8.0 + p.phase) * 1.5)) * p.size
            ang = t * (2.0 if mini else 1.5) + (0.0 if mini else p.phase)
            if not mini:
                _star(draw, px, py, ro * 1.3, ro * 0.45, (*col, int(alpha * 0.45)), ang)
            _star(draw, px, py, ro, ro * 0.32, (*col, alpha), ang)
            _star(draw, px, py, ro * 0.48, ro * 0.17, (255, 255, 255, alpha), ang)
        elif p.kind == "heart":
            _heart(draw, px, py, 9.5 * p.size, (255, 110, 165, alpha))
        elif p.kind == "zzz":
            draw.text((px, py), "Z" if p.size > 0.95 else "z", font=font_zzz,
                      fill=(128, 148, 255, alpha), stroke_width=2, stroke_fill=(255, 255, 255, alpha))
        elif p.kind == "code":
            col = CODE_COLORS[p.color_idx % 4]
            draw.text((px, py), p.text or "</>", font=font_code, anchor="mm",
                      fill=(*col, alpha), stroke_width=2, stroke_fill=(24, 24, 52, alpha))
        elif p.kind == "sulk":
            if p.color_idx % 2 == 0:
                g = 3.2 * p.size
                arm = 4.6 * p.size
                red = (255, 76, 108, alpha)
                wht = (255, 245, 248, alpha)
                for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    pts = [(px + sx * (g + arm), py + sy * g), (px + sx * g, py + sy * g), (px + sx * g, py + sy * (g + arm))]
                    draw.line(pts, fill=wht, width=4, joint="curve")
                    draw.line(pts, fill=red, width=2, joint="curve")
            else:
                r = 5.5 * p.size
                outline = (92, 78, 132, int(alpha * 0.85))
                body = (152, 136, 188, int(alpha * 0.92))
                for dx, dy, k in ((-r * 0.85, r * 0.15, 0.78), (0.0, -r * 0.35, 1.0), (r * 0.85, r * 0.15, 0.78)):
                    rr = r * k
                    draw.ellipse([px + dx - rr - 1, py + dy - rr - 1, px + dx + rr + 1, py + dy + rr + 1], fill=outline)
                for dx, dy, k in ((-r * 0.85, r * 0.15, 0.78), (0.0, -r * 0.35, 1.0), (r * 0.85, r * 0.15, 0.78)):
                    rr = r * k
                    draw.ellipse([px + dx - rr, py + dy - rr, px + dx + rr, py + dy + rr], fill=body)

def _fade_image(img: Image.Image, fade: float) -> Image.Image:
    if fade >= 0.99:
        return img
    r, g, b, a = img.split()
    return Image.merge("RGBA", (r, g, b, a.point(lambda px: int(px * fade))))

def _render_bubble_bitmap(text: str, font, max_w: int, border_rgb: Tuple[int, int, int],
                          radius: int = 13, pad_x: int = 13, pad_y: int = 8, pointer: bool = True) -> Image.Image:
    bb = _measure_draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    bw, bh = min(max_w, tw + pad_x * 2), th + pad_y * 2
    ext_y, ext_x = (10 if pointer else 2), (3 if pointer else 1)
    img = Image.new("RGBA", (bw + ext_x, bh + ext_y), _CLEAR)
    d = ImageDraw.Draw(img, "RGBA")
    if pointer:
        d.rounded_rectangle([2, 3, bw + 2, bh + 3], radius=radius, fill=(55, 45, 110, 48))
    d.rounded_rectangle([0, 0, bw, bh], radius=radius, fill=(252, 251, 255, 242), outline=(*border_rgb, 215), width=2 if pointer else 1)
    if pointer:
        cx = bw // 2
        d.polygon([(cx - 6, bh - 1), (cx + 6, bh - 1), (cx, bh + 7)], fill=(252, 251, 255, 242))
        d.line([(cx - 6, bh), (cx, bh + 7), (cx + 6, bh)], fill=(*border_rgb, 215), width=2)
    d.text(((bw - tw) // 2 - bb[0], (bh - th) // 2 - bb[1]), text, font=font, fill=(52, 46, 98, 255))
    return img

class SpriteAtlas:
    """Loads 512x512 PNGs temporarily, downscales to main & mini sizes, keeps only walk flips."""

    def __init__(self, sprite_dir: str, main_size: int, skin: str = "default") -> None:
        self.sprite_dir = sprite_dir
        self.skin = skin
        self.main_size = self.mini_size = 0
        self.main: Dict[Tuple[str, bool], Image.Image] = {}
        self.mini: Dict[Tuple[str, bool], Image.Image] = {}
        self.rebuild(main_size, skin=skin)

    def _resolve_sprite_path(self, name: str) -> str:
        if self.skin != "default":
            themed = os.path.join(self.sprite_dir, self.skin, f"{name}.png")
            if os.path.exists(themed):
                return themed
        return os.path.join(self.sprite_dir, f"{name}.png")

    def _resolve_mini_path(self, name: str) -> Optional[str]:
        if self.skin != "default":
            themed = os.path.join(self.sprite_dir, self.skin, "mini", f"{name}.png")
            if os.path.exists(themed):
                return themed
        return None

    def rebuild(self, main_size: int, skin: Optional[str] = None) -> None:
        if skin is not None:
            self.skin = skin
        self.main_size = main_size
        self.mini_size = max(78, int(round(main_size * 0.58)))
        self.main.clear()
        self.mini.clear()
        for name in SPRITE_NAMES:
            path = self._resolve_sprite_path(name)
            if not os.path.exists(path):
                raise FileNotFoundError(f"Missing sprite asset: {path}")
            with Image.open(path) as src:
                rgba = src.convert("RGBA")
                m_img = rgba.resize((self.main_size, self.main_size), Image.Resampling.LANCZOS)
                self.main[(name, False)] = m_img
                if name in FLIP_NAMES:
                    self.main[(name, True)] = m_img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                if name in MINI_NAMES:
                    mini_path = self._resolve_mini_path(name)
                    if mini_path is not None:
                        with Image.open(mini_path) as msrc:
                            s_img = msrc.convert("RGBA").resize((self.mini_size, self.mini_size), Image.Resampling.LANCZOS)
                    else:
                        s_img = m_img.resize((self.mini_size, self.mini_size), Image.Resampling.LANCZOS)
                    self.mini[(name, False)] = s_img
                    if name in FLIP_NAMES:
                        self.mini[(name, True)] = s_img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    def get_main(self, name: str, flip: bool = False) -> Image.Image:
        return self.main.get((name, flip)) or self.main[(name, False)]

    def get_mini(self, name: str, flip: bool = False) -> Image.Image:
        return self.mini.get((name, flip)) or self.mini.get((name, False)) or self.mini[("idle", False)]

class PetRenderer:
    def __init__(self, sprite_dir: str, size_preset: str = "medium", skin: str = "default") -> None:
        self.sprite_dir = sprite_dir
        self.size_preset = size_preset
        self.atlas = SpriteAtlas(sprite_dir, SCALE_PRESETS.get(size_preset, 198), skin=skin)
        self.sprite_rect: Tuple[int, int, int, int] = (0, 0, 100, 100)
        self._sit_drop_lerp = 0.0
        self._hud_cache: Dict[Tuple, Image.Image] = {}
        self._bubble_cache: Dict[Tuple[str, str], Image.Image] = {}
        self._apply_dims(size_preset)

    def _apply_dims(self, preset: str) -> None:
        self.size_preset = preset
        self.sprite_size = SCALE_PRESETS.get(preset, 198)
        self.bottom_overhang = int(round(self.sprite_size * 0.23))
        self.canvas_w = max(self.sprite_size + 116, 348)
        self.canvas_h = self.sprite_size + 114 + self.bottom_overhang
        self.foot_anchor_y = self.canvas_h - self.bottom_overhang
        self._font_bubble = _load_font(_CN_FONTS, 13 if preset == "small" else 14)
        self._font_hud = _load_font(_CN_FONTS, 11 if preset == "small" else 12)
        self._font_zzz = _load_font(_CN_FONTS, 14 if preset == "small" else 17)
        self._font_code = _load_font(_MONO_FONTS, 12 if preset == "small" else 13)
        self._frame = Image.new("RGBA", (self.canvas_w, self.canvas_h), _CLEAR)
        self._overlay = Image.new("RGBA", (self.canvas_w, self.canvas_h), _CLEAR)
        self._clear_box = (0, 0, self.canvas_w, self.canvas_h)
        self._hud_cache.clear()
        self._bubble_cache.clear()

    def set_size_preset(self, preset: str) -> None:
        self.atlas.rebuild(SCALE_PRESETS.get(preset, 198))
        self._apply_dims(preset)

    def set_skin(self, skin: str) -> None:
        if skin != self.atlas.skin:
            self.atlas.rebuild(self.sprite_size, skin=skin)

    def compute_window_pos(self, behavior: PetBehavior) -> Tuple[int, int]:
        return int(round(behavior.x - self.canvas_w / 2.0)), int(round(behavior.y - self.foot_anchor_y))

    def _get_hud_bitmap(self, quota: QuotaSnapshot) -> Optional[Image.Image]:
        p5 = None if quota.five_hour.remaining_pct is None else int(round(max(0.0, min(100.0, quota.five_hour.remaining_pct))))
        pw = None if quota.weekly.remaining_pct is None else int(round(max(0.0, min(100.0, quota.weekly.remaining_pct))))
        if p5 is None and pw is None:
            return None
        def _build() -> Image.Image:
            items = [(lbl, v) for lbl, v in (("5h", p5), ("周", pw)) if v is not None]
            low, bar_w, bar_h, sep_w, pad_x, pill_h = any(v <= 20 for _, v in items), 28, 6, (13 if len(items) > 1 else 0), 10, 22
            metrics = []
            for lbl, pct in items:
                ps = f"{pct}%"
                lb, pb = _measure_draw.textbbox((0, 0), lbl, font=self._font_hud), _measure_draw.textbbox((0, 0), ps, font=self._font_hud)
                metrics.append((lbl, pct, ps, lb, pb, (lb[2] - lb[0]) + 4 + bar_w + 4 + (pb[2] - pb[0])))
            pw_tot = pad_x * 2 + sum(m[5] for m in metrics) + sep_w * (len(metrics) - 1)
            img = Image.new("RGBA", (pw_tot + 3, pill_h + 3), _CLEAR)
            d = ImageDraw.Draw(img, "RGBA")
            d.rounded_rectangle([1, 2, pw_tot + 1, pill_h + 2], radius=11, fill=(15, 16, 32, 70))
            d.rounded_rectangle([0, 0, pw_tot, pill_h], radius=11, fill=(28, 30, 56, 222),
                                outline=(255, 102, 110, 235) if low else (142, 138, 240, 215), width=1)
            cx, mid_y = pad_x, pill_h // 2
            for i, (lbl, pct, ps, lb, pb, _) in enumerate(metrics):
                if i:
                    d.line([(cx + sep_w // 2, 5), (cx + sep_w // 2, pill_h - 5)], fill=(120, 124, 175, 160), width=1)
                    cx += sep_w
                d.text((cx - lb[0], mid_y - (lb[3] - lb[1]) // 2 - lb[1]), lbl, font=self._font_hud, fill=(198, 206, 255, 245))
                cx += (lb[2] - lb[0]) + 4
                by0 = mid_y - bar_h // 2
                d.rounded_rectangle([cx, by0, cx + bar_w, by0 + bar_h], radius=3, fill=(62, 66, 104, 220))
                if (fw := int(round(bar_w * pct / 100.0))) > 0:
                    d.rounded_rectangle([cx, by0, cx + max(3, fw), by0 + bar_h], radius=3,
                                        fill=(255, 92, 98, 255) if pct <= 20 else ((251, 188, 4, 255) if pct <= 50 else (56, 214, 146, 255)))
                cx += bar_w + 4
                d.text((cx - pb[0], mid_y - (pb[3] - pb[1]) // 2 - pb[1]), ps, font=self._font_hud,
                       fill=(255, 145, 148, 255) if pct <= 20 else (244, 246, 255, 250))
                cx += pb[2] - pb[0]
            return img
        return _cache_get(self._hud_cache, (p5, pw, self.size_preset), 16, _build)

    def _get_bubble_bitmap(self, text: str) -> Image.Image:
        return _cache_get(self._bubble_cache, (text, self.size_preset), 24,
                          lambda: _render_bubble_bitmap(text, self._font_bubble, self.canvas_w - 20, (135, 128, 232)))

    def _draw_halo(self, draw: ImageDraw.ImageDraw, cx: int, cy: int, s: int, t: float) -> None:
        rx, ry, cy_f, deg = s * 0.18, s * 0.052, cy + math.sin(t * 3.5) * 3.0, (t * 110.0) % 360.0
        b_glow, b_core = [cx - rx - 2, cy_f - ry - 2, cx + rx + 2, cy_f + ry + 2], [cx - rx, cy_f - ry, cx + rx, cy_f + ry]
        for i, col in enumerate(GEMINI_COLORS):
            st = deg + i * 90.0
            draw.arc(b_glow, st, st + 88.0, fill=(*col, 95), width=5)
            draw.arc(b_core, st, st + 88.0, fill=(*col, 235), width=3)
        ang = math.radians(deg * 1.4)
        _star(draw, cx + math.cos(ang) * rx, cy_f + math.sin(ang) * ry, 7.5, 2.5, (255, 255, 255, 245), t * 2.0)

    def render(self, behavior: PetBehavior, quota: Optional[QuotaSnapshot] = None,
               show_quota_hud: bool = False) -> Tuple[Image.Image, int, int]:
        frame = self._frame
        frame.paste(_CLEAR, self._clear_box)
        sk, fh = behavior.get_active_sprite_key()
        base = self.atlas.get_main(sk, fh)

        target_drop = self.sprite_size * 0.175 if (behavior.state == PetBehavior.STATE_SIT and behavior.on_taskbar) else 0.0
        self._sit_drop_lerp += (target_drop - self._sit_drop_lerp) * 0.25

        br = math.sin(behavior.total_time * (1.6 if behavior.state == PetBehavior.STATE_SLEEP else 2.8)) * (0.022 if behavior.state == PetBehavior.STATE_SLEEP else 0.015)
        s, cx = self.sprite_size, self.canvas_w // 2
        spr, px, py = _place_sprite(base, s, behavior.squash_x * (1.0 - br * 0.5), behavior.squash_y * (1.0 + br),
                                    behavior.tilt_deg, cx, self.foot_anchor_y, behavior.hop_offset, self._sit_drop_lerp)
        self.sprite_rect = (px, py, px + spr.width, py + spr.height)
        frame.alpha_composite(spr, (px, py))

        if behavior.particles or behavior.state == PetBehavior.STATE_THINK:
            ov = self._overlay
            ov.paste(_CLEAR, self._clear_box)
            od = ImageDraw.Draw(ov, "RGBA")
            if behavior.state == PetBehavior.STATE_THINK:
                self._draw_halo(od, cx, py + int(s * 0.16), s, behavior.total_time)
            if behavior.particles:
                _draw_particles(od, behavior.particles, cx, py, s, behavior.total_time, self._font_code, self._font_zzz)
            frame.alpha_composite(ov, (0, 0))

        hud_top: Optional[int] = None
        if show_quota_hud and quota is not None and quota.status == "ok" and quota.has_data():
            if (hud := self._get_hud_bitmap(quota)) is not None:
                off = 0.32 if behavior.state == PetBehavior.STATE_SLEEP else (0.14 if behavior.state == PetBehavior.STATE_CODING else (0.04 if behavior.state == PetBehavior.STATE_THINK else 0.06))
                hb = max(72, py + int(s * off))
                hud_top = hb - hud.height + 3
                frame.alpha_composite(hud, (cx - hud.width // 2, hud_top))

        if behavior.bubble_timer > 0.0 and behavior.bubble_text:
            el = behavior.bubble_duration - behavior.bubble_timer
            fade = max(0.0, min(1.0, el / 0.15 if el < 0.15 else (behavior.bubble_timer / 0.35 if behavior.bubble_timer < 0.35 else 1.0)))
            bub = _fade_image(self._get_bubble_bitmap(behavior.bubble_text), fade)
            anchor = (hud_top - 2) if hud_top is not None else (py + int(s * (0.15 if behavior.state == PetBehavior.STATE_CODING else (0.04 if behavior.state == PetBehavior.STATE_THINK else 0.07))))
            bx = max(6, min(self.canvas_w - bub.width - 6, cx - bub.width // 2))
            frame.alpha_composite(bub, (bx, max(4, anchor - bub.height)))

        wx, wy = self.compute_window_pos(behavior)
        return frame, wx, wy

def _trunc(s: str, n: int = 12) -> str:
    t = s.strip() or "子智能体"
    return t if len(t) <= n else t[:n - 1] + "…"

class MiniGeminiPet:
    STATE_SPAWNING, STATE_CODING, STATE_POKE, STATE_DESPAWNING = "spawning", "coding", "poke", "despawning"

    def __init__(self, subagent_id: str, role: str, color_idx: int, atlas: SpriteAtlas,
                 mgr: "MiniPetManager", spawn_x: float, spawn_y: float, target_x: float, target_y: float,
                 on_context_menu: Optional[Callable[[int, int], None]] = None, topmost: bool = True) -> None:
        self.subagent_id, self.role, self.color_idx, self.atlas, self.mgr = subagent_id, _trunc(role), color_idx % 4, atlas, mgr
        self.start_x, self.start_y = self.x, self.y = float(spawn_x), float(spawn_y)
        self.target_x, self.target_y, self.facing = float(target_x), float(target_y), (-1 if target_x < spawn_x else 1)
        self.state, self.state_timer, self.total_time = self.STATE_SPAWNING, 0.0, random.uniform(0.0, 2.0)
        self.frame_idx, self.anim_acc, self.particle_acc = random.randint(0, 1), 0.0, 0.0
        self.particles: List[Particle] = []
        self.bubble_text, self.bubble_timer, self.is_moving_slot, self.finished = "", 0.0, False, False
        self.window = LayeredPetWindow(mgr.canvas_w, mgr.canvas_h, 30, tooltip=f"小Gemini娘 - {self.role}",
                                       is_primary=False, add_tray=False, start_timer=False)
        self.window.set_topmost(topmost)
        self.window.on_mouse_down = lambda lx, ly: self.trigger_poke()
        if on_context_menu:
            self.window.on_context_menu = on_context_menu
        self._emit("sparkle", 4)

    def _set_bubble_state(self, state: str, text: str, dur: float, fx: int) -> None:
        if self.state != self.STATE_DESPAWNING:
            self.state, self.state_timer, self.bubble_text, self.bubble_timer = state, 0.0, text, dur
            self._emit("sparkle", fx)

    def trigger_poke(self) -> None:
        msg = "嘎吱嘎吱干活中~" if self.atlas.skin == "necrobinder" else "全力干活中喵~"
        self._set_bubble_state(self.STATE_POKE, msg, 2.0, 3)
    def start_despawn(self) -> None: self._set_bubble_state(self.STATE_DESPAWNING, "搞定☆", 0.7, 5)

    def _emit(self, kind: str, count: int = 1) -> None:
        for _ in range(count):
            if len(self.particles) >= 16:
                del self.particles[0]
            s = random.choice((-1, 1))
            is_c = kind == "code"
            self.particles.append(Particle(
                kind, s * random.uniform(0.24, 0.46), random.uniform(0.22, 0.56) if is_c else random.uniform(0.08, 0.48),
                s * random.uniform(0.03, 0.16), random.uniform(-0.42, -0.18), 0.0,
                random.uniform(0.85, 1.25) if is_c else random.uniform(0.65, 1.1),
                0.85 if is_c else random.uniform(0.6, 0.9), self.color_idx, 0.0,
                random.choice(CODE_GLYPHS) if is_c else "",
            ))

    def update(self, dt: float) -> None:
        dt = min(dt, 0.08)
        self.total_time += dt
        self.state_timer += dt
        self.bubble_timer = max(0.0, self.bubble_timer - dt)
        if self.particles:
            self.particles = step_particles(self.particles, dt)
        if self.state == self.STATE_SPAWNING:
            t = min(1.0, self.state_timer / 0.55)
            ease = 1.0 - (1.0 - t) ** 3
            self.x, self.y = self.start_x + (self.target_x - self.start_x) * ease, self.start_y + (self.target_y - self.start_y) * ease - math.sin(t * math.pi) * 34.0
            self.facing = -1 if self.target_x < self.start_x else 1
            if t >= 1.0:
                self.x, self.y, self.state, self.state_timer = self.target_x, self.target_y, self.STATE_CODING, 0.0
                self._emit("code", 1)
        elif self.state == self.STATE_CODING:
            dx, dy = self.target_x - self.x, self.target_y - self.y
            self.is_moving_slot = abs(dx) > 24.0
            if self.is_moving_slot:
                self.x += min(abs(dx), 115.0 * dt) * (1 if dx > 0 else -1)
                self.facing = 1 if dx > 0 else -1
            else:
                self.x += dx * min(1.0, dt * 10.0)
            self.y += dy * min(1.0, dt * 12.0)
            self.anim_acc += dt
            if self.anim_acc >= 0.17:
                self.anim_acc, self.frame_idx = 0.0, 1 - self.frame_idx
            self.particle_acc += dt
            if self.particle_acc >= 0.55:
                self.particle_acc = 0.0
                self._emit("code" if random.random() < 0.72 else "sparkle", 1)
        elif self.state == self.STATE_POKE:
            self.y += (self.target_y - self.y) * min(1.0, dt * 12.0)
            if self.state_timer >= 0.65:
                self.state, self.state_timer = self.STATE_CODING, 0.0
        elif self.state == self.STATE_DESPAWNING and self.state_timer >= 0.65:
            self.finished = True
            self.close()

    def render_image(self) -> Tuple[Image.Image, int, int, int]:
        cw, ch, s = self.mgr.canvas_w, self.mgr.canvas_h, self.atlas.mini_size
        frame = self.mgr.get_buf("_scratch", cw, ch)
        frame.paste(_CLEAR, (0, 0, cw, ch))
        scale, alpha_mul, hop, tilt, sk, flip = 1.0, 1.0, 0.0, 0.0, "coding1", False
        if self.state == self.STATE_SPAWNING:
            t = min(1.0, self.state_timer / 0.55)
            scale = 0.35 + 0.65 * (1.0 - (1.0 - t) ** 3) + (math.sin((t - 0.65) / 0.35 * math.pi) * 0.12 if 0.65 < t < 1.0 else 0.0)
            alpha_mul, sk = min(1.0, t / 0.35), "pat"
        elif self.state == self.STATE_DESPAWNING:
            t = min(1.0, self.state_timer / 0.65)
            hop = -math.sin(min(1.0, t * 1.4) * math.pi) * 18.0
            tail = max(0.0, (t - 0.35) / 0.65)
            scale, alpha_mul, sk = 1.0 - 0.48 * tail, max(0.0, 1.0 - tail), "pat"
        elif self.state == self.STATE_POKE:
            hop = -math.sin(min(1.0, self.state_timer / 0.45) * math.pi) * 16.0
            tilt, sk = math.sin(self.state_timer * 18.0) * max(0.0, 1.0 - self.state_timer) * 6.0, "poke"
        elif self.is_moving_slot:
            sk, flip = ("walk1" if self.frame_idx == 0 else "walk2"), self.facing > 0
            hop, tilt = -abs(math.sin(self.total_time * 15.0)) * 3.5, math.sin(self.total_time * 15.0) * 3.0
        else:
            sk = "coding1" if self.frame_idx == 0 else "coding2"
            hop, tilt = -abs(math.sin(self.total_time * 18.0)) * 1.4, math.sin(self.total_time * 18.0) * 1.6

        cx = cw // 2
        spr, px, py = _place_sprite(self.atlas.get_mini(sk, flip), s, scale, scale, tilt, cx, self.mgr.foot_anchor_y, hop)
        frame.alpha_composite(spr, (px, py))

        accent = GEMINI_COLORS[self.color_idx]
        if self.particles:
            ov = self.mgr.get_buf("_overlay", cw, ch)
            ov.paste(_CLEAR, (0, 0, cw, ch))
            _draw_particles(ImageDraw.Draw(ov, "RGBA"), self.particles, cx, py, s, self.total_time,
                            self.mgr.font_code, self.mgr.font_code, accent=accent, mini=True)
            frame.alpha_composite(ov, (0, 0))

        badge = self.mgr.get_role_badge(self.role, self.color_idx)
        pill_top = max(26, py + int(s * 0.14)) - badge.height
        frame.alpha_composite(badge, (cx - badge.width // 2, pill_top))
        if self.bubble_timer > 0.0 and self.bubble_text:
            bub = self.mgr.get_bubble(self.bubble_text, self.color_idx)
            frame.alpha_composite(bub, (max(4, min(cw - bub.width - 4, cx - bub.width // 2)), max(2, pill_top - 3 - bub.height)))
        return frame, int(round(self.x - cw / 2.0)), int(round(self.y - self.mgr.foot_anchor_y)), int(round(255 * alpha_mul))

    def render_to_window(self) -> None:
        if not self.finished:
            self.window.render_frame(*self.render_image())
    def close(self) -> None: self.finished = True; self.window.close()

class MiniPetManager:
    def __init__(self, atlas: SpriteAtlas, main_sprite_size: int,
                 on_context_menu: Optional[Callable[[int, int], None]] = None, topmost: bool = True) -> None:
        self.atlas, self.main_sprite_size, self.on_context_menu, self.topmost = atlas, main_sprite_size, on_context_menu, topmost
        self.minis: Dict[str, MiniGeminiPet] = {}
        self._color_seq, self._preview_until = 0, 0.0
        self._preview_items: List[Dict[str, object]] = []
        self._last_live: List[Dict[str, object]] = []
        self._badge_cache: Dict[Tuple, Image.Image] = {}
        self._bubble_cache: Dict[Tuple, Image.Image] = {}
        self._scratch = self._overlay = None
        self._sync_dims()

    def _sync_dims(self) -> None:
        ms = self.atlas.mini_size
        self.canvas_w, self.canvas_h = max(144, ms + 52), ms + 62
        self.foot_anchor_y = self.canvas_h - 14
        self.font_role = _load_font(_CN_FONTS, 10 if ms < 100 else 11)
        self.font_code = _load_font(_MONO_FONTS, 10 if ms < 100 else 11)
        self.font_bubble = _load_font(_CN_FONTS, 11)
        self._badge_cache.clear()
        self._bubble_cache.clear()
        self._scratch = self._overlay = None

    def get_buf(self, attr: str, w: int, h: int) -> Image.Image:
        buf = getattr(self, attr)
        if buf is None or buf.size != (w, h):
            buf = Image.new("RGBA", (w, h), _CLEAR)
            setattr(self, attr, buf)
        return buf

    def get_role_badge(self, role: str, color_idx: int) -> Image.Image:
        def _build() -> Image.Image:
            accent, bb = GEMINI_COLORS[color_idx % 4], _measure_draw.textbbox((0, 0), role, font=self.font_role)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            pw, ph = min(self.canvas_w - 8, tw + 22), max(16, th + 6)
            img = Image.new("RGBA", (pw + 1, ph + 1), _CLEAR)
            d, dy = ImageDraw.Draw(img, "RGBA"), ph // 2
            d.rounded_rectangle([0, 0, pw, ph], radius=8, fill=(28, 30, 56, 224), outline=(*accent, 235), width=1)
            d.ellipse([5, dy - 2, 9, dy + 2], fill=(*accent, 255))
            d.text((12 - bb[0], dy - th // 2 - bb[1]), role, font=self.font_role, fill=(242, 246, 255, 250))
            return img
        return _cache_get(self._badge_cache, (role, color_idx, self.atlas.mini_size), 24, _build)

    def get_bubble(self, text: str, color_idx: int) -> Image.Image:
        return _cache_get(self._bubble_cache, (text, color_idx, self.atlas.mini_size), 16,
                          lambda: _render_bubble_bitmap(text, self.font_bubble, self.canvas_w - 8,
                                                        GEMINI_COLORS[color_idx % 4], 9, 7, 4, False))

    @property
    def is_previewing(self) -> bool:
        return bool(self._preview_items) and time.time() < self._preview_until

    def set_main_size(self, main_sprite_size: int) -> None: self.main_sprite_size = main_sprite_size; self._sync_dims()
    def set_topmost(self, topmost: bool) -> None:
        self.topmost = topmost
        for m in self.minis.values(): m.window.set_topmost(topmost)
    def close_all(self) -> None:
        for m in list(self.minis.values()): m.close()
        self.minis.clear(); self._preview_items = []

    def trigger_preview(self, count: int = 2, duration: float = 12.0, anchor_x: float = 800.0, anchor_y: float = 900.0) -> bool:
        if self.is_previewing:
            self._preview_items, self._preview_until = [], 0.0
            self.sync_subagents(self._last_live, anchor_x, anchor_y)
            return False
        labels = ("奥斯提1号", "奥斯提2号", "奥斯提3号", "奥斯提4号") if self.atlas.skin == "necrobinder" else ("研究员", "画师", "代码助手", "测试喵")
        self._preview_items = [{"id": f"__preview_{i}", "role": labels[i % 4]} for i in range(max(1, min(MAX_MINI_PETS, count)))]
        self._preview_until = time.time() + duration
        self.sync_subagents(self._last_live, anchor_x, anchor_y)
        return True

    def _compute_slots(self, count: int, ax: float, ay: float) -> List[Tuple[float, float]]:
        if count <= 0:
            return []
        wl, _, wr, wb = get_monitor_work_and_full(int(ax), int(ay))[0]
        min_x, max_x = float(wl + 54), float(wr - 54)
        spacing = float(max(84, int(round(self.main_sprite_size * 0.62))))
        fy = float(wb) if abs(ay - wb) <= 12 else float(ay)
        slots: List[Tuple[float, float]] = []
        used: List[float] = []
        for k in range(1, count + 4):
            for cx in (ax - k * spacing, ax + k * spacing):
                if len(slots) < count and min_x <= cx <= max_x and all(abs(cx - u) >= spacing * 0.72 for u in used):
                    slots.append((cx, fy))
                    used.append(cx)
        while len(slots) < count:
            slots.append((max(min_x, min(max_x, ax - (len(slots) + 1) * spacing * 0.6)), fy))
        return slots

    def _clear_preview_if_expired(self) -> bool:
        if self._preview_items and time.time() >= self._preview_until:
            self._preview_items = []
            return True
        return False

    def sync_subagents(self, live_subagents: List[Dict[str, object]], ax: float, ay: float) -> int:
        self._last_live = list(live_subagents)
        self._clear_preview_if_expired()
        desired = list(live_subagents)
        seen = {str(i["id"]) for i in desired}
        desired.extend(p for p in self._preview_items if str(p["id"]) not in seen)
        desired = desired[:MAX_MINI_PETS]
        d_ids, slots = {str(i["id"]) for i in desired}, self._compute_slots(len(desired), ax, ay)
        for cid, m in list(self.minis.items()):
            if cid not in d_ids and m.state != MiniGeminiPet.STATE_DESPAWNING:
                m.start_despawn()
        for (tx, ty), item in zip(slots, desired):
            cid, role = str(item["id"]), str(item.get("role") or "子智能体")
            ex = self.minis.get(cid)
            if ex is None or ex.finished:
                self.minis[cid] = MiniGeminiPet(cid, role, self._color_seq, self.atlas, self, ax, ay, tx, ty, self.on_context_menu, self.topmost)
                self._color_seq += 1
            else:
                ex.role, ex.target_x, ex.target_y = _trunc(role), float(tx), float(ty)
                if ex.state == MiniGeminiPet.STATE_DESPAWNING:
                    ex.state, ex.state_timer, ex.bubble_timer = MiniGeminiPet.STATE_CODING, 0.0, 0.0
        return len(desired)

    def update_and_render(self, dt: float, ax: float, ay: float, topmost: bool, check_zorder: bool = False) -> None:
        self.topmost = topmost
        if self._clear_preview_if_expired():
            self.sync_subagents(self._last_live, ax, ay)
        live = [c for c, m in self.minis.items() if m.state != MiniGeminiPet.STATE_DESPAWNING and not m.finished]
        for c, (tx, ty) in zip(live, self._compute_slots(len(live), ax, ay)):
            self.minis[c].target_x, self.minis[c].target_y = float(tx), float(ty)
        for c in list(self.minis):
            m = self.minis[c]
            m.update(dt)
            if m.finished:
                self.minis.pop(c, None)
            else:
                if check_zorder and topmost: m.window.ensure_above_taskbar()
                m.render_to_window()
