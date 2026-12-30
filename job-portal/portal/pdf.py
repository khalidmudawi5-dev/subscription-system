"""HTML إلى PDF عبر Chrome/Edge المثبت على الجهاز (نفس الفكرة في نظام الاشتراكات)."""
from __future__ import annotations

import base64
import functools
import io
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject

from . import config

_SLOT = threading.BoundedSemaphore(2)
_FONTS = config.BASE_DIR / "static" / "fonts"


class PdfError(Exception):
    pass


def browser() -> str:
    explicit = config.env("BROWSER_PATH")
    if explicit:
        if not Path(explicit).is_file():
            raise PdfError("المسار في BROWSER_PATH غير موجود")
        return explicit
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge", "microsoft-edge"):
        if shutil.which(name):
            return shutil.which(name)
    for root in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        for tail in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            path = Path(os.environ.get(root, "")) / tail
            if os.environ.get(root) and path.is_file():
                return str(path)
    for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/opt/pw-browsers/chromium"):
        if Path(path).is_file():
            return path
    raise PdfError("لم يُعثر على Chrome أو Edge. ثبّت أحدهما أو حدد BROWSER_PATH في .env")


@functools.lru_cache(maxsize=1)
def font_css() -> str:
    """الخط مضمّن داخل الملف فلا يعتمد على إنترنت أو خط مثبت."""
    ranges = {"arabic": "U+60C,U+61B,U+61F,U+621-63A,U+640-658,U+660-671,U+FB50-FDFF,U+FE70-FEFC", "latin": "U+20-7E,U+A0-FF,U+2013-2026,U+2122"}
    out = []
    for weight in (400, 700, 800):
        for script, span in ranges.items():
            data = base64.b64encode((_FONTS / f"almarai-{script}-{weight}-normal.woff2").read_bytes()).decode()
            out.append(f"@font-face{{font-family:Almarai;font-weight:{weight};src:url(data:font/woff2;base64,{data}) format('woff2');unicode-range:{span}}}")
    return "".join(out)


def render(html: str) -> bytes:
    exe = browser()
    with _SLOT, tempfile.TemporaryDirectory(prefix="portal-pdf-", ignore_cleanup_errors=True) as tmp:
        page, out = Path(tmp) / "in.html", Path(tmp) / "out.pdf"
        page.write_text(html, encoding="utf-8")
        args = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--no-pdf-header-footer",
                "--disable-dev-shm-usage", f"--user-data-dir={Path(tmp) / 'profile'}", f"--print-to-pdf={out}"]
        if config.env_bool("BROWSER_NO_SANDBOX") or (hasattr(os, "geteuid") and os.geteuid() == 0):
            args.append("--no-sandbox")     # Chrome لا يعمل كـ root داخل Docker بغير هذا؛ المحتوى محلي ومُهرّب
        try:
            done = subprocess.run([*args, page.as_uri()], capture_output=True, timeout=90)
        except subprocess.TimeoutExpired as exc:
            raise PdfError("استغرق إنشاء PDF وقتًا طويلًا") from exc
        if not out.is_file() or not out.stat().st_size:
            raise PdfError("فشل إنشاء PDF: " + done.stderr.decode("utf-8", "replace")[-200:])
        return fix_arabic_text(out.read_bytes())


def page_count(data: bytes) -> int:
    return len(PdfReader(io.BytesIO(data)).pages)


def _expand(cmap: str) -> str:
    """يعيد كتابة خريطة الحروف: الأشكال السياقية (ﻣ) → الحرف الأصلي (م)."""
    pairs = {int(a, 16): bytes.fromhex(b).decode("utf-16-be") for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S)
             for a, b in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block)}
    for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
        for a, b, c in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]{4})>", block):
            for i in range(int(b, 16) - int(a, 16) + 1):
                pairs[int(a, 16) + i] = chr(int(c, 16) + i)
        if "[" in block:
            return cmap     # صيغة لا ينتجها Chrome؛ نترك الخريطة كما هي
    rows = [f"<{k:04X}> <{unicodedata.normalize('NFKC', v).encode('utf-16-be').hex().upper()}>" if any("\ufb50" <= ch <= "\ufeff" for ch in v)
            else f"<{k:04X}> <{v.encode('utf-16-be').hex().upper()}>" for k, v in sorted(pairs.items())]
    blocks = [f"{len(rows[i:i + 100])} beginbfchar\n" + "\n".join(rows[i:i + 100]) + "\nendbfchar\n" for i in range(0, len(rows), 100)]
    head, tail = cmap.split("endcodespacerange", 1)[0], cmap[cmap.rfind("endcmap"):]
    return f"{head}endcodespacerange\n{''.join(blocks)}{tail}"


def fix_arabic_text(data: bytes) -> bytes:
    """يجعل العربية في طبقة النص حروفًا عادية تبحث فيها أنظمة ATS. الشكل المرئي لا يتغير."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    for obj in list(writer._objects):
        if isinstance(obj, DictionaryObject) and "/ToUnicode" in obj:
            stream = obj["/ToUnicode"].get_object()
            stream.set_data(_expand(stream.get_data().decode("latin-1")).encode("latin-1"))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
