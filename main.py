#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════╗
║         Gesture Volume & Brightness Controller           ║
║                                                          ║
║  • Move your hand INSIDE the centre target box.          ║
║  • Pinch (thumb + index) to ENGAGE.                      ║
║  • While engaged, the hand position inside the box       ║
║    controls volume (X) and brightness (Y).               ║
║  • Release the pinch to COMMIT the new value.            ║
║  Press Q / Esc to quit.                                  ║
╚══════════════════════════════════════════════════════════╝
"""

import cv2
import math
import os
import platform
import shutil
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MPL_CACHE_DIR = os.path.join(BASE_DIR, ".cache", "matplotlib")
os.makedirs(MPL_CACHE_DIR, exist_ok=True)
os.environ.setdefault("MPLCONFIGDIR", MPL_CACHE_DIR)
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import mediapipe as mp
from mediapipe.framework.formats import landmark_pb2

# ── Platform detection ─────────────────────────────────────────────────────────
OS = platform.system()   # 'Windows' | 'Darwin' | 'Linux'

# ── MediaPipe ──────────────────────────────────────────────────────────────────
mp_hands = mp.solutions.hands
mp_draw  = mp.solutions.drawing_utils
mp_style = mp.solutions.drawing_styles

# ── Tunables ───────────────────────────────────────────────────────────────────
# Camera
CAM_WIDTH       = 640
CAM_HEIGHT      = 480
CAM_FPS         = 30
PROC_WIDTH      = 320           # downscale for mediapipe (big speed-up)
PROC_HEIGHT     = 240

# Hand detection
MIN_DETECT_CONF = 0.60
MIN_TRACK_CONF  = 0.50

# Smoothing
EMA_ALPHA       = 0.35          # higher = snappier / more real-time
EMA_ALPHA_PINCH = 0.55

# Control-area (small box in the centre of the frame, normalised coords)
ACTIVE_BOX_X1   = 0.35
ACTIVE_BOX_Y1   = 0.30
ACTIVE_BOX_X2   = 0.65
ACTIVE_BOX_Y2   = 0.70

# Pinch thresholds (normalised distance between thumb tip & index tip)
PINCH_ENGAGE    = 0.055         # tighter than this = engaged
PINCH_RELEASE   = 0.085         # looser than this = released (hysteresis)
PINCH_HOLD_SEC  = 0.20          # must be pinched this long to engage

# System control throttling
CONTROL_INTERVAL_SEC = 0.06
CONTROL_DEADBAND_PCT = 0.5

DRAW_LANDMARKS  = True

# ── Colour palette (BGR) ───────────────────────────────────────────────────────
C_ACCENT  = (140, 255,  90)   # spring green
C_VOLUME  = ( 80, 210,   0)
C_BRIGHT  = (255, 200,   0)
C_WARN    = ( 90,  90, 255)
C_TEXT    = (245, 245, 255)
C_DIM     = (170, 170, 180)
C_BG      = ( 18,  18,  35)
C_PANEL   = ( 28,  28,  52)
C_PINCH   = ( 90, 220, 255)
C_BOX     = ( 60, 200, 220)
C_BOX_OK  = ( 80, 255, 160)


# ══════════════════════════════════════════════════════════════════════════════
#  VOLUME CONTROLLER  (cross-platform)
# ══════════════════════════════════════════════════════════════════════════════

class VolumeController:
    """Cross-platform system-volume controller."""

    def __init__(self):
        self.backend: str = "unavailable"
        self._win_iface   = None
        self._vol_min     = 0.0
        self._vol_max     = 1.0
        self._last_set_pct = None
        self._last_set_t   = 0.0
        self._setup()

    def _setup(self):
        if OS == "Windows":
            self._setup_windows()
        elif OS == "Linux":
            self._setup_linux()
        elif OS == "Darwin":
            self.backend = "macos"
            print("[✓] Volume  → macOS (osascript)")

    def _setup_windows(self):
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices        = AudioUtilities.GetSpeakers()
            iface          = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._win_iface = cast(iface, POINTER(IAudioEndpointVolume))
            vr = self._win_iface.GetVolumeRange()
            self._vol_min, self._vol_max = vr[0], vr[1]
            self.backend   = "windows"
            print("[✓] Volume  → Windows (pycaw)")
        except Exception as e:
            print(f"[!] Volume  Windows init failed: {e}")
            self.backend = "unavailable"

    def _setup_linux(self):
        for cmd, tag in [
            (["amixer", "-D", "pulse", "sget", "Master"], "linux_pulse"),
            (["amixer", "sget", "Master"],                "linux_alsa"),
        ]:
            try:
                subprocess.run(cmd, capture_output=True, check=True)
                self.backend = tag
                print(f"[✓] Volume  → Linux ({tag})")
                return
            except Exception:
                continue
        print("[!] Volume  no backend found on Linux")

    def set(self, pct: float):
        pct = max(0.0, min(100.0, pct))
        now = time.perf_counter()
        if (self._last_set_pct is not None
                and abs(pct - self._last_set_pct) < CONTROL_DEADBAND_PCT
                and now - self._last_set_t < CONTROL_INTERVAL_SEC):
            return
        try:
            if self.backend == "windows" and self._win_iface:
                db = self._vol_min + (self._vol_max - self._vol_min) * (pct / 100.0)
                self._win_iface.SetMasterVolumeLevel(db, None)
            elif self.backend == "linux_pulse":
                subprocess.run(["amixer", "-D", "pulse", "sset", "Master",
                                f"{int(pct)}%"], capture_output=True)
            elif self.backend == "linux_alsa":
                subprocess.run(["amixer", "sset", "Master", f"{int(pct)}%"],
                               capture_output=True)
            elif self.backend == "macos":
                subprocess.run(["osascript", "-e",
                                f"set volume output volume {int(pct)}"],
                               capture_output=True)
            self._last_set_pct = pct
            self._last_set_t   = now
        except Exception:
            pass

    def get(self) -> float:
        try:
            if self.backend == "windows" and self._win_iface:
                return self._win_iface.GetMasterVolumeLevelScalar() * 100.0
            elif self.backend in ("linux_pulse", "linux_alsa"):
                cmd = (["amixer", "-D", "pulse", "sget", "Master"]
                       if self.backend == "linux_pulse"
                       else ["amixer", "sget", "Master"])
                out = subprocess.run(cmd, capture_output=True, text=True).stdout
                return self._parse_pct(out)
            elif self.backend == "macos":
                out = subprocess.run(
                    ["osascript", "-e", "output volume of (get volume settings)"],
                    capture_output=True, text=True
                ).stdout
                return float(out.strip())
        except Exception:
            pass
        return 50.0

    @staticmethod
    def _parse_pct(text: str) -> float:
        import re
        m = re.search(r'\[(\d+)%\]', text)
        return float(m.group(1)) if m else 50.0


# ══════════════════════════════════════════════════════════════════════════════
#  BRIGHTNESS CONTROLLER  (cross-platform)
# ══════════════════════════════════════════════════════════════════════════════

class BrightnessController:
    """Cross-platform screen-brightness controller."""

    def __init__(self):
        self.backend: str = "unavailable"
        self._sbc           = None
        self._xrandr_output = ""
        self._display_id    = None
        self._display_services = None
        self._brightness_cmd = ""
        self._last_set_pct  = None
        self._last_set_t    = 0.0
        self._setup()

    def _setup(self):
        if OS == "Darwin" and self._setup_macos_native():
            return
        if OS == "Darwin" and self._setup_macos_cli():
            return
        if OS == "Darwin":
            self.backend = "macos_keys"
            self._last_set_pct = 75.0
            print("[✓] Brightness → macOS brightness keys (needs Accessibility permission)")
            return

        try:
            import screen_brightness_control as sbc
            sbc.get_brightness()
            self._sbc    = sbc
            self.backend = "sbc"
            print("[✓] Brightness → screen-brightness-control")
            return
        except Exception as e:
            print(f"[!] Brightness sbc: {e}")

        if OS == "Linux":
            try:
                out = subprocess.run(["xrandr", "--listmonitors"],
                                     capture_output=True, text=True, check=True).stdout
                for line in out.splitlines():
                    if '+' in line:
                        self._xrandr_output = line.split()[-1]
                        break
                if self._xrandr_output:
                    self.backend = "xrandr"
                    print(f"[✓] Brightness → xrandr ({self._xrandr_output})")
                    return
            except Exception:
                pass

        print("[!] Brightness no backend – values shown on-screen only")

    def _setup_macos_native(self):
        try:
            import ctypes
            import ctypes.util

            core_graphics_path = ctypes.util.find_library("CoreGraphics")
            if not core_graphics_path:
                return False

            core_graphics = ctypes.CDLL(core_graphics_path)
            display_services = ctypes.CDLL(
                "/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices"
            )

            core_graphics.CGMainDisplayID.restype = ctypes.c_uint32
            display_id = core_graphics.CGMainDisplayID()

            display_services.DisplayServicesSetBrightness.argtypes = [
                ctypes.c_uint32,
                ctypes.c_float,
            ]
            display_services.DisplayServicesSetBrightness.restype = ctypes.c_int
            display_services.DisplayServicesGetBrightness.argtypes = [
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_float),
            ]
            display_services.DisplayServicesGetBrightness.restype = ctypes.c_int

            current = ctypes.c_float()
            status = display_services.DisplayServicesGetBrightness(
                display_id,
                ctypes.byref(current),
            )
            if status != 0:
                return False

            self._display_id = display_id
            self._display_services = display_services
            self.backend = "macos_native"
            print("[✓] Brightness → macOS native display API")
            return True
        except Exception as e:
            print(f"[!] Brightness macOS native: {e}")
            return False

    def _setup_macos_cli(self):
        cmd = shutil.which("brightness")
        if not cmd:
            return False
        try:
            out = subprocess.run([cmd, "-l"], capture_output=True, text=True, check=True).stdout
            if "display" not in out.lower():
                return False
            self._brightness_cmd = cmd
            self.backend = "macos_brightness_cli"
            print("[✓] Brightness → macOS brightness CLI")
            return True
        except Exception:
            return False

    def set(self, pct: float):
        pct = max(5.0, min(100.0, pct))
        now = time.perf_counter()
        if (self._last_set_pct is not None
                and abs(pct - self._last_set_pct) < CONTROL_DEADBAND_PCT
                and now - self._last_set_t < CONTROL_INTERVAL_SEC):
            return
        try:
            if self.backend == "macos_native":
                self._display_services.DisplayServicesSetBrightness(
                    self._display_id,
                    pct / 100.0,
                )
            elif self.backend == "macos_brightness_cli":
                subprocess.run(
                    [self._brightness_cmd, f"{pct / 100.0:.3f}"],
                    capture_output=True,
                )
            elif self.backend == "macos_keys":
                previous = self._last_set_pct if self._last_set_pct is not None else 75.0
                if abs(pct - previous) < 6.25:
                    return
                key_code = "144" if pct > previous else "145"
                subprocess.run(
                    ["osascript", "-e",
                     f'tell application "System Events" to key code {key_code}'],
                    capture_output=True,
                )
            elif self.backend == "sbc":
                self._sbc.set_brightness(int(pct))
            elif self.backend == "xrandr":
                val = pct / 100.0
                subprocess.run(
                    ["xrandr", "--output", self._xrandr_output,
                     "--brightness", f"{val:.3f}"],
                    capture_output=True
                )
            self._last_set_pct = pct
            self._last_set_t   = now
        except Exception:
            pass

    def get(self) -> float:
        try:
            if self.backend == "macos_native":
                import ctypes
                current = ctypes.c_float()
                status = self._display_services.DisplayServicesGetBrightness(
                    self._display_id,
                    ctypes.byref(current),
                )
                if status == 0:
                    return float(current.value * 100.0)
            elif self.backend == "macos_brightness_cli":
                out = subprocess.run(
                    [self._brightness_cmd, "-l"],
                    capture_output=True,
                    text=True,
                ).stdout
                for line in out.splitlines():
                    if "brightness" in line.lower():
                        return float(line.rsplit(maxsplit=1)[-1]) * 100.0
            elif self.backend == "macos_keys" and self._last_set_pct is not None:
                return self._last_set_pct
            elif self.backend == "sbc":
                b = self._sbc.get_brightness()
                return float(b[0]) if isinstance(b, (list, tuple)) else float(b)
        except Exception:
            pass
        return 75.0


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITIES
# ══════════════════════════════════════════════════════════════════════════════

def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _rounded_rect(img, pt1, pt2, color, radius=10, thickness=-1, alpha=1.0):
    """Draw a filled rounded rectangle (optionally translucent over an overlay)."""
    overlay = img
    if alpha < 1.0:
        overlay = img.copy()
    x1, y1 = pt1
    x2, y2 = pt2
    cv2.rectangle(overlay, (x1 + radius, y1), (x2 - radius, y2), color, thickness)
    cv2.rectangle(overlay, (x1, y1 + radius), (x2, y2 - radius), color, thickness)
    for cx, cy in [(x1 + radius, y1 + radius), (x2 - radius, y1 + radius),
                   (x1 + radius, y2 - radius), (x2 - radius, y2 - radius)]:
        cv2.circle(overlay, (cx, cy), radius, color, thickness)
    if alpha < 1.0:
        cv2.addWeighted(overlay, alpha, img, 1 - alpha, 0, img)


def _text(img, s, org, scale=0.5, color=C_TEXT, thick=1,
          font=cv2.FONT_HERSHEY_SIMPLEX):
    cv2.putText(img, s, org, font, scale, color, thick, cv2.LINE_AA)


# ══════════════════════════════════════════════════════════════════════════════
#  HUD  (modernised UI)
# ══════════════════════════════════════════════════════════════════════════════

class HUD:
    def __init__(self):
        self.mode = "IDLE"   # IDLE | HOVER | ENGAGED | COMMIT

    # ---- top bar ------------------------------------------------------------
    def draw_top_bar(self, frame, fps, hand_ok, engaged, commit_flash):
        h, w = frame.shape[:2]
        _rounded_rect(frame, (0, 0), (w, 56), C_BG, radius=0, alpha=0.78)

        _text(frame, "GESTURE  CONTROLLER",
              (20, 36), scale=0.78, color=C_ACCENT,
              thick=2, font=cv2.FONT_HERSHEY_DUPLEX)

        # status pill
        if engaged:
            label, col = "ENGAGED", C_PINCH
        elif hand_ok:
            label, col = "HOVER", C_ACCENT
        else:
            label, col = "NO HAND", C_DIM
        cv2.circle(frame, (w - 168, 30), 6, col, -1)
        _text(frame, label, (w - 156, 35), scale=0.50, color=col, thick=1)

        # FPS
        fps_col = (60, 230, 60) if fps >= 25 else (C_WARN if fps >= 15 else (60, 60, 220))
        _text(frame, f"{fps:4.0f} FPS", (w - 96, 35),
              scale=0.46, color=fps_col, thick=1)

        if commit_flash > 0:
            alpha = min(1.0, commit_flash)
            overlay = frame.copy()
            cv2.rectangle(overlay, (0, 56), (w, 80), C_PINCH, -1)
            cv2.addWeighted(overlay, 0.35 * alpha, frame, 1 - 0.35 * alpha, 0, frame)
            _text(frame, "VALUE COMMITTED", (w // 2 - 110, 74),
                  scale=0.55, color=C_PINCH, thick=2)

    # ---- side panel (volume + brightness bars) ------------------------------
    def draw_side_panel(self, frame, vol, bright):
        h, w = frame.shape[:2]
        panel_w = 230
        px = w - panel_w - 16
        py = 72
        ph = h - py - 70

        _rounded_rect(frame, (px, py), (px + panel_w, py + ph),
                      C_PANEL, radius=14, alpha=0.65)

        _text(frame, "SYSTEM", (px + 14, py + 24),
              scale=0.55, color=C_DIM, thick=1)

        # --- volume bar ---
        vy = py + 44
        bar_h = 30
        bar_x = px + 14
        bar_w = panel_w - 28
        self._bar_h(frame, bar_x, vy, bar_w, bar_h, vol, "VOL", C_VOLUME)

        # --- brightness bar ---
        by = vy + bar_h + 28
        self._bar_h(frame, bar_x, by, bar_w, bar_h, bright, "BRT", C_BRIGHT)

        # --- target preview ---
        ty = by + bar_h + 24
        _text(frame, "TARGET", (px + 14, ty),
              scale=0.45, color=C_DIM, thick=1)
        _text(frame,
              f"V  {vol:5.1f}%    B  {bright:5.1f}%",
              (px + 14, ty + 22),
              scale=0.55, color=C_TEXT, thick=1)

    def _bar_h(self, frame, x, y, w, h, pct, label, color):
        # background
        _rounded_rect(frame, (x, y), (x + w, y + h),
                      (40, 40, 60), radius=h // 2, alpha=0.85)
        # fill
        fill = max(0, min(w, int(w * pct / 100.0)))
        if fill > h + 2:
            col = color if pct > 4 else C_WARN
            _rounded_rect(frame, (x, y), (x + fill, y + h),
                          col, radius=h // 2)
            # gloss
            _rounded_rect(frame, (x, y + 3), (x + fill, y + h // 2),
                          (255, 255, 255), radius=h // 2, alpha=0.10)
        # label
        _text(frame, label, (x + 6, y + h - 8),
              scale=0.46, color=C_DIM, thick=1)
        _text(frame, f"{pct:5.1f}%", (x + w - 64, y + h - 8),
              scale=0.48, color=C_TEXT, thick=1)

    # ---- active control box --------------------------------------------------
    def draw_active_box(self, frame, in_box, engaged, hover_x, hover_y):
        h, w = frame.shape[:2]
        x1 = int(ACTIVE_BOX_X1 * w)
        y1 = int(ACTIVE_BOX_Y1 * h)
        x2 = int(ACTIVE_BOX_X2 * w)
        y2 = int(ACTIVE_BOX_Y2 * h)
        col = C_BOX_OK if (in_box and engaged) else (C_BOX if in_box else (90, 90, 110))

        # translucent fill
        _rounded_rect(frame, (x1, y1), (x2, y2), col, radius=14, alpha=0.10)
        # border
        thickness = 2 if engaged else 1
        cv2.rectangle(frame, (x1, y1), (x2, y2), col, thickness, cv2.LINE_AA)
        # corner ticks
        tick = 18
        for (cx, cy, dx, dy) in [
            (x1, y1,  1,  1), (x2, y1, -1,  1),
            (x1, y2,  1, -1), (x2, y2, -1, -1),
        ]:
            cv2.line(frame, (cx, cy), (cx + dx * tick, cy), col, 3, cv2.LINE_AA)
            cv2.line(frame, (cx, cy), (cx, cy + dy * tick), col, 3, cv2.LINE_AA)

        # label
        if engaged:
            txt, tcol = "ENGAGED — control is live", C_PINCH
        elif in_box:
            txt, tcol = "PINCH to engage", C_ACCENT
        else:
            txt, tcol = "Move hand into the box", C_DIM
        (tw, _), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
        _text(frame, txt, (x1 + (x2 - x1) // 2 - tw // 2, y1 - 10),
              scale=0.55, color=tcol, thick=1)

        # if hand is hovering in box, draw a small crosshair inside
        if in_box and 0 <= hover_x <= 1 and 0 <= hover_y <= 1:
            hx = int(hover_x * w)
            hy = int(hover_y * h)
            cv2.circle(frame, (hx, hy), 6, C_ACCENT, 1)
            cv2.line(frame, (hx - 10, hy), (hx + 10, hy), C_ACCENT, 1)
            cv2.line(frame, (hx, hy - 10), (hx, hy + 10), C_ACCENT, 1)

        return (x1, y1, x2, y2)

    # ---- bottom instruction strip -------------------------------------------
    def draw_bottom_strip(self, frame, pinch_d, pinching, hold_pct):
        h, w = frame.shape[:2]
        y0 = h - 46
        _rounded_rect(frame, (12, y0), (w - 12, h - 8),
                      C_PANEL, radius=12, alpha=0.65)

        _text(frame,
              "Hand in box  •  Pinch to engage  •  Release to commit  •  Q to quit",
              (26, y0 + 22),
              scale=0.46, color=C_DIM, thick=1)

        # pinch meter
        m_x = w - 230
        m_y = y0 + 12
        m_w = 200
        m_h = 14
        _rounded_rect(frame, (m_x, m_y), (m_x + m_w, m_y + m_h),
                      (40, 40, 60), radius=7, alpha=0.85)
        if pinching:
            fw = int(m_w * clamp(hold_pct, 0.0, 1.0))
            _rounded_rect(frame, (m_x, m_y), (m_x + fw, m_y + m_h),
                          C_PINCH, radius=7)
        else:
            closeness = clamp(1.0 - (pinch_d / max(PINCH_RELEASE, 1e-6)), 0.0, 1.0)
            fw = int(m_w * closeness)
            _rounded_rect(frame, (m_x, m_y), (m_x + fw, m_y + m_h),
                          C_ACCENT, radius=7)
        _text(frame, "PINCH", (m_x - 56, m_y + 11),
              scale=0.42, color=C_DIM, thick=1)


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN LOOP
# ══════════════════════════════════════════════════════════════════════════════

# wrist + thumb base + 4 MCPs (palm centre) and tips of thumb/index
PALM_LANDMARKS = [0, 1, 5, 9, 13, 17]
TIP_THUMB      = 4
TIP_INDEX      = 8


def main():
    print("\n" + "═" * 62)
    print("  Gesture Volume & Brightness Controller")
    print("═" * 62)

    vol_ctrl    = VolumeController()
    bright_ctrl = BrightnessController()

    cur_vol    = vol_ctrl.get()
    cur_bright = bright_ctrl.get()

    # EMA states
    sm_vol    = cur_vol
    sm_bright = cur_bright

    # Camera ------------------------------------------------------------
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[✗] Cannot open webcam. Exiting.")
        sys.exit(1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  CAM_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_HEIGHT)
    cap.set(cv2.CAP_PROP_FPS,          CAM_FPS)
    cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)

    # Try MJPG for higher FPS on many webcams
    try:
        cap.set(cv2.CAP_PROP_FOURCC,
                cv2.VideoWriter_fourcc(*"MJPG"))
    except Exception:
        pass

    hands = mp_hands.Hands(
        static_image_mode        = False,
        model_complexity         = 0,
        max_num_hands            = 1,
        min_detection_confidence = MIN_DETECT_CONF,
        min_tracking_confidence  = MIN_TRACK_CONF,
    )

    # state -------------------------------------------------------------
    prev_t       = time.perf_counter()
    fps          = float(CAM_FPS)
    palm_x = palm_y = 0.5
    hand_ok      = False
    pinch_dist   = 1.0
    pinching     = False
    pinch_start  = 0.0
    hold_t       = 0.0
    hold_pct     = 0.0
    last_commit  = 0.0
    commit_flash = 0.0

    # thumb/index positions in frame pixels
    tx = ty = ix = iy = 0
    in_box = False

    hud = HUD()
    print("[✓] Webcam open. Press Q to quit.\n")

    while True:
        ret, frame = cap.read()
        if not ret:
            print("[!] Frame read error – retrying…")
            time.sleep(0.01)
            continue

        frame = cv2.flip(frame, 1)
        h, w  = frame.shape[:2]

        # FPS ------------------------------------------------------------
        now = time.perf_counter()
        dt  = max(now - prev_t, 1e-6)
        fps = 0.90 * fps + 0.10 * (1.0 / dt)
        prev_t = now

        # commit flash decay
        commit_flash = max(0.0, commit_flash - dt * 3.0)

        # ── Hand detection on a downscaled frame (faster) ─────────────
        small = cv2.resize(frame, (PROC_WIDTH, PROC_HEIGHT),
                           interpolation=cv2.INTER_AREA)
        rgb   = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        result = hands.process(rgb)
        rgb.flags.writeable = True

        hand_ok = result.multi_hand_landmarks is not None
        if hand_ok:
            lm = result.multi_hand_landmarks[0]

            # scale factor from small to full
            sx = w / PROC_WIDTH
            sy = h / PROC_HEIGHT

            palm_x = sum(lm.landmark[i].x for i in PALM_LANDMARKS) / len(PALM_LANDMARKS)
            palm_y = sum(lm.landmark[i].y for i in PALM_LANDMARKS) / len(PALM_LANDMARKS)

            # thumb/index positions in original frame pixels
            tx = lm.landmark[TIP_THUMB].x * w
            ty = lm.landmark[TIP_THUMB].y * h
            ix = lm.landmark[TIP_INDEX].x * w
            iy = lm.landmark[TIP_INDEX].y * h
            # pinch distance normalised by hand size (wrist→middle MCP)
            wrist = lm.landmark[0]
            midmcp = lm.landmark[9]
            hand_size = math.hypot(
                (wrist.x - midmcp.x) * w,
                (wrist.y - midmcp.y) * h,
            ) or 1.0
            pinch_dist = math.hypot(tx - ix, ty - iy) / hand_size

            # ── Is the palm inside the small active box? ───────────────
            in_box = (ACTIVE_BOX_X1 <= palm_x <= ACTIVE_BOX_X2
                      and ACTIVE_BOX_Y1 <= palm_y <= ACTIVE_BOX_Y2)

            # ── Pinch state machine with hysteresis ────────────────────
            if not pinching:
                if in_box and pinch_dist < PINCH_ENGAGE:
                    pinching    = True
                    pinch_start = now
            else:
                if pinch_dist > PINCH_RELEASE:
                    # released → COMMIT current targets
                    pinching = False
                    hold_t   = 0.0
                    cur_vol    = sm_vol
                    cur_bright = sm_bright
                    vol_ctrl.set(cur_vol)
                    bright_ctrl.set(cur_bright)
                    last_commit  = now
                    commit_flash = 1.0
                else:
                    hold_t   = now - pinch_start
                    hold_pct = clamp(hold_t / PINCH_HOLD_SEC, 0.0, 1.0)

            # ── Update targets only when engaged & inside the box ──────
            if pinching and in_box:
                # local coords inside the active box, remapped 0..1
                bx = (palm_x - ACTIVE_BOX_X1) / (ACTIVE_BOX_X2 - ACTIVE_BOX_X1)
                by = (palm_y - ACTIVE_BOX_Y1) / (ACTIVE_BOX_Y2 - ACTIVE_BOX_Y1)
                bx = clamp(bx, 0.0, 1.0)
                by = clamp(by, 0.0, 1.0)
                t_vol    = bx * 100.0
                t_bright = (1.0 - by) * 100.0
                # snappier smoothing while engaged
                sm_vol    = EMA_ALPHA_PINCH * t_vol    + (1 - EMA_ALPHA_PINCH) * sm_vol
                sm_bright = EMA_ALPHA_PINCH * t_bright + (1 - EMA_ALPHA_PINCH) * sm_bright
            else:
                # gentle drift back to current applied values (so bars
                # don't snap when disengaging)
                sm_vol    = EMA_ALPHA * cur_vol    + (1 - EMA_ALPHA) * sm_vol
                sm_bright = EMA_ALPHA * cur_bright + (1 - EMA_ALPHA) * sm_bright

            # ── Draw skeleton on full frame ────────────────────────────
            if DRAW_LANDMARKS:
                # scale landmarks back to full frame.
                # NB: `landmark` is a protobuf repeated field — it must be
                # populated with `.append()`, not by direct assignment.
                full_lm = landmark_pb2.NormalizedLandmarkList()
                for l in lm.landmark:
                    nl = landmark_pb2.NormalizedLandmark()
                    nl.x = l.x * sx
                    nl.y = l.y * sy
                    nl.z = l.z
                    full_lm.landmark.append(nl)
                style_lm  = mp_style.get_default_hand_landmarks_style()
                style_con = mp_style.get_default_hand_connections_style()
                mp_draw.draw_landmarks(
                    frame, full_lm, mp_hands.HAND_CONNECTIONS,
                    style_lm, style_con,
                )

            # ── Pinch line on frame ────────────────────────────────────
            pcol  = C_PINCH if pinching else C_DIM
            thick = 3 if pinching else 1
            cv2.line(frame, (int(tx), int(ty)), (int(ix), int(iy)),
                     pcol, thick, cv2.LINE_AA)
            cv2.circle(frame, (int(tx), int(ty)), 5, pcol, -1)
            cv2.circle(frame, (int(ix), int(iy)), 5, pcol, -1)

            # ── Engage progress arc around index tip ──────────────────
            if pinching:
                rad = 18
                cv2.ellipse(frame, (int(ix), int(iy)),
                            (rad, rad), -90, 0,
                            360 * hold_pct,
                            C_PINCH, 3, cv2.LINE_AA)
        else:
            in_box = False
            if pinching:
                pinching = False
                hold_t   = 0.0

        # ── HUD ────────────────────────────────────────────────────────
        hud.draw_active_box(frame, in_box, pinching, palm_x, palm_y)
        hud.draw_top_bar(frame, fps, hand_ok, pinching, commit_flash)
        hud.draw_side_panel(frame, sm_vol, sm_bright)
        hud.draw_bottom_strip(frame, pinch_dist, pinching, hold_pct)

        cv2.imshow("Gesture Controller", frame)

        key = cv2.waitKey(1) & 0xFF
        if key in (ord('q'), ord('Q'), 27):   # Q or Esc
            break

    cap.release()
    cv2.destroyAllWindows()
    hands.close()
    print("\n[✓] Gesture controller stopped. Goodbye!\n")


if __name__ == "__main__":
    main()
