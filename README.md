# Kimodo Demo Enhance

Kimodo 本地演示界面（`kimodo/demo`）的社区增强补丁集。**不是** Kimodo 的分支，也不包含模型权重。

上游项目：[nv-tlabs/kimodo](https://github.com/nv-tlabs/kimodo) · 许可证：Apache-2.0

---

## 这个仓库解决什么问题

上游 Kimodo 的 demo 页面（viser）能生成动作、能加约束，但日常用起来缺几样东西：

| 缺口 | 本仓库的做法 |
| --- | --- |
| 关掉页面，之前的提示词、约束、动作全没了 | 自动保存到 `projects/_autosave`，下次打开自动恢复；另有手动多项目存档 |
| 想从一个空场景重来，只能手动删约束 | 「新建空白项目」按钮，先自动备份再清空 |
| 改一段提示词就得整段重算，前面满意的部分也被搅乱 | 「局部重算（锁定区间外）」，只动选中的区间 |
| 常用姿势每次都要重新摆 | 动作库：把动作存成 `.pose`，双击即可打点到指针所在帧 |
| 生成好的片段想调顺序，只能删了重加 | 片段工具条：上移 / 下移 / 在后面插入 / 删除，可设定新片段时长 |
| Maya / MotionBuilder 不吃 BVH | 零依赖的二进制 FBX 7.4 导出（纯 `struct` + `zlib`，不装 Autodesk SDK） |
| 多段生成时某段没有关键帧，直接抛 `RuntimeError: cannot reshape tensor of 0 elements` | 空约束在所有写入路径上被安全跳过 |

## 界面预览

<p>
<img src="docs/project-panel.png" width="240" alt="项目面板">
<img src="docs/new-blank-project.png" width="240" alt="新建空白项目">
<img src="docs/segment-order.png" width="240" alt="片段排序">
</p>

左：项目存档面板（保存 / 打开 / 删除 / 自动恢复 / 新建空白项目）· 中：新建前先自动备份 · 右：片段排序工具条与「新片段时长」

## 改动清单

相对上游 `main` 分支的逐行统计：

| 文件 | 类型 | 上游行数 | 本仓库行数 | 新增 | 删除 |
| --- | --- | ---: | ---: | ---: | ---: |
| `kimodo/demo/ui.py` | 修改 | 3,255 | 4,005 | +821 | −71 |
| `kimodo/demo/app.py` | 修改 | 690 | 710 | +22 | −2 |
| `kimodo/demo/config.py` | 修改 | 163 | 163 | +11 | −11 |
| `kimodo/motion_rep/conditioning.py` | 修改 | 103 | 112 | +9 | −0 |
| `kimodo/exports/__init__.py` | 修改 | 65 | 69 | +5 | −1 |
| `kimodo/demo/project_store.py` | 新增 | — | 16,090 B | — | — |
| `kimodo/demo/pose_library.py` | 新增 | — | 44,926 B | — | — |
| `kimodo/demo/pose_library_panel.py` | 新增 | — | 2,027 B | — | — |
| `kimodo/exports/fbx.py` | 新增 | — | 29,307 B | — | — |

合计约 **+870 / −85 行**，新增 4 个文件、约 92 KB。

### 各文件改了什么

**`demo/app.py`** — 四个挂载点，其余未动：

1. `import pose_library, project_store`
2. 会话就绪后 `project_store.maybe_restore(...)`，把上次的会话读回来
3. 客户端断开时 `project_store.flush(...)`，刷新页面也不丢
4. 主循环每帧调 `pose_library.tick()` 和 `project_store.tick()`（各自 `try/except` 包住，出错不影响生成）
5. `_model_constraints_lst` 里把「锁定区间外」的一次性约束挂到本次生成，用完即清

**`demo/ui.py`** — 主体改动都在这里：项目面板、片段工具条、动作库入口、局部重算控件。

**`demo/config.py`** — 只改 Quick Start 面板的小标题为中文（相机操作 / 播放控制 / 提示词 / 生成动作 / 约束控制…），逻辑未动。

**`motion_rep/conditioning.py`** — 空约束修复。三处提前返回：

- `get_unique_index_and_data`（`indices.numel() == 0`）
- `write_frames`（`len(frame_idx) == 0`）
- `write_joints`（`pair_indices.numel() == 0`）

典型触发场景：多段生成时某一段的窗口内没有任何关键帧，`crop_move` 之后只剩 0 帧。

**`exports/fbx.py`** — 新增的二进制 FBX 7.4 写出器。手写容器格式，不依赖 Autodesk FBX SDK。产出单条骨骼层级 + 单个动画栈，可直接进 Maya 做 HumanIK 重定向。

**`demo/project_store.py`** — 项目存档底座：备份目录、`prune_backups(keep=5)`、空白基线写入、`KIMODO_PROJECTS_DIR` 环境变量支持。

**`demo/pose_library.py`** — 动作库运行时：扫描库目录、HTTP 端接收网页端的保存/应用请求、定时 `tick`。逐帧逻辑保证**打点帧号只读不改**。

**`demo/pose_library_panel.py`** — 动作库面板。

## 两个 `.bak` 文件是干什么的

`demo/ui_zh.py.bak` 和 `demo/ui_en.py.bak` 是配套启动器的**语言母本**：启动器切换中英文时，会用对应的 `.bak` 覆盖 `ui.py`。

如果你不用那个启动器、直接跑 `python -m kimodo.demo`，这两个文件可以忽略。但只要启动器在，就必须和 `ui.py` **成组同步**，否则一重启界面就退回旧版。

## 安装

前提：本地已有一份能跑的 Kimodo（含 `.venv` 和 `models`），本仓库只覆盖 demo 层源码。

1. 备份目标机上的同名文件。
2. 把 `kimodo/` 下的三个目录按原路径覆盖到 Kimodo 根目录下。
3. 重启 Kimodo。

`deploy/` 下有两个脚本可以代劳（会先按时间戳备份）：

- `安装到本地.bat` — 双击，自动找同级的 Kimodo 目录并覆盖
- `部署.py` — 手动指定 Kimodo 根目录

```bat
部署.py --kimodo-root "D:\Kimodo\kimodo" --dry-run   # 先看会改哪些文件
部署.py --kimodo-root "D:\Kimodo\kimodo"             # 真正覆盖
```

## 环境变量

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `KIMODO_PROJECTS_DIR` | 项目存档根目录 | `<Kimodo 根>/projects` |
| `KIMODO_POSE_LIBRARY` | 动作库根目录 | `~/Kimodo/libraries` |

改这两个变量可以把测试数据、动作库和你自己的项目隔离开。第一次使用动作库时，建议先设 `KIMODO_POSE_LIBRARY` 指向你打算存放 `.pose` 的目录，否则会落到用户主目录下的 `Kimodo/libraries`。

## 已知限制

- 时间轴**不支持拖动片段块**。上游 viser 前端的 `Timeline.tsx` 只实现了五种手势（末尾追加 / 拖接缝缩放 / Shift 拆分 / 右键合并 / 右键删除），片段换位只能靠本仓库右侧的按钮。
- 片段的中间块无法直接拖右边缘改时长，只有最后一块可以；中间块靠「在后面插入」+ 删除重建。
- 生成是**整段一次性**的：`generation.generate()` 一次算完整条动作，没有分段独立生成再拼接的接口。所以调完片段顺序，动作必须重新生成才会跟着变。
- 打点帧号超出当前动作长度时，关键帧照打，姿势不会立即替换（重新生成后生效）。这是刻意的：早期版本为了让替换"看起来成功"而悄悄改了帧号，反而让打点位置乱跳。

## 许可与归属

本仓库基于 [nv-tlabs/kimodo](https://github.com/nv-tlabs/kimodo) 修改，遵循 Apache-2.0。

- `LICENSE` — 上游许可证原文，未改动
- `ATTRIBUTIONS.MD` — 上游归属声明，未改动
- `NOTICE.md` — 本仓库相对上游的修改说明

按 Apache-2.0 第 4 条，分发时需保留上述文件并标明修改。