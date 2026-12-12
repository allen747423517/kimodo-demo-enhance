# NOTICE

## 上游作品

本仓库包含对下列作品的修改：

```
Kimodo
Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES
https://github.com/nv-tlabs/kimodo
License: Apache License 2.0 (见 LICENSE)
Attributions: 见 ATTRIBUTIONS.MD（未改动）
```

## 修改说明（Apache-2.0 §4(b)）

修改日期：2026 年 11 月至 12 月。

被修改的文件：

| 文件 | 修改内容 |
| --- | --- |
| `kimodo/demo/ui.py` | 原界面实现的全部内容移入 `ui_zh.py`；本文件改为按 `lang.json` 加载对应语言实现的调度器 |
| `kimodo/demo/app.py` | 挂载 `project_store` / `pose_library` 的恢复、落盘与每帧 tick；局部重算的一次性约束注入 |
| `kimodo/demo/config.py` | 移除写死的中文说明文档，改由 `_docs.py` 按语言提供；其余配置未改 |
| `kimodo/motion_rep/conditioning.py` | 空约束在三处写入路径上提前返回，避免 `reshape(0, -1)` 报错 |
| `kimodo/exports/__init__.py` | 导出 `motion_to_fbx` / `motion_to_fbx_bytes` / `save_motion_fbx` |

新增的文件（上游不存在）：

| 文件 | 说明 |
| --- | --- |
| `kimodo/demo/ui_zh.py` | 中文界面实现（含上游全部界面代码与本仓库增强） |
| `kimodo/demo/ui_en.py` | 英文界面实现 |
| `kimodo/demo/ui_ja.py` | 日文界面实现 |
| `kimodo/demo/ui_ru.py` | 俄文界面实现 |
| `kimodo/demo/_lang.py` | 界面语言状态读写（`lang.json`） |
| `kimodo/demo/_docs.py` | Quick Start 与说明页的四语文案 |
| `kimodo/demo/project_store.py` | 项目存档、自动保存、备份轮转 |
| `kimodo/demo/pose_library.py` | 动作库运行时 |
| `kimodo/demo/pose_library_panel.py` | 动作库面板 |
| `kimodo/exports/fbx.py` | 二进制 FBX 7.4 写出器（零外部依赖） |

各文件的许可证头与上游保持一致（`SPDX-License-Identifier: Apache-2.0`）。

## 未包含的内容

本仓库**不包含**模型权重、Python 运行环境、第三方依赖包。这些内容仍受各自原始许可约束，请从上游获取。

## 免责

本仓库为社区维护的非官方修改版本，与 NVIDIA 无关联，未获其背书。上游项目名称与商标归其所有者。