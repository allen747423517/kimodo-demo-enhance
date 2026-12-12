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
| `kimodo/demo/ui.py` | 新增项目面板、片段排序工具条、动作库入口、局部重算控件 |
| `kimodo/demo/app.py` | 挂载 `project_store` / `pose_library` 的恢复、落盘与每帧 tick；局部重算的一次性约束注入 |
| `kimodo/demo/config.py` | Quick Start 面板文案中文化，逻辑未改 |
| `kimodo/motion_rep/conditioning.py` | 空约束在三处写入路径上提前返回，避免 `reshape(0, -1)` 报错 |
| `kimodo/exports/__init__.py` | 导出 `motion_to_fbx` / `motion_to_fbx_bytes` / `save_motion_fbx` |

新增的文件（上游不存在）：

| 文件 | 说明 |
| --- | --- |
| `kimodo/demo/project_store.py` | 项目存档、自动保存、备份轮转 |
| `kimodo/demo/pose_library.py` | 动作库运行时 |
| `kimodo/demo/pose_library_panel.py` | 动作库面板 |
| `kimodo/exports/fbx.py` | 二进制 FBX 7.4 写出器（零外部依赖） |

各文件的许可证头与上游保持一致（`SPDX-License-Identifier: Apache-2.0`）。

## 未包含的内容

本仓库**不包含**模型权重、Python 运行环境、第三方依赖包。这些内容仍受各自原始许可约束，请从上游获取。

## 免责

本仓库为社区维护的非官方修改版本，与 NVIDIA 无关联，未获其背书。上游项目名称与商标归其所有者。