# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""界面语言的读写：决定加载哪一份界面实现。

语言状态存在项目根目录的 ``lang.json``，默认跟随中文。
设置环境变量 ``KIMODO_LANG_FILE`` 可以换一个状态文件位置。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SUPPORTED = ("zh", "en", "ja", "ru")
DEFAULT = "zh"

DISPLAY_NAMES = {
    "zh": "中文",
    "en": "English",
    "ja": "日本語",
    "ru": "Русский",
}


def state_file() -> Path:
    """lang.json 的位置：环境变量 > 项目根 > 用户目录。"""
    override = os.environ.get("KIMODO_LANG_FILE")
    if override:
        return Path(override).expanduser()
    here = Path(__file__).resolve()
    if len(here.parents) > 3:
        return here.parents[3] / "lang.json"
    return Path.home() / "Kimodo" / "lang.json"


def current() -> str:
    """读当前语言代码，读不到或非法时回落到中文。"""
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
        lang = str(data.get("lang", DEFAULT)).strip().lower()
    except Exception:
        return DEFAULT
    return lang if lang in SUPPORTED else DEFAULT


def save(lang: str) -> str:
    """写入语言代码，返回实际写入的值。"""
    lang = lang if lang in SUPPORTED else DEFAULT
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"lang": lang}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return lang


def display_name(lang: str) -> str:
    return DISPLAY_NAMES.get(lang, DISPLAY_NAMES[DEFAULT])


def code_of(display: str) -> str:
    """把下拉里显示的语言名换回代码。"""
    for code, name in DISPLAY_NAMES.items():
        if name == display:
            return code
    return DEFAULT