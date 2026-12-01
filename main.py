"""Bing Wallpaper for Windows 10 - 4K, last 7 days only.

- Downloads the last 7 days of Bing daily wallpapers in 4K UHD
  (data source approach: https://github.com/niumoo/bing-wallpaper)
- Keeps only the last 7 days locally, older files are deleted
- Automatically sets today's picture as the desktop wallpaper
- Main area is split in two halves:
  * Left: thumbnails of the last 7 days - click one to set it as wallpaper
  * Right: information about the selected picture (date, title,
    description/location, author) with a clickable detail link that
    opens in the browser
- Left / Right buttons and arrow keys also switch and apply
- Optional start-at-login via HKCU Run registry key
- Run with --background (used by autostart): sync, set today's
  wallpaper, then exit without showing a window
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import sys
import threading
import webbrowser
from pathlib import Path

from bing_core import KEEP_DAYS, list_local, load_metadata, parse_copyright, sync

APP_NAME = "BingWallpaper"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VERSION = "1.3.0"
WINDOW_TITLE = f"Bing 4K 壁纸 - 最近7天  v{VERSION}"
MUTEX_NAME = r"Local\BingWallpaperSingleInstanceMutex"
_mutex_handle = None


def acquire_single_instance() -> bool:
    """True if this is the only GUI instance; False if one is already running.

    Uses a named mutex held for the whole process lifetime (the OS releases
    it automatically when the process exits).
    """
    global _mutex_handle
    if sys.platform != "win32":
        return True
    try:
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not handle:
            return True
        _mutex_handle = handle
        ERROR_ALREADY_EXISTS = 183
        return ctypes.windll.kernel32.GetLastError() != ERROR_ALREADY_EXISTS
    except Exception:
        return True


def show_existing_window() -> None:
    """Bring the already-running instance's window to the front."""
    if sys.platform != "win32":
        return
    import time
    user32 = ctypes.windll.user32
    SW_RESTORE = 9
    for _ in range(20):  # first instance may still be creating its window
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            return
        time.sleep(0.25)


