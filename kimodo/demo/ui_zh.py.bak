# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""界面入口：按 lang.json 里记录的语言，加载对应的实现。

真实界面代码在 ui_zh.py / ui_en.py / ui_ja.py / ui_ru.py。
切换语言只改 lang.json（「可视化」标签页里的下拉），重启 Kimodo 后生效。
"""

from __future__ import annotations

from . import _lang

_language = _lang.current()

if _language == "en":
    from .ui_en import *  # noqa: F401,F403
elif _language == "ja":
    from .ui_ja import *  # noqa: F401,F403
elif _language == "ru":
    from .ui_ru import *  # noqa: F401,F403
else:
    from .ui_zh import *  # noqa: F401,F403
