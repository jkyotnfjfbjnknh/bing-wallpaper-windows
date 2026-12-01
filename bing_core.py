"""Core logic for Bing Wallpaper (Windows) - platform independent parts.

Data source follows https://github.com/niumoo/bing-wallpaper :
Bing HPImageArchive API with uhd=1, uhdwidth=3840, uhdheight=2160,
which returns the 4K UHD image URL.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta
from pathlib import Path

API_TEMPLATE = (
    "https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=8"
    "&mkt={mkt}&uhd=1&uhdwidth=3840&uhdheight=2160"
)
BING_HOST = "https://www.bing.com"
KEEP_DAYS = 7
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


@dataclass
class WallpaperInfo:
    date: str        # YYYY-MM-DD (startdate from Bing)
    title: str
    copyright: str
    url_uhd: str
    filename: str    # YYYY-MM-DD.jpg
    copyrightlink: str = ""

    def to_dict(self):
        return asdict(self)


def parse_copyright(copyright_text: str) -> tuple[str, str]:
    """Split a Bing copyright string into (description/location, author).

    Format: "Emperor penguins, Queen Maud Land, Antarctica
             (© Stefan Christmann/Nature Picture Library)"
    Returns ("Emperor penguins, Queen Maud Land, Antarctica",
             "Stefan Christmann/Nature Picture Library")
    """
    text = (copyright_text or "").strip()
    if "(©" in text:
        desc, rest = text.split("(©", 1)
        author = rest.rstrip(")").strip()
        return desc.strip(), author
    if "(c)" in text.lower():
        return text, ""
    return text, ""


def _get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_recent(mkt: str = "en-US", days: int = KEEP_DAYS) -> list[WallpaperInfo]:
    """Fetch the most recent `days` wallpapers (4K UHD) from Bing."""
    raw = _get(API_TEMPLATE.format(mkt=mkt))
    data = json.loads(raw.decode("utf-8"))
    infos: list[WallpaperInfo] = []
    for img in data.get("images", [])[:days]:
        start = img.get("startdate", "")
        try:
            d = datetime.strptime(start, "%Y%m%d").date()
        except ValueError:
            continue
        date_str = d.isoformat()
        urlbase = img.get("urlbase", "")
        if urlbase:
            uhd_url = f"{BING_HOST}{urlbase}_UHD.jpg"
        else:
            # Fallback: strip size suffix from the returned url
            u = img.get("url", "")
            uhd_url = BING_HOST + u.split("&")[0] if u.startswith("/") else u
        infos.append(WallpaperInfo(
            date=date_str,
            title=img.get("title", "") or "",
            copyright=img.get("copyright", "") or "",
            url_uhd=uhd_url,
            filename=f"{date_str}.jpg",
            copyrightlink=img.get("copyrightlink", "") or "",
        ))
    infos.sort(key=lambda x: x.date)  # oldest -> newest
    return infos


def allowed_dates(today: date | None = None, days: int = KEEP_DAYS) -> set[str]:
    today = today or date.today()
    return {(today - timedelta(days=i)).isoformat() for i in range(days)}


def cleanup_old(folder: Path, keep: set[str] | None = None, today: date | None = None) -> list[str]:
    """Delete wallpaper files older than the most recent 7 days.

    A file is kept only if its YYYY-MM-DD filename prefix is in `keep`
    (defaults to the last 7 calendar days ending today).
    Returns the list of deleted filenames.
    """
    keep = keep or allowed_dates(today)
    deleted: list[str] = []
    if not folder.exists():
        return deleted
    for p in sorted(folder.iterdir()):
        if not p.is_file():
            continue
        m = DATE_RE.match(p.name)
        if not m:
            continue
        if p.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            continue
        if m.group(1) not in keep:
            try:
                p.unlink()
                deleted.append(p.name)
            except OSError:
                pass
    return deleted


def download_all(folder: Path, infos: list[WallpaperInfo], progress=None) -> list[Path]:
    """Download missing images, skip files that already exist and look complete."""
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for info in infos:
        dest = folder / info.filename
        if dest.exists() and dest.stat().st_size > 100_000:
            paths.append(dest)
            if progress:
                progress(info, True)
            continue
        tmp = dest.with_suffix(".jpg.part")
        data = _get(info.url_uhd, timeout=60)
        if len(data) < 100_000:
            raise RuntimeError(f"Downloaded image too small for {info.date}: {len(data)} bytes")
        tmp.write_bytes(data)
        tmp.replace(dest)
        paths.append(dest)
        if progress:
            progress(info, False)
    # Save metadata for titles/copyright in the UI
    meta = {i.date: i.to_dict() for i in infos}
    meta_path = folder / "metadata.json"
    old = {}
    if meta_path.exists():
        try:
            old = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            old = {}
    old.update(meta)
    # Prune metadata to kept dates as well
    keep = {i.date for i in infos}
    old = {k: v for k, v in old.items() if k in keep or k in allowed_dates()}
    meta_path.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding="utf-8")
    return paths


def list_local(folder: Path) -> list[Path]:
    if not folder.exists():
        return []
    out = []
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png") and DATE_RE.match(p.name):
            out.append(p)
    return sorted(out, key=lambda p: p.name)


def load_metadata(folder: Path) -> dict:
    p = folder / "metadata.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def sync(folder: Path, mkt: str = "en-US", progress=None) -> list[Path]:
    """Full sync: fetch list, download, delete anything outside the last 7 days."""
    infos = fetch_recent(mkt=mkt, days=KEEP_DAYS)
    download_all(folder, infos, progress=progress)
    keep = {i.date for i in infos} | allowed_dates()
    # Strict rule from the spec: keep only the most recent 7 days.
    # The API's 7 dates are authoritative when the fetch succeeded.
    cleanup_old(folder, keep={i.date for i in infos})
    return list_local(folder)
