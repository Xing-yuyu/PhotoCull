"""轻量国际化：中文/英文切换。"""
from __future__ import annotations

LANG = "zh"


def set_lang(lang: str):
    global LANG
    LANG = "zh" if str(lang).lower().startswith("zh") else "en"


def lang() -> str:
    return LANG


def t(zh: str, en: str) -> str:
    """按当前语言返回文案。"""
    return zh if LANG == "zh" else en
