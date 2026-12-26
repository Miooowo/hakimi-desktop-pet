from __future__ import annotations

import ctypes, os
from ctypes import wintypes as wt
from typing import Callable, Dict, Optional, Tuple
from PIL import Image, ImageChops

WS_POPUP, WS_VISIBLE = 0x80000000, 0x10000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x8, 0x80, 0x80000, 0x8000000
WM_DESTROY, WM_TIMER = 0x0002, 0x0113
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_MOUSELEAVE = 0x0200, 0x0201, 0x0202, 0x0203, 0x0205, 0x02A3
WM_TRAYICON = 0x0414
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
MF_STRING, MF_GRAYED, MF_CHECKED, MF_POPUP, MF_SEPARATOR = 0x0, 0x1, 0x8, 0x10, 0x800
TPM_FLAGS = 0x0002 | 0x0020 | 0x0100
MB_YESNO, MB_ICONQUESTION, MB_ICONINFORMATION, MB_SETFOREGROUND, MB_TOPMOST, IDYES = 0x4, 0x20, 0x40, 0x10000, 0x40000, 6
TH32CS_SNAPPROCESS, PROCESS_QUERY_LIMITED_INFORMATION = 0x2, 0x1000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
SINGLE_INSTANCE_MUTEX = "Local\\GeminiChanDesktopPetMutex"
ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000

LRESULT, WPARAM, LPARAM = ctypes.c_ssize_t, ctypes.c_size_t, ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)

def _struct(name: str, fields: list):
    return type(name, (ctypes.Structure,), {"_fields_": fields})

POINT = _struct("POINT", [("x", wt.LONG), ("y", wt.LONG)])
SIZE = _struct("SIZE", [("cx", wt.LONG), ("cy", wt.LONG)])
RECT = _struct("RECT", [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)])
BLENDFUNCTION = _struct("BLENDFUNCTION", [("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte),
                                          ("SourceConstantAlpha", ctypes.c_byte), ("AlphaFormat", ctypes.c_byte)])
BITMAPINFOHEADER = _struct("BITMAPINFOHEADER", [
    ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
    ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
])
BITMAPINFO = _struct("BITMAPINFO", [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)])
WNDCLASSEXW = _struct("WNDCLASSEXW", [
    ("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
    ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
    ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON),
])
MSG = _struct("MSG", [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", WPARAM), ("lParam", LPARAM), ("time", wt.DWORD), ("pt", POINT)])
MONITORINFO = _struct("MONITORINFO", [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wt.DWORD)])
TRACKMOUSEEVENT = _struct("TRACKMOUSEEVENT", [("cbSize", wt.DWORD), ("dwFlags", wt.DWORD), ("hwndTrack", wt.HWND), ("dwHoverTime", wt.DWORD)])
NOTIFYICONDATAW = _struct("NOTIFYICONDATAW", [
    ("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT),
    ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128), ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD),
    ("szInfo", wt.WCHAR * 256), ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
])
LASTINPUTINFO = _struct("LASTINPUTINFO", [("cbSize", wt.UINT), ("dwTime", wt.DWORD)])
FILETIME = _struct("FILETIME", [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)])
PROCESSENTRY32W = _struct("PROCESSENTRY32W", [
    ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
    ("szExeFile", wt.WCHAR * 260),
])

def _bind(dll, specs):
    for name, argtypes, restype in specs:
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = argtypes, restype

