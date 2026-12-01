"""Bing Wallpaper for Windows 10 - 4K, last 7 days only.

- Downloads the last 7 days of Bing daily wallpapers in 4K UHD
  (data source approach: https://github.com/niumoo/bing-wallpaper)
- Keeps only the last 7 days locally, older files are deleted
- Automatically sets today's picture as the desktop wallpaper
- Left / Right buttons (and arrow keys) switch between the 7 pictures
  and immediately apply the selected one as wallpaper
- Optional start-at-login via HKCU Run registry key
- Run with --background (used by autostart): sync, set today's
  wallpaper, then exit without showing a window
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
from pathlib import Path

from bing_core import KEEP_DAYS, list_local, load_metadata, sync

APP_NAME = "BingWallpaper"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def appdata_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_wallpaper_dir() -> Path:
    pics = Path.home() / "Pictures" / "BingWallpapers"
    return pics


def load_config() -> dict:
    cfg_path = appdata_dir() / "config.json"
    cfg = {
        "wallpaper_dir": str(default_wallpaper_dir()),
        "mkt": "en-US",
        "autostart": False,
    }
    if cfg_path.exists():
        try:
            cfg.update(json.loads(cfg_path.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    (appdata_dir() / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- Windows wallpaper ----------

def set_wallpaper(path: Path) -> bool:
    """Set desktop wallpaper on Windows (Fill style)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, "10")  # Fill
            winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "0")
    except Exception:
        pass
    SPI_SETDESKWALLPAPER = 0x0014
    SPIF_UPDATEINIFILE = 0x01
    SPIF_SENDWININICHANGE = 0x02
    return bool(ctypes.windll.user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, str(path), SPIF_UPDATEINIFILE | SPIF_SENDWININICHANGE))


# ---------- Autostart ----------

def exe_command() -> str:
    if getattr(sys, "frozen", False):
        exe = sys.executable
    else:
        exe = sys.executable
        return f'"{exe}" "{Path(__file__).resolve()}" --background'
    return f'"{exe}" --background'


def set_autostart(enabled: bool) -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, exe_command())
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def get_autostart() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except Exception:
        return False


def do_background_sync() -> None:
    cfg = load_config()
    folder = Path(cfg["wallpaper_dir"])
    try:
        paths = sync(folder, mkt=cfg.get("mkt", "en-US"))
        if paths:
            set_wallpaper(paths[-1])  # newest = today
    except Exception:
        # Offline at boot etc. - fall back to newest local file if any
        paths = list_local(folder)
        if paths:
            set_wallpaper(paths[-1])


# ---------- GUI ----------

