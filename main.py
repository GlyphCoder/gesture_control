#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════╗
║         Gesture Volume & Brightness Controller           ║
║                                                          ║
║  ↔ Move Hand LEFT / RIGHT  →  Volume Control             ║
║  ↕ Move Hand UP   / DOWN   →  Brightness Control         ║
║  Press Q to quit                                         ║
╚══════════════════════════════════════════════════════════╝
"""

import cv2
import mediapipe as mp
import numpy as np
import platform
import subprocess
import sys
import time

# ── Platform detection ─────────────────────────────────────────────────────────
OS = platform.system()   # 'Windows' | 'Darwin' | 'Linux'

# ── MediaPipe ──────────────────────────────────────────────────────────────────
mp_hands = mp.solutions.hands
mp_draw  = mp.solutions.drawing_utils
mp_style = mp.solutions.drawing_styles

# ── Tunables ───────────────────────────────────────────────────────────────────
EMA_ALPHA       = 0.12   # smoothing factor (lower = smoother, but slower response)
MIN_DETECT_CONF = 0.75
MIN_TRACK_CONF  = 0.65

# ── Colour palette ─────────────────────────────────────────────────────────────
C_ACCENT  = (0,  255, 140)   # spring green
C_VOLUME  = (0,  210,  80)   # green
C_BRIGHT  = (0,  200, 255)   # cyan
C_WARN    = (0,   90, 255)   # orange-red
C_TEXT    = (255, 255, 255)
C_DIM     = (160, 160, 160)
C_BG      = ( 12,  12,  30)  # dark blue-black


# ══════════════════════════════════════════════════════════════════════════════
#  VOLUME CONTROLLER  (Windows / Linux / macOS)
# ══════════════════════════════════════════════════════════════════════════════

class VolumeController:
    """Cross-platform system-volume controller."""

    def __init__(self):
        self.backend: str = "unavailable"
        self._win_iface   = None
        self._vol_min     = 0.0
        self._vol_max     = 1.0
        self._setup()

    # ── Setup ──────────────────────────────────────────────────────────────────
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

    # ── Set ────────────────────────────────────────────────────────────────────
    def set(self, pct: float):
        pct = max(0.0, min(100.0, pct))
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
        except Exception:
            pass

    # ── Get ────────────────────────────────────────────────────────────────────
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
        self._setup()

    def _setup(self):
        # Primary: screen-brightness-control (works on all OS)
        try:
            import screen_brightness_control as sbc
            sbc.get_brightness()
            self._sbc   = sbc
            self.backend = "sbc"
            print("[✓] Brightness → screen-brightness-control")
            return
        except Exception as e:
            print(f"[!] Brightness sbc: {e}")

        # Fallback for Linux: xrandr gamma manipulation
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

    def set(self, pct: float):
        pct = max(5.0, min(100.0, pct))
        try:
            if self.backend == "sbc":
                self._sbc.set_brightness(int(pct))
            elif self.backend == "xrandr":
                val = pct / 100.0
                subprocess.run(
                    ["xrandr", "--output", self._xrandr_output,
                     "--brightness", f"{val:.3f}"],
                    capture_output=True
                )
        except Exception:
            pass

    def get(self) -> float:
        try:
            if self.backend == "sbc":
                b = self._sbc.get_brightness()
                return float(b[0]) if isinstance(b, (list, tuple)) else float(b)
        except Exception:
            pass
        return 75.0


# ══════════════════════════════════════════════════════════════════════════════
#  HUD DRAWING HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _rounded_rect(img, pt1, pt2, color, radius=10, thickness=-1):
    """Draw a filled rounded rectangle."""
    x1, y1 = pt1;  x2, y2 = pt2
    cv2.rectangle(img, (x1 + radius, y1), (x2 - radius, y2), color, thickness)
    cv2.rectangle(img, (x1, y1 + radius), (x2, y2 - radius), color, thickness)
    for cx, cy in [(x1+radius, y1+radius),(x2-radius, y1+radius),
                   (x1+radius, y2-radius),(x2-radius, y2-radius)]:
        cv2.circle(img, (cx, cy), radius, color, thickness)


def draw_horiz_bar(frame, x, y, w, h, pct, label, color):
    """Horizontal progress bar with label."""
    # Background pill
    _rounded_rect(frame, (x, y), (x+w, y+h), (35, 35, 50), radius=h//2)
    # Fill pill
    fill = max(0, int(w * pct / 100))
    if fill > h:
        _rounded_rect(frame, (x, y), (x+fill, y+h), color, radius=h//2)
    # Label
    cv2.putText(frame, f"{label}  {int(pct):3d}%",
                (x + 10, y + h - 7),
                cv2.FONT_HERSHEY_SIMPLEX, 0.50, C_TEXT, 1, cv2.LINE_AA)


def draw_vert_bar(frame, x, y, w, h, pct, label, color):
    """Vertical progress bar with label below."""
    _rounded_rect(frame, (x, y), (x+w, y+h), (35, 35, 50), radius=w//2)
    fill = max(0, int(h * pct / 100))
    if fill > w:
        _rounded_rect(frame, (x, y+h-fill), (x+w, y+h), color, radius=w//2)
    # Current value
    val_y = y + h - fill - 6 if fill < h - 20 else y + 6
    cv2.putText(frame, f"{int(pct)}",
                (x + 2, val_y),
                cv2.FONT_HERSHEY_SIMPLEX, 0.38, C_TEXT, 1, cv2.LINE_AA)
    cv2.putText(frame, label,
                (x - 2, y + h + 16),
                cv2.FONT_HERSHEY_SIMPLEX, 0.40, C_DIM, 1, cv2.LINE_AA)


def draw_hud(frame, vol, bright, fps, hand_ok, px, py):
    h, w = frame.shape[:2]

    # ── Top banner ─────────────────────────────────────────────────────────────
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w, 48), C_BG, -1)
    cv2.addWeighted(overlay, 0.70, frame, 0.30, 0, frame)

    cv2.putText(frame, "Gesture Controller",
                (14, 30), cv2.FONT_HERSHEY_DUPLEX, 0.72, C_ACCENT, 1, cv2.LINE_AA)

    # Hand-detected indicator
    dot_col = C_ACCENT if hand_ok else (60, 60, 90)
    label   = "HAND OK" if hand_ok else "NO HAND"
    cv2.circle(frame, (w - 120, 24), 7, dot_col, -1)
    cv2.putText(frame, label, (w - 108, 29),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, dot_col, 1, cv2.LINE_AA)

    # FPS
    fps_col = (0, 220, 0) if fps >= 20 else C_WARN
    cv2.putText(frame, f"{fps:.0f} fps",
                (w - 78, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.40, fps_col, 1, cv2.LINE_AA)

    # ── Hint bar ───────────────────────────────────────────────────────────────
    cv2.putText(frame,
                "LEFT / RIGHT : Volume       UP / DOWN : Brightness       Q : Quit",
                (14, h - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.38, C_DIM, 1, cv2.LINE_AA)

    # ── Volume bar (bottom) ────────────────────────────────────────────────────
    bx, by_v = 52, h - 52
    bw, bh   = w - 100, 30
    v_color  = C_VOLUME if vol > 15 else C_WARN
    draw_horiz_bar(frame, bx, by_v, bw, bh, vol, "VOL", v_color)
    # Speaker emoji substitute
    cv2.putText(frame, "VOL", (8, by_v + bh - 7),
                cv2.FONT_HERSHEY_SIMPLEX, 0.38, C_DIM, 1, cv2.LINE_AA)

    # ── Brightness bar (left, vertical) ────────────────────────────────────────
    vbx, vby = 8, 60
    vbw, vbh = 28, h - 130
    b_color  = C_BRIGHT if bright > 10 else C_WARN
    draw_vert_bar(frame, vbx, vby, vbw, vbh, bright, "BRT", b_color)

    # ── Palm crosshair ─────────────────────────────────────────────────────────
    if hand_ok:
        cx, cy = int(px * w), int(py * h)
        cv2.circle(frame, (cx, cy), 14, C_ACCENT, 2)
        cv2.line(frame, (cx - 22, cy), (cx + 22, cy), C_ACCENT, 1)
        cv2.line(frame, (cx, cy - 22), (cx, cy + 22), C_ACCENT, 1)
        # Tiny vol/bright readouts next to crosshair
        cv2.putText(frame, f"V:{int(vol)}%  B:{int(bright)}%",
                    (cx + 18, cy - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, C_ACCENT, 1, cv2.LINE_AA)

    return frame


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN LOOP
# ══════════════════════════════════════════════════════════════════════════════

PALM_LANDMARKS = [0, 1, 5, 9, 13, 17]  # wrist + MCP joints = palm centre


def main():
    print("\n" + "═" * 58)
    print("  Gesture Volume & Brightness Controller")
    print("═" * 58)

    vol_ctrl    = VolumeController()
    bright_ctrl = BrightnessController()

    cur_vol    = vol_ctrl.get()
    cur_bright = bright_ctrl.get()

    # EMA states
    sm_vol    = cur_vol
    sm_bright = cur_bright

    # Camera
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[✗] Cannot open webcam. Exiting.")
        sys.exit(1)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    cap.set(cv2.CAP_PROP_FPS,          30)

    hands = mp_hands.Hands(
        static_image_mode        = False,
        max_num_hands            = 1,
        min_detection_confidence = MIN_DETECT_CONF,
        min_tracking_confidence  = MIN_TRACK_CONF,
    )

    prev_t  = time.time()
    fps     = 30.0
    palm_x  = palm_y = 0.5
    hand_ok = False

    print("[✓] Webcam open. Press Q to quit.\n")

    while True:
        ret, frame = cap.read()
        if not ret:
            print("[!] Frame read error – retrying…")
            time.sleep(0.05)
            continue

        frame = cv2.flip(frame, 1)          # mirror so it feels natural

        # FPS (EMA)
        now    = time.time()
        fps    = 0.92 * fps + 0.08 * (1.0 / max(now - prev_t, 1e-6))
        prev_t = now

        # ── Hand detection ──────────────────────────────────────────────────────
        rgb    = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        result = hands.process(rgb)
        hand_ok = result.multi_hand_landmarks is not None

        if hand_ok:
            lm = result.multi_hand_landmarks[0]

            # Draw skeleton
            mp_draw.draw_landmarks(
                frame, lm, mp_hands.HAND_CONNECTIONS,
                mp_style.get_default_hand_landmarks_style(),
                mp_style.get_default_hand_connections_style(),
            )

            # Palm centre (average of base joints)
            xs = [lm.landmark[i].x for i in PALM_LANDMARKS]
            ys = [lm.landmark[i].y for i in PALM_LANDMARKS]
            palm_x = float(np.mean(xs))   # 0 = left edge, 1 = right edge (already mirrored)
            palm_y = float(np.mean(ys))   # 0 = top, 1 = bottom

            # Map position → control targets
            target_vol    = np.clip(palm_x * 100.0,        0.0, 100.0)
            target_bright = np.clip((1.0 - palm_y) * 100.0, 5.0, 100.0)

            # EMA smoothing
            sm_vol    = EMA_ALPHA * target_vol    + (1 - EMA_ALPHA) * sm_vol
            sm_bright = EMA_ALPHA * target_bright + (1 - EMA_ALPHA) * sm_bright

            # Apply to system
            vol_ctrl.set(sm_vol)
            bright_ctrl.set(sm_bright)

            cur_vol    = sm_vol
            cur_bright = sm_bright

        # ── HUD ─────────────────────────────────────────────────────────────────
        frame = draw_hud(frame, cur_vol, cur_bright, fps, hand_ok, palm_x, palm_y)

        cv2.imshow("Gesture Controller  |  Q to quit", frame)

        key = cv2.waitKey(1) & 0xFF
        if key in (ord('q'), ord('Q'), 27):   # Q or Esc
            break

    cap.release()
    cv2.destroyAllWindows()
    hands.close()
    print("\n[✓] Gesture controller stopped. Goodbye!\n")


if __name__ == "__main__":
    main()