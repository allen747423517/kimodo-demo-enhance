# Kimodo Demo Enhance

Kimodo 本地演示界面（`kimodo/demo`）的社区增强补丁集。**不是** Kimodo 的分支，也不包含模型权重。

上游项目：[nv-tlabs/kimodo](https://github.com/nv-tlabs/kimodo) · 许可证：Apache-2.0

简体中文 | [English](README_EN.md)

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
| 界面只有中英两套，日/俄用户只能硬看英文 | 「可视化」里加语言下拉，中 / 英 / 日 / 俄四套完整界面 |

## 界面预览

<p>
<img src="docs/project-panel.png" width="240" alt="项目面板">
<img src="docs/new-blank-project.png" width="240" alt="新建空白项目">
<img src="docs/segment-order.png" width="240" alt="片段排序">
</p>

左：项目存档面板（保存 / 打开 / 删除 / 自动恢复 / 新建空白项目）· 中：新建前先自动备份 · 右：片段排序工具条与「新片段时长」

四语界面（语言下拉都在「可视化」标签页最上方）：

<p>
<img src="docs/lang-switch-zh.png" width="240" alt="中文界面">
<img src="docs/lang-switch-ja.png" width="240" alt="日文界面">
<img src="docs/lang-switch-ru.png" width="240" alt="俄文界面">
</p>

中文 / 日本語 / Русский。英文界面与上游一致，不再截图。

动作库（左：缩略图墙与选中态；右：主页面「动作库」标签页的保存入口）：

<p>
<img src="docs/pose-library-grid.png" width="470" alt="动作库网格">
<img src="docs/pose-library-tab.png" width="490" alt="动作库标签页">
</p>

## 改动清单

相对上游 `main` 分支：

| 文件 | 类型 | 行数 | 说明 |
| --- | --- | ---: | --- |
| `kimodo/demo/ui.py` | 重写 | 22 | 语言调度器，按 `lang.json` 载入下面四份之一 |
| `kimodo/demo/ui_zh.py` | 新增 | 4,025 | 中文界面 = 上游 3,255 行 + 本仓库增强 + 语言下拉 |
| `kimodo/demo/ui_en.py` | 新增 | 4,025 | 英文界面，同构 |
| `kimodo/demo/ui_ja.py` | 新增 | 4,025 | 日文界面 |
| `kimodo/demo/ui_ru.py` | 新增 | 4,025 | 俄文界面 |
| `kimodo/demo/_lang.py` | 新增 | 68 | 读写 `lang.json`，决定加载哪份界面 |
| `kimodo/demo/_docs.py` | 新增 | 370 | Quick Start 与「说明」页的四语文案 |
| `kimodo/demo/config.py` | 修改 | 73 | 只留配置；说明文案改由 `_docs.py` 按语言提供 |
| `kimodo/demo/app.py` | 修改 | 710 | 四个挂载点（恢复 / 落盘 / tick / 约束） |
| `kimodo/demo/project_store.py` | 新增 | 452 | 项目存档底座 |
| `kimodo/demo/pose_library.py` | 新增 | 1,020 | 动作库运行时 |
| `kimodo/demo/pose_library_panel.py` | 新增 | 44 | 动作库面板 |
| `kimodo/motion_rep/conditioning.py` | 修改 | 112 | 空约束修复 |
| `kimodo/exports/__init__.py` | 修改 | 69 | 注册 FBX 导出 |
| `kimodo/exports/fbx.py` | 新增 | 698 | 二进制 FBX 7.4 写出器 |

另外 `launcher/` 是新增目录，不属于 `kimodo/` 的改动，是离线包用的图形启动器，见[本地启动器](#本地启动器可选)。

界面文案的完整翻译覆盖 `ui.py` 里 144 条中文（含拼接片段与 f-string 内的静态部分）。日/俄两版的**控件名、按钮、提示、错误 toast 全部本地化**；`Model FPS`、`Playback Speed`、`Camera FOV` 这类上游原本就是英文的技术参数名保持英文。

### 各文件改了什么

**`demo/app.py`** — 四个挂载点，其余未动：

1. `import pose_library, project_store`
2. 会话就绪后 `project_store.maybe_restore(...)`，把上次的会话读回来
3. 客户端断开时 `project_store.flush(...)`，刷新页面也不丢
4. 主循环每帧调 `pose_library.tick()` 和 `project_store.tick()`（各自 `try/except` 包住，出错不影响生成）
5. `_model_constraints_lst` 里把「锁定区间外」的一次性约束挂到本次生成，用完即清

**`demo/ui.py`** — 从 3,255 行的界面实现变成 22 行调度器：读 `lang.json`，`from .ui_<lang> import *`。四份实现互不依赖，改一种语言不影响另外三种。

**`demo/ui_zh.py` / `ui_en.py` / `ui_ja.py` / `ui_ru.py`** — 各自完整的界面实现，四个标签页、项目面板、片段工具条、动作库入口、局部重算控件都齐全，只在「可视化」标签页顶部多一个语言下拉。

**`demo/config.py`** — 只保留配置常量。原来写死的中文说明文档移到 `_docs.py`，按语言取。

**`motion_rep/conditioning.py`** — 空约束修复。三处提前返回：

- `get_unique_index_and_data`（`indices.numel() == 0`）
- `write_frames`（`len(frame_idx) == 0`）
- `write_joints`（`pair_indices.numel() == 0`）

典型触发场景：多段生成时某一段的窗口内没有任何关键帧，`crop_move` 之后只剩 0 帧。

**`exports/fbx.py`** — 新增的二进制 FBX 7.4 写出器。手写容器格式，不依赖 Autodesk FBX SDK。产出单条骨骼层级 + 单个动画栈，可直接进 Maya 做 HumanIK 重定向。

**`demo/project_store.py`** — 项目存档底座：备份目录、`prune_backups(keep=5)`、空白基线写入、`KIMODO_PROJECTS_DIR` 环境变量支持。

**`demo/pose_library.py`** — 动作库运行时：扫描库目录、HTTP 端接收网页端的保存/应用请求、定时 `tick`。逐帧逻辑保证**打点帧号只读不改**。

**`demo/pose_library_panel.py`** — 动作库面板。

## 界面语言怎么切

「可视化」标签页最上方有一个 **Language** 下拉，选完立刻写入 `lang.json`，**重启 Kimodo 生效**（界面在启动时按语言一次性搭好，不支持运行中热切换）。

`lang.json` 放在 Kimodo 根目录（和 `projects/` 同级），内容就一行：

```json
{
  "lang": "zh"
}
```

`lang` 可取 `zh` / `en` / `ja` / `ru`，写错或文件缺失都按 `zh` 处理。想换位置就设环境变量 `KIMODO_LANG_FILE` 指向别的路径（比如多份包共用一份语言设置）。

## 动作库怎么用

把摆好的一个姿势存成 `.pose`，之后双击就能打到时间轴任意一帧，不用每次重摆。思路和 Maya 的 Studio Library 一样。

![动作库网格与选中态](docs/pose-library-grid.png)

左栏分类树，中间缩略图墙，右栏是选中条目的预览、名称、备注、来源帧号，以及「应用到指针所在帧 / 保存修改 / 删除 / 在资源管理器打开」；右下角是「新建 · 把当前帧存成 Pose」。

### 库放在哪

默认 `~/Kimodo/libraries`，换位置设环境变量 `KIMODO_POSE_LIBRARY`（见[环境变量](#环境变量)）。

```
libraries/
├── Kimodo-SOMA/             ← 分类，可以自己建
│   ├── 站立.pose/
│   │   ├── pose.json        ← 77 个关节的位置与旋转 + 来源信息
│   │   └── thumbnail.png    ← 保存时自动渲染的缩略图
│   └── 爬竖梯.pose/
└── _trash/                  ← 删除的条目前先移到这，不是真删
```

`pose.json` 里 `metadata` 记了 `name` / `comment` / `skeleton` / `frame`（从第几帧存的）/ `ctime` / `user`，`pose` 里是 `joints_pos` 和 `joints_rot` 各 77 组。

### 存一个姿势

两个入口，效果一样：

- 主页面「动作库」标签页：填分类 / 名称 / 备注，点「保存当前帧为 Pose」
- 网格窗口右下角「新建 · 把当前帧存成 Pose」

![动作库标签页](docs/pose-library-tab.png)

**存的是播放头当前那一帧**，不是整段动作。缩略图自动渲染，不用自己截图。

### 打点到时间轴

- **单击**卡片 = 选中，右栏显示预览和这个姿势的来历（第几帧、什么骨架、什么时候存的）
- **双击**卡片 = 直接把这个姿势打到**时间轴指针所在的那一帧**，并替换该帧的角色姿势
- 也可以选中后点「应用到指针所在帧」，两者走同一段逻辑

改名或改备注后点「保存修改」。「删除」会移进 `_trash/`，反悔了直接拷回去。

### 几个行为细节

- **帧号只读不改。** 指针在第几帧就打第几帧，即使超出当前动作长度也不会被挪到末尾。早期版本为了"看起来成功"把帧号钳到最后一帧，结果所有打点都挤在同一帧，现在不会了。
- 当前会话**还没有动作**时，打点仍会写入约束关键帧，但角色身上看不出变化——得先有动作才谈得上替换。
- 动作只到第 N 帧、指针却在 N 之后时，会明确提示这一帧没有动作可替换。
- 每个骨架第一次进库时会自动补一条 **A-Pose**，当回正基准用。

### 搜索和分类

搜索框跨所有分类匹配名称和备注，清空后回到当前分类。左上「＋ 新建 ▾」里可以新建文件夹，或直接从这里存姿势。

## 两个 `.bak` 文件是干什么的

`demo/ui_zh.py.bak` 和 `demo/ui_en.py.bak` 是**旧版启动器**留下的语言母本：老启动器切中英文时，会用对应的 `.bak` 覆盖 `ui.py`。

这条路径已经废弃。`ui.py` 现在是 22 行的调度器，按 `lang.json` 加载 `ui_zh` / `ui_en` / `ui_ja` / `ui_ru`，而两份 `.bak` 和 `ui.py` 内容完全相同——拷哪一份过来都没有区别。新版启动器也不再碰这些文件，直接读写 `lang.json`。

`.bak` 只是留个兼容，删掉不影响任何功能。`config_zh.py.bak` / `config_en.py.bak` 同理。

如果你不用启动器、直接跑 `python -m kimodo.demo`，这些 `.bak` 完全可以忽略。

## 安装

前提：本地已有一份能跑的 Kimodo（含 `.venv` 和 `models`），本仓库只覆盖 demo 层源码。

1. 备份目标机上的同名文件。
2. 把 `kimodo/` 下的三个目录按原路径覆盖到 Kimodo 根目录下。
3. 重启 Kimodo。

首次启动会在 Kimodo 根目录生成 `lang.json`（默认 `zh`）。想换语言，去「可视化」标签页顶部的 **Language** 下拉选，或者直接改这个文件。

`deploy/` 下有两个脚本可以代劳（会先按时间戳备份）：

- `安装到本地.bat` — 双击，自动找同级的 Kimodo 目录并覆盖
- `部署.py` — 手动指定 Kimodo 根目录

```bat
部署.py --kimodo-root "D:\Kimodo\kimodo" --dry-run   # 先看会改哪些文件
部署.py --kimodo-root "D:\Kimodo\kimodo"             # 真正覆盖
```

## 本地启动器（可选）

`launcher/` 是离线发行包用的图形壳，tkinter 写的，约 1500 行。

**它不是独立工具。** 启动器只负责「检查环境 → 起进程 → 开浏览器」，自己不含模型和运行时。前提是它所在的目录已经是一份完整离线包：

```
Kimodo离线包\
├─ .venv\              # 虚拟环境（启动器第一件事就是找它）
├─ python\             # 独立 Python 运行时
├─ models\hub\         # 模型权重，约 50 GB
├─ kimodo\             # demo 源码
├─ libraries\          # 动作库
├─ launcher\           # 本目录（可选，放不放都能跑）
├─ kimodo_launcher.py  # 源码运行方式需要
└─ Kimodo启动器.exe     # 打包产物，放根目录
```

### 三个文件

| 文件 | 用途 |
| --- | --- |
| `kimodo_launcher.py` | 启动器源码 |
| `start_kimodo.bat` | 不打包，直接用 `.venv` 跑源码 |
| `打包启动器.bat` | 用 PyInstaller 生成 `Kimodo启动器.exe` |

把 `launcher` 文件夹放进离线包根目录，然后任选一种启动：

- 双击 `launcher\start_kimodo.bat`（需要有 `.venv`）
- 双击根目录的 `Kimodo启动器.exe`

### 三块自检

![启动器界面：Python 依赖与必需模型全绿，状态为「未启动」，状态下方显示显卡型号与显存余量，右下角启动按钮可用](docs/launcher-main.png)

| 区块 | 检查什么 | 不通过会怎样 |
| --- | --- | --- |
| Python 依赖 | 用 venv 的 python 逐个 import：torch / transformers / huggingface_hub / viser / numpy / scipy | 启动按钮保持灰色 |
| 系统依赖 | Node.js ≥ 20（只影响前端构建） | 标黄警告，不影响启动 |
| 必需模型 | 5 个 HF 缓存目录存在，且体积达到下限 | 启动按钮保持灰色 |

**启动按钮什么时候能点**：Python 依赖全绿 **且** 5 个必需模型全绿。任一不满足，按钮就是灰的——这是刻意设的硬门槛，不是 bug。

模型检查路径是 `~/.cache/huggingface/hub/models--<org>--<name>`，体积低于标称值的 90% 判为「不完整」。

### 计算设备状态

状态行下面多了一行灰色小字，告诉你这台机器现在是不是在用显卡：

- **未启动时**：调 `nvidia-smi` 读显卡型号和「已用 / 总量」。空闲显存低于 1.5 GB 时标橙，并提示先关掉占显存的程序。SOMA 模型本身约 1.5 GB，低于这个数就容易 OOM。
- **运行中**：读根目录 `kimodo_log.txt` 开头的 `Using device:`，显示 `cuda:0` 或 `cpu`。如果是 `cpu` 会标橙——说明 torch 是纯 CPU 版，或者驱动/CUDA 不可用，速度会差十几倍。
- **没有 NVIDIA 卡**：显示「未检测到 NVIDIA 显卡」，不影响启动。
- 每 15 秒刷一次，启动后才读日志，所以点「启动 Kimodo」后会从显卡信息切换到实际设备。

这一行是**只读**的，不能切换。设备由 PyTorch 自己判断：`torch.cuda.is_available()` 为真就走 GPU，否则回落 CPU。

想把 CPU 换成 GPU，只需把 torch 换成 CUDA 版，启动器一行都不用改：

```bat
.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall ^
  torch torchvision --index-url https://download.pytorch.org/whl/cu126
```

Turing 架构（RTX 20 系、GTX 16 系）只能用 cu126，别装 cu130——CUDA 13 已弃用 sm_75。装完 `PyTorch` 那行会显示 `2.14.1+cu126`，下一步启动就会看到 `cuda:0`。国内直连 `download.pytorch.org` 约 100 KB/s，2.6 GB 要下几小时，建议先到阿里云 `mirrors.aliyun.com/pytorch-wheels/cu126/` 下 whl 再本地装。

### 界面语言

「启动选项」里有一个语言下拉：**中文 / English / 日本語 / Русский**。选完立即重建界面，不需要重启。

![英文界面：标题为 Kimodo Launcher，依赖与模型行全部英文，语言下拉显示 English](docs/launcher-en.png)

启动器自身的界面只做了中英两套，但下拉管的是**全部四个语言**：

| 选择 | 启动器界面 | Kimodo 网页 |
| --- | --- | --- |
| 中文 | 中文 | 中文 |
| English | English | English |
| 日本語 | English，旁边一行提示 | 日本語 |
| Русский | English，旁边一行提示 | Русский |

写入的是包根 `lang.json`，和网页「可视化」标签页里的 **Language** 下拉是同一个文件，改哪边都一样。选日/俄时下拉右侧会提示「启动器暂无日文界面，以英文显示」，其余功能照常。

正在下载或安装模型时下拉会被拒绝：切语言要重建整屏控件，会把进行中的那一行状态弄丢。

中文界面的样子见上面「三块自检」那张图。

### 按钮

| 按钮 | 行为 |
| --- | --- |
| 启动 Kimodo | 起 `.venv\Scripts\kimodo_demo.exe`，环境里带 `TEXT_ENCODER_DEVICE=cpu`、`HF_HUB_OFFLINE=1`，输出写根目录 `kimodo_log.txt` |
| 停止服务 | 按镜像名清 `kimodo_demo.exe`，再按包目录前缀清理残留进程 |
| 刷新检测 | 重跑三块自检 |
| 检查模型更新 | 联网比对远端 sha，要 HF token（读 `~/.cache/huggingface/token`） |
| 一键安装缺失项 | 缺什么装什么 |
| 文件夹快捷入口 | 根目录 / 自定义节点 / 输入内容 / 输出动作 |

路径由 `sys.executable`（打包后）或 `__file__`（源码运行）推导，启动器内部没有写死盘符。但包里有几处不是它管的，见下一节。

### 打包 exe

```bat
launcher\打包启动器.bat
```

产出 `dist\Kimodo启动器.exe`（约 11.8 MB），拷到包根目录即可。脚本优先用 `.venv\Scripts\python.exe`，没有就退回系统 `python`；PyInstaller 缺失时会直接告诉你该装什么。

`dist/`、`build/`、`*.spec` 都在 `.gitignore` 里——exe 属于现打包的产物，不放版本库。

### 移动离线包之后要改哪四处

启动器能跟着目录走，但离线包里**有四处存的是绝对路径**，整体移动后会失效。典型症状：启动按钮变灰、批处理一闪而过、控制台报 `No Python at ...`。

| 位置 | 改什么 |
| --- | --- |
| `.venv\pyvenv.cfg` | `home`、`executable`、`command` 三行换成新路径 |
| `.venv\Scripts\*.exe` | 每个 console-script exe 开头带 `#!<python路径>`，改成新路径；`python.exe` / `pythonw.exe` 除外，它们是真解释器 |
| `.venv\Lib\site-packages\kimodo_portable.pth` | 换成新包根下的 `kimodo` 目录 |
| `~\.cache\huggingface\hub\models--*` | 若是指向 `models\hub` 的目录联接，要重指到新路径 |

第四项最容易漏：联接本身不占空间，`Get-ChildItem` 也照样列得出来，但目标一断，启动器就判「模型未下载」。查法：

```powershell
Get-ChildItem "$env:USERPROFILE\.cache\huggingface\hub" -Force |
  Select-Object Name, LinkType, Target
```

`LinkType` 是 `Junction` 且 `Target` 指向已不存在的目录，就是断了。修复是 `cmd /c mklink /J <链接路径> <新目标>`——先删旧链接，再建新链接。

## 环境变量

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `KIMODO_PROJECTS_DIR` | 项目存档根目录 | `<Kimodo 根>/projects` |
| `KIMODO_POSE_LIBRARY` | 动作库根目录 | `~/Kimodo/libraries` |
| `KIMODO_LANG_FILE` | 界面语言状态文件 | `<Kimodo 根>/lang.json` |

改这几个变量可以把测试数据、动作库和你自己的项目隔离开。第一次使用动作库时，建议先设 `KIMODO_POSE_LIBRARY` 指向你打算存放 `.pose` 的目录，否则会落到用户主目录下的 `Kimodo/libraries`。

**换机器部署时最容易漏的一步**：`libraries/` 里的 `.pose` 是独立数据，不在仓库里，也不在 `deploy/` 的覆盖清单里。只部署代码的话，那台机器的动作库是空的——界面一切正常、不报错，就是没动作。要带走动作，把整个 `libraries` 文件夹拷过去并让 `KIMODO_POSE_LIBRARY` 指过去：

```bat
setx KIMODO_POSE_LIBRARY "D:\Kimodo\libraries"
```

`LIB_ROOT` 在模块导入时求值一次，所以改完环境变量**必须重启 Kimodo**；用启动器的话，先设变量再双击启动器。详细步骤见仓库根的 `安装说明.txt`。

## 已知限制

- 时间轴**不支持拖动片段块**。上游 viser 前端的 `Timeline.tsx` 只实现了五种手势（末尾追加 / 拖接缝缩放 / Shift 拆分 / 右键合并 / 右键删除），片段换位只能靠本仓库右侧的按钮。
- 片段的中间块无法直接拖右边缘改时长，只有最后一块可以；中间块靠「在后面插入」+ 删除重建。
- 生成是**整段一次性**的：`generation.generate()` 一次算完整条动作，没有分段独立生成再拼接的接口。所以调完片段顺序，动作必须重新生成才会跟着变。
- 打点帧号超出当前动作长度时，关键帧照打，姿势不会立即替换（重新生成后生效）。这是刻意的：早期版本为了让替换"看起来成功"而悄悄改了帧号，反而让打点位置乱跳。
- 界面语言**不能在运行中热切换**，选完要重启 Kimodo。原因是界面在启动时一次性搭好，四个标签页和几十个回调都绑在当时的语言上，热切换得整体重建并重新挂事件，收益不大、风险不低。
- 日/俄两版的「说明」标签页里，**章节标题是日文/俄文，正文步骤仍是英文**。正文里的按钮名（`Enter Editing Mode`、`Clear All Constraints`）本来就印在界面上，保留英文反而对得上号。
- 「动作库」标签页内部（`pose_library_panel.py` 与 `pose_library.py` 内嵌的 HTML）仍是中文，没有跟着四语切换。它是独立的小面板，工作量另算。

## 许可与归属

本仓库基于 [nv-tlabs/kimodo](https://github.com/nv-tlabs/kimodo) 修改，遵循 Apache-2.0。

- `LICENSE` — 上游许可证原文，未改动
- `ATTRIBUTIONS.MD` — 上游归属声明，未改动
- `NOTICE.md` — 本仓库相对上游的修改说明

按 Apache-2.0 第 4 条，分发时需保留上述文件并标明修改。