def appdata_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_wallpaper_dir() -> Path:
    return Path.home() / "Pictures" / "BingWallpapers"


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
        return f'"{sys.executable}" --background'
    return f'"{sys.executable}" "{Path(__file__).resolve()}" --background'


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
            set_wallpaper(paths[-1])
    except Exception:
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
    root.title(WINDOW_TITLE)
    root.geometry("1120x640")
    root.minsize(900, 520)

    state = {"paths": list_local(folder), "index": 0, "busy": False,
             "thumb_photos": [], "thumb_widgets": []}
    if state["paths"]:
        state["index"] = len(state["paths"]) - 1

    status_var = tk.StringVar(value="就绪")
    autostart_var = tk.BooleanVar(value=cfg["autostart"])
    mkt_var = tk.StringVar(value=cfg.get("mkt", "en-US"))

    # --- bottom bar FIRST, so it always keeps its place and is never
    # pushed off screen by the preview area ---
    status_label = ttk.Label(root, textvariable=status_var, anchor="w", padding=(8, 2))
    status_label.pack(side="bottom", fill="x")
    bottom = ttk.Frame(root, padding=(8, 4))
    bottom.pack(side="bottom", fill="x")

    # --- main split: left thumbnails (scrollable), right info ---
    split = ttk.Frame(root, padding=8)
    split.pack(side="top", fill="both", expand=True)
    split.columnconfigure(0, weight=1)
    split.columnconfigure(1, weight=1)
    split.rowconfigure(0, weight=1)

    left_frame = ttk.LabelFrame(split, text="最近7天（点击小图设为壁纸，可滚动）", padding=6)
    left_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    # Scrollable thumbnail area: canvas + vertical scrollbar
    thumbs_canvas = tk.Canvas(left_frame, highlightthickness=0)
    thumbs_scroll = ttk.Scrollbar(left_frame, orient="vertical", command=thumbs_canvas.yview)
    thumbs_canvas.configure(yscrollcommand=thumbs_scroll.set)
    thumbs_scroll.pack(side="right", fill="y")
    thumbs_canvas.pack(side="left", fill="both", expand=True)
    thumbs_frame = tk.Frame(thumbs_canvas)
    thumbs_window = thumbs_canvas.create_window((0, 0), window=thumbs_frame, anchor="nw")

    def _thumbs_configure(_event=None):
        thumbs_canvas.configure(scrollregion=thumbs_canvas.bbox("all"))
        thumbs_canvas.itemconfigure(thumbs_window, width=thumbs_canvas.winfo_width())
    thumbs_frame.bind("<Configure>", _thumbs_configure)
    thumbs_canvas.bind("<Configure>", _thumbs_configure)

    def _on_mousewheel(event):
        thumbs_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
    thumbs_canvas.bind("<Enter>", lambda e: thumbs_canvas.bind_all("<MouseWheel>", _on_mousewheel))
    thumbs_canvas.bind("<Leave>", lambda e: thumbs_canvas.unbind_all("<MouseWheel>"))

    right_frame = ttk.LabelFrame(split, text="选中图片信息", padding=10)
    right_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    info_title = tk.StringVar(value="")
    info_date = tk.StringVar(value="")
    info_desc = tk.StringVar(value="")
    info_author = tk.StringVar(value="")
    info_copyright = tk.StringVar(value="")
    info_file = tk.StringVar(value="")
    info_link = tk.StringVar(value="")

    ttk.Label(right_frame, textvariable=info_date, font=("Segoe UI", 12, "bold")).pack(anchor="w")
    ttk.Label(right_frame, textvariable=info_title, font=("Segoe UI", 14, "bold"),
              wraplength=460, justify="left").pack(anchor="w", pady=(4, 10))
    ttk.Label(right_frame, text="内容 / 拍摄地", font=("Segoe UI", 10, "bold")).pack(anchor="w")
    ttk.Label(right_frame, textvariable=info_desc, wraplength=460, justify="left").pack(anchor="w", pady=(0, 8))
    ttk.Label(right_frame, text="作者", font=("Segoe UI", 10, "bold")).pack(anchor="w")
    ttk.Label(right_frame, textvariable=info_author, wraplength=460, justify="left").pack(anchor="w", pady=(0, 8))
    ttk.Label(right_frame, text="版权", font=("Segoe UI", 10, "bold")).pack(anchor="w")
    ttk.Label(right_frame, textvariable=info_copyright, wraplength=460, justify="left").pack(anchor="w", pady=(0, 8))
    ttk.Label(right_frame, textvariable=info_file, wraplength=460, justify="left").pack(anchor="w", pady=(0, 12))

    link_label = tk.Label(right_frame, textvariable=info_link, fg="#0563c1",
                          cursor="hand2", font=("Segoe UI", 11, "underline"),
                          wraplength=460, justify="left")
    link_label.pack(anchor="w")

    def current_path():
        if not state["paths"]:
            return None
        return state["paths"][state["index"]]

    def open_detail(_event=None):
        p = current_path()
        if p is None:
            return
        meta = load_metadata(folder)
        url = (meta.get(p.stem, {}) or {}).get("copyrightlink", "")
        if url:
            webbrowser.open(url)

    link_label.bind("<Button-1>", open_detail)

    def refresh_thumbs():
        for w in thumbs_frame.winfo_children():
            w.destroy()
        state["thumb_photos"] = []
        state["thumb_widgets"] = []
        if not has_pil:
            tk.Label(thumbs_frame, text="缺少 Pillow，无法显示小图").pack()
            return
        cols = 2
        thumb_w, thumb_h = 200, 113
        for i, p in enumerate(state["paths"]):
            cell = tk.Frame(thumbs_frame, padx=4, pady=3)
            cell.grid(row=i // cols, column=i % cols, sticky="n")
            try:
                img = Image.open(p)
                img.thumbnail((thumb_w, thumb_h))
                photo = ImageTk.PhotoImage(img)
                state["thumb_photos"].append(photo)
            except Exception:
                photo = None
            selected = (i == state["index"])
            lbl = tk.Label(cell, image=photo, text=p.stem if photo is None else "",
                           borderwidth=4, relief="solid" if selected else "flat",
                           bg="#2b7cd3" if selected else "#cccccc", cursor="hand2")
            lbl.pack()
            tk.Label(cell, text=p.stem + ("（已选）" if selected else ""),
                     fg="#0563c1" if selected else "black",
                     font=("Segoe UI", 9, "bold" if selected else "normal")).pack()
            lbl.bind("<Button-1>", lambda e, idx=i: select(idx, apply=True))
            state["thumb_widgets"].append(lbl)

    def show_info(apply: bool = False):
        p = current_path()
        if p is None:
            info_date.set("暂无图片")
            info_title.set("请点击「立即同步」下载最近7天壁纸")
            info_desc.set("")
            info_author.set("")
            info_copyright.set("")
            info_file.set("")
            info_link.set("")
            refresh_thumbs()
            return
        meta = load_metadata(folder)
        info = meta.get(p.stem, {}) or {}
        desc, author = parse_copyright(info.get("copyright", ""))
        info_date.set(f"日期：{p.stem}（第 {state['index'] + 1} 张 / 共 {len(state['paths'])} 张）")
        info_title.set(info.get("title", "") or "（无标题，同步后更新）")
        info_desc.set(desc or "（暂无，同步后更新）")
        info_author.set(author or "（暂无）")
        info_copyright.set(info.get("copyright", "") or "（暂无）")
        extra = ""
        if has_pil:
            try:
                with Image.open(p) as im:
                    extra = f"，{im.size[0]}x{im.size[1]}"
            except Exception:
                extra = ""
        info_file.set(f"文件：{p.name}，{p.stat().st_size / 1024 / 1024:.1f} MB{extra}")
        info_link.set("详情链接：点击打开必应详情页" if info.get("copyrightlink") else "详情链接：（同步后可用）")
        refresh_thumbs()
        _tray = state.get("tray") or {}
        if _tray.get("icon") is not None and state.get("make_tray_image"):
            try:
                _img = state["make_tray_image"]()
                if _img is not None:
                    _tray["icon"].icon = _img
            except Exception:
                pass
        if apply:
            if set_wallpaper(p):
                status_var.set(f"已设为桌面壁纸：{p.name}")
            else:
                status_var.set("设置壁纸失败（非 Windows 或系统拒绝）")

    def select(idx: int, apply: bool = True):
        if not state["paths"]:
            return
        state["index"] = idx % len(state["paths"])
        show_info(apply=apply)

    def go(delta: int):
        select(state["index"] + delta, apply=True)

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
                        show_info(apply=True)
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
                        show_info(apply=False)
                    status_var.set(f"同步失败：{e}")
                root.after(0, fail)
        threading.Thread(target=work, daemon=True).start()

    # bottom/status were packed first (above) so they always stay visible
    ttk.Button(bottom, text="◀ 上一张", command=lambda: go(-1)).pack(side="left")
    ttk.Button(bottom, text="下一张 ▶", command=lambda: go(1)).pack(side="left", padx=6)
    ttk.Button(bottom, text="设为壁纸", command=lambda: show_info(apply=True)).pack(side="left", padx=6)
    ttk.Button(bottom, text="立即同步", command=do_sync).pack(side="left", padx=6)
    ttk.Button(bottom, text="打开文件夹", command=lambda: os.startfile(str(folder)) if sys.platform == "win32" else None).pack(side="left", padx=6)
    ttk.Label(bottom, text="市场").pack(side="left", padx=(14, 2))
    ttk.Combobox(bottom, textvariable=mkt_var, values=["en-US", "zh-CN"], width=7, state="readonly").pack(side="left")

    def on_autostart():
        ok = set_autostart(bool(autostart_var.get()))
        cfg["autostart"] = bool(autostart_var.get())
        cfg["mkt"] = mkt_var.get()
        save_config(cfg)
        status_var.set("开机自启已开启" if cfg["autostart"] else "开机自启已关闭")
        if not ok:
            messagebox.showwarning(APP_NAME, "写入开机自启失败")

    ttk.Checkbutton(bottom, text="开机自启", variable=autostart_var, command=on_autostart).pack(side="left", padx=10)

    root.bind("<Left>", lambda e: go(-1))
    root.bind("<Right>", lambda e: go(1))

    # --- System tray: closing the window only hides it to the tray.
    # The tray menu's Exit item is the only way to really quit, and
    # double-clicking the tray icon shows the window again. ---
    tray_events: "queue.SimpleQueue[str]" = queue.SimpleQueue()
    tray = {"icon": None, "notified": False}

    def make_tray_image():
        if has_pil:
            p = current_path()
            if p is not None:
                try:
                    img = Image.open(p).convert("RGB")
                    img.thumbnail((64, 64))
                    return img
                except Exception:
                    pass
            img = Image.new("RGB", (64, 64), (43, 124, 211))
            return img
        return None

    def hide_to_tray():
        root.withdraw()
        icon = tray["icon"]
        if icon is not None and not tray["notified"]:
            tray["notified"] = True
            try:
                icon.notify("已最小化到托盘。双击托盘图标显示窗口，右键选「退出」才关闭。", "Bing 4K 壁纸")
            except Exception:
                pass

    def show_window():
        root.deiconify()
        root.state("normal")
        root.lift()
        root.focus_force()

    def quit_app():
        icon = tray["icon"]
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
            tray["icon"] = None
        root.destroy()

    def poll_tray_events():
        try:
            while True:
                event = tray_events.get_nowait()
                if event == "show":
                    show_window()
                elif event == "quit":
                    quit_app()
                    return
        except queue.Empty:
            pass
        try:
            root.after(150, poll_tray_events)
        except Exception:
            pass

    try:
        import pystray
        _img = make_tray_image()
        if _img is None:
            raise RuntimeError("no tray image")
        tray["icon"] = pystray.Icon(
            APP_NAME, _img, "Bing 4K 壁纸 - 最近7天",
            menu=pystray.Menu(
                # default item: activated by double-clicking the tray icon
                pystray.MenuItem("显示窗口", lambda icon, item: tray_events.put("show"), default=True),
                pystray.MenuItem("退出", lambda icon, item: tray_events.put("quit")),
            ))
        tray["icon"].run_detached()
        root.protocol("WM_DELETE_WINDOW", hide_to_tray)
        root.after(150, poll_tray_events)
        state["tray"] = tray
        state["make_tray_image"] = make_tray_image
    except Exception:
        # No tray available (non-Windows test env etc.): close means quit
        root.protocol("WM_DELETE_WINDOW", root.destroy)

    show_info(apply=False)
    root.after(400, do_sync)
    root.mainloop()


if __name__ == "__main__":
    if "--background" in sys.argv:
        do_background_sync()
    elif not acquire_single_instance():
        # Already open: show the existing window instead of a second copy
        show_existing_window()
        sys.exit(0)
    else:
        run_gui()