user32, gdi32, kernel32, shell32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32, ctypes.windll.shell32
_c_int, _c_void_p = ctypes.c_int, ctypes.c_void_p
_bind(user32, [
    ("DefWindowProcW", [wt.HWND, wt.UINT, WPARAM, LPARAM], LRESULT),
    ("CreateWindowExW", [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, _c_int, _c_int, _c_int, _c_int,
                         wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID], wt.HWND),
    ("RegisterClassExW", [ctypes.POINTER(WNDCLASSEXW)], wt.ATOM),
    ("GetDC", [wt.HWND], wt.HDC), ("ReleaseDC", [wt.HWND, wt.HDC], _c_int),
    ("UpdateLayeredWindow", [wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE), wt.HDC,
                             ctypes.POINTER(POINT), wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD], wt.BOOL),
    ("SetWindowPos", [wt.HWND, wt.HWND, _c_int, _c_int, _c_int, _c_int, wt.UINT], wt.BOOL),
    ("LoadCursorW", [wt.HINSTANCE, wt.LPCWSTR], wt.HANDLE),
    ("LoadImageW", [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, _c_int, _c_int, wt.UINT], wt.HANDLE),
    ("DestroyIcon", [wt.HICON], wt.BOOL),
    ("GetCursorPos", [ctypes.POINTER(POINT)], wt.BOOL),
    ("MonitorFromPoint", [POINT, wt.DWORD], wt.HMONITOR),
    ("GetMonitorInfoW", [wt.HMONITOR, ctypes.POINTER(MONITORINFO)], wt.BOOL),
    ("SetTimer", [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID], ctypes.c_size_t),
    ("KillTimer", [wt.HWND, ctypes.c_size_t], wt.BOOL),
    ("SetCapture", [wt.HWND], wt.HWND), ("ReleaseCapture", [], wt.BOOL),
    ("TrackMouseEvent", [ctypes.POINTER(TRACKMOUSEEVENT)], wt.BOOL),
    ("CreatePopupMenu", [], wt.HMENU),
    ("AppendMenuW", [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR], wt.BOOL),
    ("TrackPopupMenu", [wt.HMENU, wt.UINT, _c_int, _c_int, _c_int, wt.HWND, ctypes.POINTER(RECT)], wt.BOOL),
    ("DestroyMenu", [wt.HMENU], wt.BOOL), ("SetForegroundWindow", [wt.HWND], wt.BOOL),
    ("PostMessageW", [wt.HWND, wt.UINT, WPARAM, LPARAM], wt.BOOL),
    ("GetMessageW", [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT], wt.BOOL),
    ("TranslateMessage", [ctypes.POINTER(MSG)], wt.BOOL), ("DispatchMessageW", [ctypes.POINTER(MSG)], LRESULT),
    ("PostQuitMessage", [_c_int], None), ("DestroyWindow", [wt.HWND], wt.BOOL),
    ("GetWindow", [wt.HWND, wt.UINT], wt.HWND), ("GetClassNameW", [wt.HWND, wt.LPWSTR, _c_int], _c_int),
    ("GetSystemMetrics", [_c_int], _c_int),
    ("MessageBoxW", [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT], _c_int),
    ("GetForegroundWindow", [], wt.HWND),
    ("GetWindowThreadProcessId", [wt.HWND, ctypes.POINTER(wt.DWORD)], wt.DWORD),
    ("GetLastInputInfo", [ctypes.POINTER(LASTINPUTINFO)], wt.BOOL),
    ("FindWindowW", [wt.LPCWSTR, wt.LPCWSTR], wt.HWND),
])
_bind(gdi32, [
    ("CreateCompatibleDC", [wt.HDC], wt.HDC), ("DeleteDC", [wt.HDC], wt.BOOL),
    ("CreateDIBSection", [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT, ctypes.POINTER(_c_void_p), wt.HANDLE, wt.DWORD], wt.HBITMAP),
    ("SelectObject", [wt.HDC, wt.HGDIOBJ], wt.HGDIOBJ), ("DeleteObject", [wt.HGDIOBJ], wt.BOOL),
])
_bind(kernel32, [
    ("GetModuleHandleW", [wt.LPCWSTR], wt.HMODULE),
    ("CreateToolhelp32Snapshot", [wt.DWORD, wt.DWORD], wt.HANDLE),
    ("Process32FirstW", [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)], wt.BOOL),
    ("Process32NextW", [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)], wt.BOOL),
    ("OpenProcess", [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE),
    ("CloseHandle", [wt.HANDLE], wt.BOOL),
    ("GetProcessTimes", [wt.HANDLE, ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)], wt.BOOL),
    ("QueryFullProcessImageNameW", [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)], wt.BOOL),
    ("GetTickCount", [], wt.DWORD),
    ("GetTickCount64", [], ctypes.c_uint64),
])
_k32_err = ctypes.WinDLL("kernel32", use_last_error=True)
_bind(_k32_err, [
    ("CreateMutexW", [wt.LPVOID, wt.BOOL, wt.LPCWSTR], wt.HANDLE),
    ("OpenMutexW", [wt.DWORD, wt.BOOL, wt.LPCWSTR], wt.HANDLE),
    ("CloseHandle", [wt.HANDLE], wt.BOOL),
])
_bind(shell32, [("Shell_NotifyIconW", [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)], wt.BOOL)])

