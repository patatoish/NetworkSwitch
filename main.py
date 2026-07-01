"""Network Switch — tray app with hotkeys to limit or block internet."""

from __future__ import annotations

import atexit
import ctypes
import json
import sys
import threading
import tkinter as tk
from tkinter import messagebox
from pathlib import Path

import keyboard
import pystray
from PIL import Image, ImageDraw

from network_control import (
    MODE_DESCRIPTIONS,
    MODE_LABELS,
    NetworkMode,
    clear_all_rules,
    initialize,
    set_mode,
)

from app_paths import config_path as get_config_path

APP_NAME = "Network Switch"
CONFIG_PATH = get_config_path()

DEFAULT_HOTKEYS = {
    "normal": "ctrl+alt+n",
    "off": "ctrl+alt+o",
    "throttle": "ctrl+alt+t",
    "ghost": "ctrl+alt+g",
    "mute": "ctrl+alt+m",
    "cycle": "ctrl+alt+s",
}

MODE_ORDER = [
    NetworkMode.NORMAL,
    NetworkMode.OFF,
    NetworkMode.THROTTLE,
    NetworkMode.GHOST,
    NetworkMode.MUTE,
]

MODE_COLORS = {
    NetworkMode.NORMAL: "#22c55e",
    NetworkMode.OFF: "#ef4444",
    NetworkMode.THROTTLE: "#f59e0b",
    NetworkMode.GHOST: "#8b5cf6",
    NetworkMode.MUTE: "#06b6d4",
}


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    params = " ".join(f'"{arg}"' for arg in sys.argv)
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, None, 1
    )


def load_config() -> dict:
    if CONFIG_PATH.exists():
        with CONFIG_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                hotkeys = {**DEFAULT_HOTKEYS, **data.get("hotkeys", {})}
                return {"hotkeys": hotkeys}
    return {"hotkeys": dict(DEFAULT_HOTKEYS)}


def save_config(config: dict) -> None:
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


def make_icon(mode: NetworkMode) -> Image.Image:
    color = MODE_COLORS[mode]
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=color)
    draw.rectangle((28, 18, 36, 46), fill="white")
    return img


