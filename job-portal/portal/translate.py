"""ترجمة الوصف للعربية: LibreTranslate على جهازك (مجاني) أو Google Cloud Translation بمفتاحك."""
from __future__ import annotations

import html

from . import config
from .net import NetError, api


def provider() -> str:
    value = config.env("TRANSLATE_PROVIDER").lower()
    if value == "libretranslate" and config.env("LIBRETRANSLATE_URL"):
        return value
    if value == "google" and config.env("TRANSLATE_API_KEY"):
        return value
    return ""


def ready() -> bool:
    return bool(provider())


def _chunks(text: str, size: int = 3500) -> list[str]:
    out, buf = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            out, buf, line = out + [x for x in (buf, line[:size]) if x], "", line[size:]
        if len(buf) + len(line) > size:
            out, buf = out + [buf], ""
        buf += line
    return out + ([buf] if buf else [])


def to_arabic(text: str) -> str:
    out = []
    for part in _chunks(text):
        if not part.strip():
            out.append(part)
            continue
        if provider() == "google":
            data = api("POST", "https://translation.googleapis.com/language/translate/v2",
                       headers={"X-Goog-Api-Key": config.env("TRANSLATE_API_KEY")}, json={"q": part, "target": "ar", "format": "text"})
            value = html.unescape(data["data"]["translations"][0]["translatedText"])
        else:
            body = {"q": part, "source": "en", "target": "ar", "format": "text"}
            if config.env("TRANSLATE_API_KEY"):
                body["api_key"] = config.env("TRANSLATE_API_KEY")
            data = api("POST", config.env("LIBRETRANSLATE_URL").rstrip("/") + "/translate", json=body)
            value = data.get("translatedText")
        if not value:
            raise NetError("خدمة الترجمة أرجعت نصًا فارغًا")
        out.append(value.rstrip("\n") + "\n" if part.endswith("\n") else value)
    return "".join(out).strip()
