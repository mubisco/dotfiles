#!/usr/bin/env python3
"""Arrange tiled windows on the active Hyprland dwindle workspace into vertical columns.

Usage:
    dwindle-columns.py even
    dwindle-columns.py ratios <w1> <w2> [<w3> ...]

Examples:
    dwindle-columns.py even              # Equal width columns (100% / N)
    dwindle-columns.py ratios 25 50 25   # 3 vertical columns at 25% / 50% / 25%
"""

import json
import subprocess
import sys
from typing import Any

TOL = 4  # Pixel tolerance for comparing window geometry


def hyprctl_json(cmd: str) -> Any:
    proc = subprocess.run(
        ["hyprctl", cmd, "-j"],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def dispatch(lua_expr: str) -> None:
    subprocess.run(
        ["hyprctl", "dispatch", lua_expr],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=3,
        check=False,
    )


def focus_address(addr: str) -> None:
    dispatch(f'hl.dsp.focus({{ window = "address:{addr}" }})')


def resize_x(addr: str, dx: int) -> None:
    if dx == 0:
        return
    dispatch(
        f'hl.dsp.window.resize({{ x = {dx}, y = 0, relative = true, window = "address:{addr}" }})'
    )


def togglesplit() -> None:
    dispatch('hl.dsp.layout("togglesplit")')


def move_up() -> None:
    dispatch('hl.dsp.window.move({ direction = "up" })')


def get_active_context() -> tuple[int | None, str | None]:
    active_win = hyprctl_json("activewindow") or {}
    orig_addr = active_win.get("address") or None
    ws_id = (active_win.get("workspace") or {}).get("id")
    if ws_id is None:
        active_ws = hyprctl_json("activeworkspace") or {}
        ws_id = active_ws.get("id")
    return ws_id, orig_addr


def get_tiled_windows(ws_id: int) -> list[dict[str, Any]]:
    clients = hyprctl_json("clients") or []
    tiled = [
        c
        for c in clients
        if (c.get("workspace") or {}).get("id") == ws_id
        and c.get("mapped", False)
        and not c.get("hidden", False)
        and not c.get("floating", False)
        and c.get("size", [0, 0])[0] > 0
        and c.get("size", [0, 0])[1] > 0
    ]
    tiled.sort(key=lambda c: (c["at"][0], c["at"][1], c["address"]))
    return tiled


def is_flat_columns(windows: list[dict[str, Any]]) -> bool:
    if len(windows) <= 1:
        return True
    ref_y = windows[0]["at"][1]
    ref_h = windows[0]["size"][1]
    return all(
        abs(w["at"][1] - ref_y) <= TOL and abs(w["size"][1] - ref_h) <= TOL
        for w in windows
    )


def sum_heights(windows: list[dict[str, Any]]) -> int:
    return sum(w["size"][1] for w in windows)


def has_same_row_neighbor(win: dict[str, Any], windows: list[dict[str, Any]]) -> bool:
    wy, wh = win["at"][1], win["size"][1]
    addr = win["address"]
    return any(
        other["address"] != addr
        and abs(other["at"][1] - wy) <= TOL
        and abs(other["size"][1] - wh) <= TOL
        for other in windows
    )


def flatten_to_columns(ws_id: int) -> list[dict[str, Any]]:
    """Flatten any horizontal splits in the dwindle tree into side-by-side columns."""
    windows = get_tiled_windows(ws_id)
    if len(windows) <= 1 or is_flat_columns(windows):
        return windows

    max_iters = max(8, 4 * len(windows))
    for _ in range(max_iters):
        if is_flat_columns(windows):
            break

        max_h = max(w["size"][1] for w in windows)
        min_y = min(w["at"][1] for w in windows)
        before_sum_h = sum_heights(windows)

        # Windows shorter than full height (or stacked when all are equal height)
        candidates = [w for w in windows if w["size"][1] < max_h - TOL]
        if not candidates:
            candidates = list(windows)

        # Prefer windows without a same-row neighbor — they directly own a horizontal split
        candidates.sort(
            key=lambda w: (
                has_same_row_neighbor(w, windows),
                w["at"][0],
                w["at"][1],
            )
        )

        progressed = False
        for cand in candidates:
            focus_address(cand["address"])
            togglesplit()
            updated = get_tiled_windows(ws_id)
            if sum_heights(updated) > before_sum_h + 2:
                windows = updated
                progressed = True
                break
            # Immediate parent was vertical; toggle back to restore it
            togglesplit()

        if progressed:
            continue

        # Fallback for nested grids (e.g., 2x2 H(V, V)) where no leaf's immediate parent
        # is horizontal: move a lower-row window up so a horizontal split becomes exposed.
        lower = [w for w in windows if w["at"][1] > min_y + TOL]
        if not lower:
            break
        lower.sort(key=lambda w: (-w["at"][1], w["at"][0]))
        focus_address(lower[0]["address"])
        move_up()
        updated = get_tiled_windows(ws_id)
        if updated == windows:
            break
        windows = updated

    return windows


def compute_target_widths(total_w: int, weights: list[float]) -> list[int]:
    total_weight = sum(weights)
    targets = [round(total_w * w / total_weight) for w in weights]
    if targets:
        targets[-1] = total_w - sum(targets[:-1])
    return targets


def distribute_widths(ws_id: int, weights: list[float]) -> None:
    """Resize flat vertical columns left-to-right to match target percentage weights."""
    windows = get_tiled_windows(ws_id)
    n = len(windows)
    if n < 2 or len(weights) != n:
        return

    total_w = sum(w["size"][0] for w in windows)
    targets = compute_target_widths(total_w, weights)
    cum_targets = []
    acc = 0
    for tw in targets[:-1]:
        acc += tw
        cum_targets.append(acc)

    for _ in range(6):
        windows = get_tiled_windows(ws_id)
        if len(windows) != n:
            break

        # Refresh targets in case total inner width shifted by 1-2px
        cur_total_w = sum(w["size"][0] for w in windows)
        if abs(cur_total_w - total_w) > 2:
            total_w = cur_total_w
            targets = compute_target_widths(total_w, weights)
            cum_targets = []
            acc = 0
            for tw in targets[:-1]:
                acc += tw
                cum_targets.append(acc)

        cur_widths = [w["size"][0] for w in windows]
        if all(abs(cur_widths[i] - targets[i]) <= 2 for i in range(n)):
            break

        made_progress = False
        for i in range(n - 1):
            windows = get_tiled_windows(ws_id)
            if len(windows) != n:
                return

            cur_cum = sum(windows[k]["size"][0] for k in range(i + 1))
            err = cum_targets[i] - cur_cum
            if abs(err) <= 2:
                continue

            resize_x(windows[i]["address"], err)
            after = get_tiled_windows(ws_id)
            if len(after) != n:
                return
            new_cum = sum(after[k]["size"][0] for k in range(i + 1))
            new_err = cum_targets[i] - new_cum

            if abs(new_err) < abs(err):
                made_progress = True
            else:
                # Undo and try adjusting from the right neighbor instead
                resize_x(windows[i]["address"], -err)
                resize_x(windows[i + 1]["address"], -err)
                after_alt = get_tiled_windows(ws_id)
                if len(after_alt) == n:
                    alt_cum = sum(after_alt[k]["size"][0] for k in range(i + 1))
                    if abs(cum_targets[i] - alt_cum) < abs(err):
                        made_progress = True
                    else:
                        resize_x(windows[i + 1]["address"], err)

        if not made_progress:
            break


def parse_args(argv: list[str]) -> tuple[str, list[float]]:
    if len(argv) < 2:
        print(f"Usage: {argv[0]} even | ratios <w1> <w2> [...]", file=sys.stderr)
        sys.exit(1)

    mode = argv[1]
    if mode == "even":
        return "even", []
    if mode == "ratios":
        if len(argv) < 4:
            print("ratios requires at least 2 numeric weights", file=sys.stderr)
            sys.exit(1)
        try:
            weights = [float(x) for x in argv[2:]]
        except ValueError:
            print("ratios weights must be numbers", file=sys.stderr)
            sys.exit(1)
        if any(w <= 0 for w in weights):
            print("ratios weights must be positive", file=sys.stderr)
            sys.exit(1)
        return "ratios", weights

    print(f"Unknown mode: {mode}", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    mode, weights = parse_args(sys.argv)

    ws_id, orig_addr = get_active_context()
    if ws_id is None:
        return

    windows = get_tiled_windows(ws_id)
    if len(windows) < 2:
        return

    # Skip if any tiled window on this workspace is fullscreen
    if any(w.get("fullscreen", 0) not in (0, False, None) for w in windows):
        return

    if mode == "even":
        weights = [1.0] * len(windows)
    elif len(windows) != len(weights):
        return

    try:
        flat = flatten_to_columns(ws_id)
        if len(flat) == len(weights) and is_flat_columns(flat):
            distribute_widths(ws_id, weights)
    finally:
        if orig_addr:
            focus_address(orig_addr)


if __name__ == "__main__":
    main()