class NetworkSwitchApp:
    def __init__(self) -> None:
        self.config = load_config()
        self.current_mode = NetworkMode.NORMAL
        self._ready = False
        self._lock = threading.Lock()
        self._hotkey_combos: list[str] = []
        self._tray: pystray.Icon | None = None
        self._tray_thread: threading.Thread | None = None

        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("420x580")
        self.root.resizable(False, False)
        self.root.configure(bg="#0f172a")
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self._build_ui()
        self._register_hotkeys()
        self._init_network_async()
        atexit.register(self._cleanup)

    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg="#0f172a")
        header.pack(fill="x", padx=20, pady=(20, 8))

        tk.Label(
            header,
            text=APP_NAME,
            font=("Segoe UI", 18, "bold"),
            fg="#f8fafc",
            bg="#0f172a",
        ).pack(anchor="w")

        tk.Label(
            header,
            text="Kill, throttle, or ghost your internet. Adapter stays connected.",
            font=("Segoe UI", 10),
            fg="#94a3b8",
            bg="#0f172a",
            wraplength=380,
            justify="left",
        ).pack(anchor="w", pady=(6, 0))

        self.status_frame = tk.Frame(self.root, bg="#1e293b", padx=16, pady=14)
        self.status_frame.pack(fill="x", padx=20, pady=16)

        self.status_dot = tk.Label(
            self.status_frame, text="●", font=("Segoe UI", 16), fg="#22c55e", bg="#1e293b"
        )
        self.status_dot.pack(side="left")

        status_text = tk.Frame(self.status_frame, bg="#1e293b")
        status_text.pack(side="left", padx=(10, 0))

        self.status_label = tk.Label(
            status_text,
            text="Normal",
            font=("Segoe UI", 14, "bold"),
            fg="#f8fafc",
            bg="#1e293b",
        )
        self.status_label.pack(anchor="w")

        self.status_desc = tk.Label(
            status_text,
            text=MODE_DESCRIPTIONS[NetworkMode.NORMAL],
            font=("Segoe UI", 9),
            fg="#94a3b8",
            bg="#1e293b",
            wraplength=300,
            justify="left",
        )
        self.status_desc.pack(anchor="w")

        buttons = tk.Frame(self.root, bg="#0f172a")
        buttons.pack(fill="x", padx=20)

        for mode in MODE_ORDER:
            self._make_mode_button(buttons, mode)

        hotkey_frame = tk.LabelFrame(
            self.root,
            text=" Hotkeys (edit config.json) ",
            font=("Segoe UI", 10, "bold"),
            fg="#cbd5e1",
            bg="#0f172a",
            labelanchor="n",
        )
        hotkey_frame.pack(fill="x", padx=20, pady=(18, 8))

        for key, label in [
            ("normal", "Normal"),
            ("off", "Off"),
            ("throttle", "Throttle"),
            ("ghost", "Ghost"),
            ("mute", "Mute"),
            ("cycle", "Cycle modes"),
        ]:
            row = tk.Frame(hotkey_frame, bg="#0f172a")
            row.pack(fill="x", padx=12, pady=2)
            tk.Label(
                row,
                text=label,
                font=("Segoe UI", 9),
                fg="#94a3b8",
                bg="#0f172a",
                width=12,
                anchor="w",
            ).pack(side="left")
            tk.Label(
                row,
                text=self.config["hotkeys"][key],
                font=("Consolas", 9),
                fg="#e2e8f0",
                bg="#0f172a",
            ).pack(side="left")

        footer = tk.Frame(self.root, bg="#0f172a")
        footer.pack(fill="x", padx=20, pady=(10, 16))

        tk.Button(
            footer,
            text="Hide to tray",
            font=("Segoe UI", 10),
            bg="#334155",
            fg="#f8fafc",
            activebackground="#475569",
            activeforeground="#f8fafc",
            relief="flat",
            padx=12,
            pady=6,
            command=self.hide_to_tray,
        ).pack(side="left")

        tk.Button(
            footer,
            text="Quit",
            font=("Segoe UI", 10),
            bg="#7f1d1d",
            fg="#fecaca",
            activebackground="#991b1b",
            activeforeground="#fecaca",
            relief="flat",
            padx=12,
            pady=6,
            command=self.quit_app,
        ).pack(side="right")

    def _make_mode_button(self, parent: tk.Frame, mode: NetworkMode) -> None:
        color = MODE_COLORS[mode]
        btn = tk.Button(
            parent,
            text=MODE_LABELS[mode],
            font=("Segoe UI", 11, "bold"),
            bg=color,
            fg="#0f172a",
            activebackground=color,
            activeforeground="#0f172a",
            relief="flat",
            pady=10,
            command=lambda m=mode: self.apply_mode(m),
        )
        btn.pack(fill="x", pady=4)

    def _register_hotkeys(self) -> None:
        hotkeys = self.config["hotkeys"]
        bindings = [
            (hotkeys["normal"], lambda: self.apply_mode(NetworkMode.NORMAL)),
            (hotkeys["off"], lambda: self.apply_mode(NetworkMode.OFF)),
            (hotkeys["throttle"], lambda: self.apply_mode(NetworkMode.THROTTLE)),
            (hotkeys["ghost"], lambda: self.apply_mode(NetworkMode.GHOST)),
            (hotkeys.get("mute", "ctrl+alt+m"), lambda: self.apply_mode(NetworkMode.MUTE)),
            (hotkeys["cycle"], self.cycle_mode),
        ]
        for combo, callback in bindings:
            keyboard.add_hotkey(combo, callback, suppress=False)
            self._hotkey_combos.append(combo)

    def _update_ui(self) -> None:
        self.status_label.config(text=MODE_LABELS[self.current_mode])
        self.status_desc.config(text=MODE_DESCRIPTIONS[self.current_mode])
        self.status_dot.config(fg=MODE_COLORS[self.current_mode])
        if self._tray:
            self._tray.icon = make_icon(self.current_mode)
            self._tray.title = f"{APP_NAME} — {MODE_LABELS[self.current_mode]}"

    def _init_network_async(self) -> None:
        self.status_desc.config(text="Setting up firewall rules (one-time)...")

        def work() -> None:
            ok, message = initialize()
            self._ready = ok
            self.root.after(
                0,
                lambda: self._on_init_done(ok, message),
            )

        threading.Thread(target=work, daemon=True).start()

    def _on_init_done(self, ok: bool, message: str) -> None:
        if ok:
            self._update_ui()
        else:
            self.status_desc.config(text=f"Init failed: {message}")

    def apply_mode(self, mode: NetworkMode) -> None:
        if mode == self.current_mode:
            return

        previous = self.current_mode
        self.current_mode = mode
        self._update_ui()

        def work() -> None:
            with self._lock:
                ok, message = set_mode(mode)
                if ok:
                    return
                self.current_mode = previous
                self.root.after(0, self._update_ui)
                self.root.after(0, lambda: self._show_error(message))

        threading.Thread(target=work, daemon=True).start()

    def cycle_mode(self) -> None:
        idx = MODE_ORDER.index(self.current_mode)
        next_mode = MODE_ORDER[(idx + 1) % len(MODE_ORDER)]
        self.apply_mode(next_mode)

    def _show_error(self, message: str) -> None:
        messagebox.showerror(APP_NAME, message)

    def _start_tray(self) -> None:
        if self._tray_thread and self._tray_thread.is_alive():
            return

        menu = pystray.Menu(
            pystray.MenuItem("Show window", self.show_window, default=True),
            pystray.Menu.SEPARATOR,
            *[
                pystray.MenuItem(
                    MODE_LABELS[m],
                    (lambda mode=m: (lambda _: self.apply_mode(mode)))(),
                )
                for m in MODE_ORDER
            ],
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self.quit_app),
        )
        self._tray = pystray.Icon(
            APP_NAME,
            make_icon(self.current_mode),
            f"{APP_NAME} — {MODE_LABELS[self.current_mode]}",
            menu,
        )
        self._tray_thread = threading.Thread(target=self._tray.run, daemon=True)
        self._tray_thread.start()

    def hide_to_tray(self) -> None:
        self._start_tray()
        self.root.withdraw()

    def show_window(self) -> None:
        self.root.after(0, self.root.deiconify)
        self.root.after(0, self.root.lift)

    def _cleanup(self) -> None:
        for combo in self._hotkey_combos:
            try:
                keyboard.remove_hotkey(combo)
            except Exception:
                pass
        clear_all_rules()
        if self._tray:
            self._tray.stop()

    def quit_app(self) -> None:
        self._cleanup()
        self.root.after(0, self.root.destroy)
        if self._tray:
            self._tray.stop()
        sys.exit(0)

    def run(self) -> None:
        self._start_tray()
        self.root.mainloop()


def main() -> None:
    if not is_admin():
        relaunch_as_admin()
        sys.exit(0)

    app = NetworkSwitchApp()
    app.run()


if __name__ == "__main__":
    main()
