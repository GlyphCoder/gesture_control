# 🖐 Gesture Volume & Brightness Controller

Control your **system volume** and **screen brightness** hands-free using
just your webcam and hand gestures — powered by **MediaPipe** + **OpenCV**.

---

## 🎮 Controls

| Gesture | Action |
|---|---|
| ← Move hand **LEFT** | Decrease volume |
| → Move hand **RIGHT** | Increase volume |
| ↑ Move hand **UP** | Increase brightness |
| ↓ Move hand **DOWN** | Decrease brightness |
| Press **Q** or **Esc** | Quit |

> The palm position is mapped directly to the frame:
> - **Horizontal X-axis** → Volume (0 % at left edge, 100 % at right edge)
> - **Vertical   Y-axis** → Brightness (100 % at top, 0 % at bottom)

---

## 📋 Prerequisites

| Requirement | Minimum version |
|---|---|
| Python | 3.9 + |
| Webcam | Any USB / built-in |
| OS | Windows 10/11, Ubuntu 20.04+, macOS 12+ |

---

## 🚀 Step-by-Step Setup

### Step 1 — Clone / download the project

```bash
# If you downloaded the folder directly, just cd into it:
cd gesture_controller
```

---

### Step 2 — Create a virtual environment (recommended)

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# Linux / macOS
python3 -m venv venv
source venv/bin/activate
```

---

### Step 3 — Install Python dependencies

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

> **Windows users:** Also install the audio backend:
> ```bash
> pip install pycaw comtypes
> ```

---

### Step 4 — Install system dependencies (Linux only)

```bash
# ALSA audio utilities (for volume control)
sudo apt update
sudo apt install alsa-utils

# Optional: PulseAudio if you use PulseAudio
sudo apt install pulseaudio-utils

# Optional: xrandr fallback for brightness (usually pre-installed)
sudo apt install x11-xserver-utils
```

> **macOS / Windows:** No system packages needed — everything is handled
> by Python libraries or built-in OS commands.

---

### Step 5 — Run the controller

```bash
# Windows
python gesture_controller.py

# Linux / macOS
python3 gesture_controller.py
```

---

## 🖥 On-Screen HUD

```
┌──────────────────────────────────────────────────────┐
│ Gesture Controller              ● HAND OK    30 fps  │
│  BRT                                                  │
│  █  (vertical bar on left side = brightness %)        │
│  █                                                    │
│  █                        ✛ ← palm crosshair          │
│                                                       │
│ VOL  ████████████░░░  VOL  72%                        │
│  LEFT/RIGHT: Volume    UP/DOWN: Brightness   Q: Quit  │
└──────────────────────────────────────────────────────┘
```

| Element | Description |
|---|---|
| **Left vertical bar** | Current brightness level |
| **Bottom horizontal bar** | Current volume level |
| **Green crosshair** | Detected palm centre |
| **Dot (top right)** | Hand detected (green) / not detected (dim) |

---

## ⚙️ Customisation

Open `gesture_controller.py` and edit the constants near the top:

```python
EMA_ALPHA       = 0.12   # Smoothing (0.05 = very smooth, 0.30 = snappy)
MIN_DETECT_CONF = 0.75   # Hand detection confidence (0.5–0.95)
MIN_TRACK_CONF  = 0.65   # Tracking confidence
```

- **Slower / smoother response** → lower `EMA_ALPHA` (e.g. `0.05`)
- **Faster / snappier response** → higher `EMA_ALPHA` (e.g. `0.25`)

---

## 🔧 Troubleshooting

### Webcam not opening
```bash
# Try a different camera index (0, 1, 2 …)
# Edit gesture_controller.py line: cv2.VideoCapture(0)  →  cv2.VideoCapture(1)
```

### Volume not changing on Linux
```bash
# Check if amixer works:
amixer sget Master
# or for PulseAudio:
amixer -D pulse sget Master
```

### Brightness not changing on Linux
```bash
# Check if xrandr works:
xrandr --listmonitors
# Or install screen-brightness-control extras:
pip install screen-brightness-control[extras]
```

### ModuleNotFoundError: mediapipe
```bash
pip install mediapipe --upgrade
```

### Low FPS / laggy detection
- Ensure good lighting on your hand
- Keep hand within 30–60 cm of camera
- Close other apps using the webcam

---

## 📦 Project Structure

```
gesture_controller/
├── gesture_controller.py   ← main application
├── requirements.txt        ← Python dependencies
└── README.md               ← this file
```

---

## 🛠 Tech Stack

| Library | Purpose |
|---|---|
| **MediaPipe** | Real-time hand landmark detection |
| **OpenCV** | Camera feed & HUD rendering |
| **NumPy** | Maths / EMA smoothing |
| **pycaw** (Win) | Windows Core Audio API |
| **screen-brightness-control** | Cross-platform brightness |
| **amixer / osascript** | Linux / macOS volume via CLI |

---

## 📝 License

MIT — free to use, modify, and distribute.