def enable_high_dpi() -> None:
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [_c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wt.BOOL
        if user32.SetProcessDpiAwarenessContext(_c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

def get_cursor_pos() -> Tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)

def show_confirm_dialog(title: str, message: str, hwnd: Optional[int] = None) -> bool:
    return int(user32.MessageBoxW(hwnd, message, title, MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND)) == IDYES

def acquire_single_instance_mutex(name: str = SINGLE_INSTANCE_MUTEX) -> Optional[int]:
    handle = _k32_err.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _k32_err.CloseHandle(handle)
        return None
    return int(handle)

def release_single_instance_mutex(handle: Optional[int]) -> None:
    if handle:
        _k32_err.CloseHandle(wt.HANDLE(handle))

def is_single_instance_running(name: str = SINGLE_INSTANCE_MUTEX, class_name: str = "GeminiChanDesktopPetWindow") -> bool:
    handle = _k32_err.OpenMutexW(SYNCHRONIZE, False, name)
    if handle:
        _k32_err.CloseHandle(handle)
        return True
    return bool(user32.FindWindowW(class_name, None))

def get_idle_seconds() -> float:
    lii = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO), dwTime=0)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    now = int(kernel32.GetTickCount()) & 0xFFFFFFFF
    return ((now - int(lii.dwTime)) & 0xFFFFFFFF) / 1000.0

def _query_process_path(pid: int) -> str:
    if pid <= 0:
        return ""
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not hproc:
        return ""
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return buf.value.lower()
        return ""
    finally:
        kernel32.CloseHandle(hproc)

def get_foreground_process_info() -> Tuple[int, str, str]:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", ""
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    p = int(pid.value)
    path = _query_process_path(p)
    return p, os.path.basename(path) if path else "", path

def sample_matching_processes(exe_names: Tuple[str, ...], path_hints: Tuple[str, ...] = ()) -> Dict[int, Tuple[str, float]]:
    wanted = {n.lower() for n in exe_names if n}
    hints = tuple(h.lower() for h in path_hints if h)
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return {}
    out: Dict[int, Tuple[str, float]] = {}
    pe = PROCESSENTRY32W()
    pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    try:
        ok = kernel32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            exe = pe.szExeFile.lower()
            pid = int(pe.th32ProcessID)
            matched = exe in wanted
            if not matched and exe == "codex.exe" and hints and pid > 0:
                path = _query_process_path(pid)
                matched = bool(path) and any(h in path for h in hints)
            if matched and pid > 0:
                cpu_sec = 0.0
                hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if hproc:
                    try:
                        c_ft, e_ft, k_ft, u_ft = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                        if kernel32.GetProcessTimes(hproc, ctypes.byref(c_ft), ctypes.byref(e_ft), ctypes.byref(k_ft), ctypes.byref(u_ft)):
                            k = (int(k_ft.dwHighDateTime) << 32) | int(k_ft.dwLowDateTime)
                            u = (int(u_ft.dwHighDateTime) << 32) | int(u_ft.dwLowDateTime)
                            cpu_sec = (k + u) * 1e-7
                    finally:
                        kernel32.CloseHandle(hproc)
                out[pid] = (exe, cpu_sec)
            ok = kernel32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        kernel32.CloseHandle(snap)
    return out

def get_monitor_work_and_full(x: int, y: int) -> Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]:
    hmon = user32.MonitorFromPoint(POINT(int(x), int(y)), 2)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
        w, m = info.rcWork, info.rcMonitor
        return (int(w.left), int(w.top), int(w.right), int(w.bottom)), (int(m.left), int(m.top), int(m.right), int(m.bottom))
    sw, sh = int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    return (0, 0, sw, sh - 48), (0, 0, sw, sh)

def rgba_image_to_premultiplied_bgra(img: Image.Image) -> bytes:
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    r, g, b, a = img.split()
    return Image.merge("RGBA", (ImageChops.multiply(r, a), ImageChops.multiply(g, a), ImageChops.multiply(b, a), a)).tobytes("raw", "BGRA")