def run_gui() -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk
    try:
        from PIL import Image, ImageTk
        has_pil = True
    except Exception:
        has_pil = False

    cfg = load_config()
    cfg["autostart"] = get_autostart()
    folder = Path(cfg["wallpaper_dir"])
    folder.mkdir(parents=True, exist_ok=True)

    root = tk.Tk()
    root.title("Bing 4K 壁纸 - 最近7天")
    root.geometry("980x680")
    root.minsize(760, 520)

    state = {"paths": list_local(folder), "index": 0, "photo": None, "busy": False}
    if state["paths"]:
        state["index"] = len(state["paths"]) - 1

    status_var = tk.StringVar(value="就绪")
    title_var = tk.StringVar(value="")
    date_var = tk.StringVar(value="")
    autostart_var = tk.BooleanVar(value=cfg["autostart"])
    mkt_var = tk.StringVar(value=cfg.get("mkt", "en-US"))

    top = ttk.Frame(root, padding=8)
    top.pack(side="top", fill="x")
    ttk.Label(top, textvariable=date_var, font=("Segoe UI", 11, "bold")).pack(side="left")
    ttk.Label(top, textvariable=title_var, font=("Segoe UI", 11)).pack(side="left", padx=10)

    canvas_frame = ttk.Frame(root)
    canvas_frame.pack(side="top", fill="both", expand=True, padx=8, pady=4)
    label = ttk.Label(canvas_frame, anchor="center")
    label.pack(fill="both", expand=True)

    def current_path():
        if not state["paths"]:
            return None
        return state["paths"][state["index"]]

    def show_current(apply: bool = False):
        p = current_path()
        if p is None:
            title_var.set("暂无图片，请点击「立即同步」")
            date_var.set("")
            label.configure(image="", text="暂无图片")
            return
        meta = load_metadata(folder)
        info = meta.get(p.stem, {})
        date_var.set(f"{p.stem}  ({state['index'] + 1}/{len(state['paths'])})")
        title_var.set(info.get("title", "") or info.get("copyright", ""))
        if has_pil:
            try:
                w = max(label.winfo_width(), 640)
                h = max(label.winfo_height(), 360)
                img = Image.open(p)
                img.thumbnail((w - 10, h - 10))
                photo = ImageTk.PhotoImage(img)
                state["photo"] = photo
                label.configure(image=photo, text="")
            except Exception as e:
                label.configure(image="", text=str(e))
        else:
            label.configure(image="", text=str(p))
        if apply:
            if set_wallpaper(p):
                status_var.set(f"已设为桌面壁纸：{p.name}")
            else:
                status_var.set("设置壁纸失败（非 Windows 或系统拒绝）")

    def go(delta: int):
        if not state["paths"]:
            return
        state["index"] = (state["index"] + delta) % len(state["paths"])
        # Spec: switching left/right sets that picture as wallpaper
        show_current(apply=True)

    def do_sync():
        if state["busy"]:
            return
        state["busy"] = True
        status_var.set("正在同步最近7天 4K 壁纸...")

        def work():
            try:
                paths = sync(folder, mkt=mkt_var.get())
                def done():
                    state["paths"] = paths
                    state["index"] = len(paths) - 1 if paths else 0
                    state["busy"] = False
                    if paths:
                        show_current(apply=True)
                        status_var.set(f"同步完成，共 {len(paths)} 张，已设置今日壁纸")
                    else:
                        status_var.set("同步完成，但没有可用图片")
                root.after(0, done)
            except Exception as e:
                def fail():
                    state["busy"] = False
                    state["paths"] = list_local(folder)
                    if state["paths"]:
                        state["index"] = len(state["paths"]) - 1
                        show_current(apply=False)
                    status_var.set(f"同步失败：{e}")
                root.after(0, fail)
        threading.Thread(target=work, daemon=True).start()

    bottom = ttk.Frame(root, padding=8)
    bottom.pack(side="bottom", fill="x")
    ttk.Button(bottom, text="◀ 上一张", command=lambda: go(-1)).pack(side="left")
    ttk.Button(bottom, text="下一张 ▶", command=lambda: go(1)).pack(side="left", padx=6)
    ttk.Button(bottom, text="设为壁纸", command=lambda: show_current(apply=True)).pack(side="left", padx=6)
    ttk.Button(bottom, text="立即同步", command=do_sync).pack(side="left", padx=6)
    ttk.Button(bottom, text="打开文件夹", command=lambda: os.startfile(str(folder)) if sys.platform == "win32" else None).pack(side="left", padx=6)

    ttk.Label(bottom, text="市场").pack(side="left", padx=(14, 2))
    mkt_box = ttk.Combobox(bottom, textvariable=mkt_var, values=["en-US", "zh-CN"], width=7, state="readonly")
    mkt_box.pack(side="left")

    def on_autostart():
        ok = set_autostart(bool(autostart_var.get()))
        cfg["autostart"] = bool(autostart_var.get())
        cfg["mkt"] = mkt_var.get()
        save_config(cfg)
        status_var.set("开机自启已开启" if cfg["autostart"] else "开机自启已关闭")
        if not ok:
            messagebox.showwarning(APP_NAME, "写入开机自启失败")

    ttk.Checkbutton(bottom, text="开机自启", variable=autostart_var, command=on_autostart).pack(side="left", padx=10)

    ttk.Label(root, textvariable=status_var, anchor="w", padding=(8, 2)).pack(side="bottom", fill="x")

    root.bind("<Left>", lambda e: go(-1))
    root.bind("<Right>", lambda e: go(1))
    root.bind("<Configure>", lambda e: show_current(apply=False))

    # Startup: show local first, then sync in background and set today's wallpaper
    show_current(apply=False)
    root.after(400, do_sync)
    root.mainloop()


if __name__ == "__main__":
    if "--background" in sys.argv:
        do_background_sync()
    else:
        run_gui()
