#!/usr/bin/env python3
"""Waybar Hyprland dwindle split-direction indicator and preselect cycler."""

import atexit
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time

ICON_SIDE_BY_SIDE = "\U000f0bcc"  # nf-md-view_split_vertical (left | right)
ICON_TOP_BOTTOM = "\U000f0bcb"    # nf-md-view_split_horizontal (top / bottom)

WATCH_EVENTS = (
    "activewindow>>",
    "activewindowv2>>",
    "openwindow>>",
    "closewindow>>",
    "workspace>>",
    "workspacev2>>",
    "focusedmon>>",
    "focusedmonv2>>",
    "changefloatingmode>>",
    "movewindow>>",
    "movewindowv2>>",
    "fullscreen>>",
)


def hypr_runtime_dir() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig:
        return os.path.join(runtime, "hypr", sig)
    return os.path.join(runtime, "hypr")


def state_file_path() -> str:
    return os.path.join(hypr_runtime_dir(), "waybar-split-preselect")


def pids_dir_path() -> str:
    return os.path.join(hypr_runtime_dir(), "waybar-split-pids")


def read_preselect() -> str:
    try:
        with open(state_file_path(), "r", encoding="utf-8") as f:
            val = f.read().strip()
            if val in ("r", "d"):
                return val
    except OSError:
        pass
    return "auto"


def write_preselect(state: str) -> None:
    path = state_file_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if state in ("r", "d"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(state)
    else:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def notify_watchers() -> None:
    pdir = pids_dir_path()
    if not os.path.isdir(pdir):
        return
    for entry in os.listdir(pdir):
        pid_path = os.path.join(pdir, entry)
        try:
            pid = int(entry)
            os.kill(pid, signal.SIGUSR1)
        except (ValueError, ProcessLookupError):
            try:
                os.remove(pid_path)
            except OSError:
                pass
        except PermissionError:
            pass


def query_active_window() -> dict:
    try:
        proc = subprocess.run(
            ["hyprctl", "activewindow", "-j"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        pass
    return {}


def build_payload() -> dict:
    preselect = read_preselect()
    if preselect == "r":
        return {
            "text": f"{ICON_SIDE_BY_SIDE} →",
            "tooltip": "Next split: right (preselected)\nClick or SUPER+CTRL+V to cycle",
            "class": "preselect",
        }
    if preselect == "d":
        return {
            "text": f"{ICON_TOP_BOTTOM} ↓",
            "tooltip": "Next split: down (preselected)\nClick or SUPER+CTRL+V to cycle",
            "class": "preselect",
        }

    win = query_active_window()
    size = win.get("size")
    if not size or len(size) < 2 or win.get("floating", False):
        return {"text": "", "tooltip": "", "class": "hidden"}

    width, height = size[0], size[1]
    if width <= 0 or height <= 0:
        return {"text": "", "tooltip": "", "class": "hidden"}

    if width > height:
        return {
            "text": ICON_SIDE_BY_SIDE,
            "tooltip": "Next split: side-by-side (auto)\nClick or SUPER+CTRL+V to preselect",
            "class": "auto",
        }
    return {
        "text": ICON_TOP_BOTTOM,
        "tooltip": "Next split: top/bottom (auto)\nClick or SUPER+CTRL+V to preselect",
        "class": "auto",
    }


def cmd_cycle() -> None:
    current = read_preselect()
    next_map = {"auto": "r", "r": "d", "d": "auto"}
    nxt = next_map.get(current, "auto")

    arg = f"preselect {nxt}" if nxt in ("r", "d") else "preselect cancel"
    subprocess.run(
        ["hyprctl", "dispatch", f'hl.dsp.layout("{arg}")'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    write_preselect(nxt)
    notify_watchers()


def cmd_watch() -> None:
    pdir = pids_dir_path()
    os.makedirs(pdir, exist_ok=True)
    pid_file = os.path.join(pdir, str(os.getpid()))
    with open(pid_file, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))

    def cleanup() -> None:
        try:
            os.remove(pid_file)
        except OSError:
            pass

    atexit.register(cleanup)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)

    def on_usr1(_signum: int, _frame: object) -> None:
        try:
            os.write(wake_w, b"\x01")
        except BlockingIOError:
            pass

    signal.signal(signal.SIGUSR1, on_usr1)

    last_line = None

    def emit() -> None:
        nonlocal last_line
        line = json.dumps(build_payload(), ensure_ascii=False)
        if line != last_line:
            print(line, flush=True)
            last_line = line

    emit()
    sock_path = os.path.join(hypr_runtime_dir(), ".socket2.sock")

    while True:
        sock = None
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(sock_path)
            sock.setblocking(False)
            buf = ""

            while True:
                readable, _, _ = select.select([sock, wake_r], [], [], 2.0)
                if not readable:
                    emit()
                    continue

                dirty = False
                if wake_r in readable:
                    try:
                        while os.read(wake_r, 64):
                            pass
                    except BlockingIOError:
                        pass
                    dirty = True

                if sock in readable:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="ignore")
                    while "\n" in buf:
                        event, buf = buf.split("\n", 1)
                        if event.startswith("openwindow>>"):
                            write_preselect("auto")
                            dirty = True
                        elif event.startswith(WATCH_EVENTS):
                            dirty = True

                if dirty:
                    emit()
        except OSError:
            time.sleep(1.0)
            emit()
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass


def main() -> None:
    subcmd = sys.argv[1] if len(sys.argv) > 1 else "watch"
    if subcmd == "watch":
        cmd_watch()
    elif subcmd == "cycle":
        cmd_cycle()
    elif subcmd == "once":
        print(json.dumps(build_payload(), ensure_ascii=False), flush=True)
    else:
        print(f"Usage: {sys.argv[0]} {{watch|cycle|once}}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