class LayeredPetWindow:
    CLASS_NAME = "GeminiChanDesktopPetWindow"
    TIMER_ID = 1
    _INSTANCES: Dict[int, "LayeredPetWindow"] = {}
    _CLASS_REGISTERED = False
    _CLASS_WNDPROC = None

    @classmethod
    def _dispatch_wndproc(cls, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        try:
            inst = cls._INSTANCES.get(int(hwnd))
            if inst is not None:
                return inst._wndproc(hwnd, msg, wparam, lparam)
        except Exception:
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def __init__(self, width: int, height: int, fps: int = 30, icon_path: Optional[str] = None,
                 tooltip: str = "Gemini娘 桌面宠物", is_primary: bool = True,
                 add_tray: bool = True, start_timer: bool = True) -> None:
        self.width, self.height, self.fps = width, height, fps
        self.x, self.y, self.topmost, self.is_primary = 200, 200, True, is_primary
        self._closed = self._timer_started = self._tracking_leave = self._tray_added = self._menu_open = False
        self._hicon: Optional[int] = None
        self.on_tick = self.on_mouse_down = self.on_mouse_up = self.on_mouse_move = None
        self.on_mouse_leave = self.on_double_click = self.on_context_menu = self.on_tray_left_click = None

        hinst = kernel32.GetModuleHandleW(None)
        if icon_path and os.path.exists(icon_path):
            self._hicon = user32.LoadImageW(None, icon_path, 1, 0, 0, 0x0010 | 0x0040)

        if not LayeredPetWindow._CLASS_REGISTERED:
            LayeredPetWindow._CLASS_WNDPROC = WNDPROC(LayeredPetWindow._dispatch_wndproc)
            wc = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), style=0x000B, lpfnWndProc=LayeredPetWindow._CLASS_WNDPROC,
                             hInstance=hinst, hIcon=self._hicon or 0, hIconSm=self._hicon or 0,
                             hCursor=user32.LoadCursorW(None, ctypes.cast(32512, wt.LPCWSTR)), lpszClassName=self.CLASS_NAME)
            user32.RegisterClassExW(ctypes.byref(wc))
            LayeredPetWindow._CLASS_REGISTERED = True

        self.hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            self.CLASS_NAME, tooltip, WS_POPUP | WS_VISIBLE,
            self.x, self.y, width, height, None, None, hinst, None,
        )
        if not self.hwnd:
            raise RuntimeError("Failed to create Win32 layered window")
        LayeredPetWindow._INSTANCES[int(self.hwnd)] = self

        self._screen_dc = user32.GetDC(None)
        self._mem_dc = gdi32.CreateCompatibleDC(self._screen_dc)
        self._dib_bitmap = self._old_bitmap = None
        self._dib_bits, self._dib_size = _c_void_p(), (0, 0)
        self._ensure_dib(width, height)

        if add_tray:
            nid = NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=self.hwnd, uID=1,
                                  uFlags=0x5 | (0x2 if self._hicon else 0), uCallbackMessage=WM_TRAYICON,
                                  hIcon=self._hicon or 0, szTip=tooltip[:127])
            self._tray_added = bool(shell32.Shell_NotifyIconW(0, ctypes.byref(nid)))
        if start_timer:
            user32.SetTimer(self.hwnd, self.TIMER_ID, max(10, int(round(1000 / max(1, fps)))), None)
            self._timer_started = True

    def _ensure_dib(self, w: int, h: int) -> None:
        if self._dib_size == (w, h) and self._dib_bitmap:
            return
        if self._old_bitmap:
            gdi32.SelectObject(self._mem_dc, self._old_bitmap)
        if self._dib_bitmap:
            gdi32.DeleteObject(self._dib_bitmap)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth, bmi.bmiHeader.biHeight = w, -h
        bmi.bmiHeader.biPlanes, bmi.bmiHeader.biBitCount = 1, 32
        bits = _c_void_p()
        hbmp = gdi32.CreateDIBSection(self._mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not hbmp:
            raise RuntimeError("CreateDIBSection failed")
        self._dib_bitmap, self._dib_bits, self._dib_size = hbmp, bits, (w, h)
        self._old_bitmap = gdi32.SelectObject(self._mem_dc, hbmp)

    def set_topmost(self, topmost: bool) -> None:
        self.topmost = topmost
        if not self._closed and self.hwnd:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST if topmost else HWND_NOTOPMOST,
                                0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def ensure_above_taskbar(self) -> None:
        if not self.topmost or self._menu_open or self._closed or not self.hwnd:
            return
        buf = ctypes.create_unicode_buffer(64)
        cur = user32.GetWindow(self.hwnd, 3)
        for _ in range(40):
            if not cur:
                return
            if user32.GetClassNameW(cur, buf, 64) > 0 and buf.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                return
            cur = user32.GetWindow(cur, 3)

    def render_frame(self, img: Image.Image, x: int, y: int, alpha: int = 255) -> None:
        if self._closed or not self.hwnd:
            return
        w, h = img.size
        self.width, self.height, self.x, self.y = w, h, int(x), int(y)
        self._ensure_dib(w, h)
        bgra = rgba_image_to_premultiplied_bgra(img)
        ctypes.memmove(self._dib_bits, bgra, len(bgra))
        blend = BLENDFUNCTION(0, 0, max(0, min(255, int(alpha))), 1)
        user32.UpdateLayeredWindow(self.hwnd, self._screen_dc, ctypes.byref(POINT(self.x, self.y)),
                                   ctypes.byref(SIZE(w, h)), self._mem_dc, ctypes.byref(POINT(0, 0)),
                                   0, ctypes.byref(blend), 2)

    def show_info_dialog(self, title: str, message: str) -> None:
        user32.MessageBoxW(self.hwnd, message, title, MB_ICONINFORMATION | MB_TOPMOST)

    def show_popup_menu(self, items: list, screen_x: int, screen_y: int) -> int:
        hmenu, submenus = user32.CreatePopupMenu(), []

        def populate(menu, entries):
            for e in entries:
                if e is None:
                    user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                elif e[0] == "info":
                    user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, e[1])
                elif e[0] == "submenu":
                    sub = user32.CreatePopupMenu()
                    submenus.append(sub)
                    populate(sub, e[2])
                    user32.AppendMenuW(menu, MF_POPUP, sub, e[1])
                else:
                    user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if e[2] else 0), e[0], e[1])

        populate(hmenu, items)
        self._menu_open = True
        try:
            user32.SetForegroundWindow(self.hwnd)
            cmd = user32.TrackPopupMenu(hmenu, TPM_FLAGS, int(screen_x), int(screen_y), 0, self.hwnd, None)
            user32.PostMessageW(self.hwnd, 0, 0, 0)
        finally:
            self._menu_open = False
        for sub in submenus:
            user32.DestroyMenu(sub)
        user32.DestroyMenu(hmenu)
        return int(cmd)

    def capture_mouse(self) -> None:
        user32.SetCapture(self.hwnd)

    def release_mouse(self) -> None:
        user32.ReleaseCapture()

    def close(self) -> None:
        if not self._closed and self.hwnd:
            user32.DestroyWindow(self.hwnd)

    def run_loop(self) -> None:
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_TIMER and wparam == self.TIMER_ID:
            if self.on_tick:
                self.on_tick()
            return 0
        if msg == WM_LBUTTONDOWN or msg == WM_LBUTTONUP or msg == WM_LBUTTONDBLCLK:
            if (cb := {WM_LBUTTONDOWN: self.on_mouse_down, WM_LBUTTONUP: self.on_mouse_up, WM_LBUTTONDBLCLK: self.on_double_click}[msg]):
                cb(ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value)
            return 0
        if msg == WM_MOUSEMOVE:
            if not self._tracking_leave:
                user32.TrackMouseEvent(ctypes.byref(TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 2, hwnd, 0)))
                self._tracking_leave = True
            if self.on_mouse_move: self.on_mouse_move(ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value)
            return 0
        if msg == WM_MOUSELEAVE:
            self._tracking_leave = False
            if self.on_mouse_leave: self.on_mouse_leave()
            return 0
        if msg == WM_RBUTTONUP and self.on_context_menu: self.on_context_menu(*get_cursor_pos()); return 0
        if msg == WM_TRAYICON:
            evt = lparam & 0xFFFF
            if evt == WM_RBUTTONUP and self.on_context_menu:
                self.on_context_menu(*get_cursor_pos())
            elif evt in (WM_LBUTTONUP, WM_LBUTTONDBLCLK) and self.on_tray_left_click:
                self.on_tray_left_click()
            return 0
        if msg == WM_DESTROY:
            self._closed = True
            LayeredPetWindow._INSTANCES.pop(int(hwnd), None)
            if self._timer_started:
                user32.KillTimer(hwnd, self.TIMER_ID)
                self._timer_started = False
            if self._tray_added:
                shell32.Shell_NotifyIconW(2, ctypes.byref(NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=hwnd, uID=1)))
                self._tray_added = False
            if self._old_bitmap:
                gdi32.SelectObject(self._mem_dc, self._old_bitmap)
            if self._dib_bitmap:
                gdi32.DeleteObject(self._dib_bitmap)
            if self._mem_dc:
                gdi32.DeleteDC(self._mem_dc)
            if self._screen_dc:
                user32.ReleaseDC(None, self._screen_dc)
            if self._hicon:
                user32.DestroyIcon(self._hicon)
            self._old_bitmap = self._dib_bitmap = self._mem_dc = self._screen_dc = self._hicon = self.hwnd = None
            if self.is_primary:
                user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
