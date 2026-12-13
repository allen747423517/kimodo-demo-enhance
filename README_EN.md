# Kimodo Demo Enhance

A community patch set for Kimodo's local demo UI (`kimodo/demo`). This is **not** a fork of Kimodo and contains no model weights.

Upstream: [nv-tlabs/kimodo](https://github.com/nv-tlabs/kimodo) · License: Apache-2.0

[简体中文](README.md) | English

---

## What problems this solves

Upstream's demo page (viser) can generate motion and accept constraints, but day-to-day use is missing a few things:

| Gap | What this repo does |
| --- | --- |
| Close the page and your prompts, constraints and motion are gone | Autosaves to `projects/_autosave`, restores on next open; manual named project archive alongside |
| Restarting from an empty scene means deleting constraints by hand | "New blank project" button — backs up first, then clears |
| Editing one prompt means recomputing the whole take, disturbing parts you were happy with | "Recompute outside locked range" — only the selected span changes |
| Frequently used poses have to be re-posed every session | Pose library: save a pose as `.pose`, double-click to stamp it at the playhead frame |
| Reordering generated segments means deleting and re-adding | Segment toolbar: move up / move down / insert after / delete, with a set duration for new segments |
| Maya and MotionBuilder do not read BVH | Zero-dependency binary FBX 7.4 export (plain `struct` + `zlib`, no Autodesk SDK) |
| Multi-segment generation throws `RuntimeError: cannot reshape tensor of 0 elements` when a segment has no keyframes | Empty constraints are skipped safely on every write path |
| The UI ships with only Chinese and English; Japanese/Russian users are stuck with English | Language dropdown in **Visualize**: four complete UIs (zh / en / ja / ru) |

## Screenshots

<p>
<img src="docs/project-panel.png" width="240" alt="Project archive panel">
<img src="docs/new-blank-project.png" width="240" alt="New blank project">
<img src="docs/segment-order.png" width="240" alt="Segment reordering">
</p>

Left: project archive panel (save / open / delete / auto-restore / new blank project) · Middle: automatic backup before clearing · Right: segment toolbar with "new segment duration"

Four-language UI (the language dropdown sits at the top of the **Visualize** tab):

<p>
<img src="docs/lang-switch-zh.png" width="240" alt="Chinese UI">
<img src="docs/lang-switch-ja.png" width="240" alt="Japanese UI">
<img src="docs/lang-switch-ru.png" width="240" alt="Russian UI">
</p>

Chinese / 日本語 / Русский. The English UI keeps upstream's wording, so it is not screenshotted separately.

Pose library (left: thumbnail wall with selection; right: the save entry on the **Pose Library** tab):

<p>
<img src="docs/pose-library-grid.png" width="470" alt="Pose library grid">
<img src="docs/pose-library-tab.png" width="490" alt="Pose library tab">
</p>

## Changelist

Relative to upstream `main`:

| File | Kind | Lines | Notes |
| --- | --- | ---: | --- |
| `kimodo/demo/ui.py` | rewritten | 22 | Language dispatcher; loads one of the four modules below based on `lang.json` |
| `kimodo/demo/ui_zh.py` | new | 4,025 | Chinese UI = upstream's 3,255 lines + this repo's enhancements + language dropdown |
| `kimodo/demo/ui_en.py` | new | 4,025 | English UI, same structure |
| `kimodo/demo/ui_ja.py` | new | 4,025 | Japanese UI |
| `kimodo/demo/ui_ru.py` | new | 4,025 | Russian UI |
| `kimodo/demo/_lang.py` | new | 68 | Reads and writes `lang.json`, decides which UI to load |
| `kimodo/demo/_docs.py` | new | 370 | Quick Start and Help-page copy in four languages |
| `kimodo/demo/config.py` | modified | 73 | Configuration only; help text moved to `_docs.py` |
| `kimodo/demo/app.py` | modified | 710 | Four mount points (restore / flush / tick / constraints) |
| `kimodo/demo/project_store.py` | new | 452 | Project archive foundation |
| `kimodo/demo/pose_library.py` | new | 1,020 | Pose library runtime |
| `kimodo/demo/pose_library_panel.py` | new | 44 | Pose library panel |
| `kimodo/motion_rep/conditioning.py` | modified | 112 | Empty-constraint fix |
| `kimodo/exports/__init__.py` | modified | 69 | Registers the FBX exporter |
| `kimodo/exports/fbx.py` | new | 698 | Binary FBX 7.4 writer |

`launcher/` is a new directory outside the `kimodo/` diff — a GUI launcher for the offline package, see [Local launcher](#local-launcher-optional).

The UI translation covers all 144 Chinese strings in `ui.py` (including concatenated fragments and static parts inside f-strings). In the Japanese and Russian builds, **control labels, buttons, tooltips and error toasts are fully localized**; technical parameter names that were already English upstream (`Model FPS`, `Playback Speed`, `Camera FOV`) stay English.

### What each file changed

**`demo/app.py`** — four mount points, nothing else touched:

1. `import pose_library, project_store`
2. After the session is ready, `project_store.maybe_restore(...)` brings back the previous session
3. On client disconnect, `project_store.flush(...)` so a page refresh does not lose state
4. Every frame the main loop calls `pose_library.tick()` and `project_store.tick()` (each wrapped in its own `try/except`, so a failure never breaks generation)
5. `_model_constraints_lst` attaches the one-shot "outside locked range" constraint to the current generation and clears it afterwards

**`demo/ui.py`** — from a 3,255-line UI implementation down to a 22-line dispatcher: read `lang.json`, then `from .ui_<lang> import *`. The four implementations are independent; editing one language cannot break the others.

**`demo/ui_zh.py` / `ui_en.py` / `ui_ja.py` / `ui_ru.py`** — complete UI implementations, each with all four tabs, the project panel, the segment toolbar, the pose library entry and the partial-recompute controls. The only addition is the language dropdown at the top of the **Visualize** tab.

**`demo/config.py`** — configuration constants only. The hard-coded Chinese help text moved to `_docs.py` and is now looked up by language.

**`motion_rep/conditioning.py`** — the empty-constraint fix. Three early returns:

- `get_unique_index_and_data` (`indices.numel() == 0`)
- `write_frames` (`len(frame_idx) == 0`)
- `write_joints` (`pair_indices.numel() == 0`)

Typical trigger: during multi-segment generation, one segment's window contains no keyframes at all, leaving 0 frames after `crop_move`.

**`exports/fbx.py`** — a new binary FBX 7.4 writer. The container format is hand-written; no Autodesk FBX SDK. It emits a single skeleton hierarchy plus one animation stack, ready for HumanIK retargeting in Maya.

**`demo/project_store.py`** — project archive foundation: backup directory, `prune_backups(keep=5)`, blank baseline write-out, `KIMODO_PROJECTS_DIR` environment variable support.

**`demo/pose_library.py`** — pose library runtime: scans the library directory, serves save/apply requests from the web UI over HTTP, and runs a periodic `tick`. The per-frame logic guarantees the **stamp frame number is read-only**.

**`demo/pose_library_panel.py`** — pose library panel.

## Switching UI language

There is a **Language** dropdown at the top of the **Visualize** tab. Picking a value writes `lang.json` immediately and **takes effect after restarting Kimodo** (the UI is built once at startup per language; no hot switching at runtime).

`lang.json` lives in the Kimodo root (next to `projects/`) and holds a single line:

```json
{
  "lang": "zh"
}
```

`lang` accepts `zh` / `en` / `ja` / `ru`; anything invalid or a missing file falls back to `zh`. To keep the setting somewhere else, point the `KIMODO_LANG_FILE` environment variable at another path (useful when several packages share one language setting).

## Using the pose library

Save a posed character as a `.pose` file, then double-click it later to stamp it onto any frame of the timeline instead of re-posing. Same idea as Maya's Studio Library.

![Pose library grid with a selection](docs/pose-library-grid.png)

Category tree on the left, thumbnail wall in the middle, and on the right the selected entry's preview, name, comment, source frame, plus "Apply to playhead frame / Save changes / Delete / Open in explorer". Bottom right: "New · save current frame as Pose".

### Where the library lives

Defaults to `~/Kimodo/libraries`. To change it, set `KIMODO_POSE_LIBRARY` (see [Environment variables](#environment-variables)).

```
libraries/
├── Kimodo-SOMA/             ← categories, create your own
│   ├── 站立.pose/
│   │   ├── pose.json        ← positions and rotations of 77 joints + provenance
│   │   └── thumbnail.png    ← rendered automatically on save
│   └── 爬竖梯.pose/
└── _trash/                  ← deleted entries land here first, not really deleted
```

Inside `pose.json`, `metadata` records `name` / `comment` / `skeleton` / `frame` (which frame it was saved from) / `ctime` / `user`, while `pose` holds 77 entries each of `joints_pos` and `joints_rot`.

### Saving a pose

Two entry points, identical result:

- **Pose Library** tab on the main page: fill in category / name / comment, click "Save current frame as Pose"
- "New · save current frame as Pose" at the bottom right of the grid window

![Pose library tab](docs/pose-library-tab.png)

**It saves the frame under the playhead**, not the whole take. Thumbnails render automatically — no manual screenshots.

### Stamping onto the timeline

- **Single click** a card to select it; the right column shows a preview and where the pose came from (which frame, which skeleton, when it was saved)
- **Double click** a card to stamp that pose onto **the frame the timeline playhead is on**, replacing the character's pose at that frame
- You can also select and then click "Apply to playhead frame" — same code path

Rename or edit the comment, then click "Save changes". "Delete" moves the entry to `_trash/`; copy it back if you change your mind.

### Behaviour details

- **The frame number is read-only.** Whatever frame the playhead is on is the frame that gets stamped — it is never moved to the end, even if it exceeds the current motion length. An early version clamped the frame to the last one to make the operation "look successful", which piled every stamp onto the same frame. That no longer happens.
- When the current session **has no motion yet**, stamping still writes constraint keyframes, but you will not see a change on the character — there has to be motion before a replacement means anything.
- If the motion ends at frame N and the playhead is past N, you get an explicit message that there is no motion at that frame to replace.
- The first time a skeleton enters the library, an **A-Pose** entry is added automatically as a neutral reference.

### Search and categories

The search box matches names and comments across all categories; clearing it returns to the current category. "＋ New ▾" at the top left creates a folder, or saves a pose directly from there.

## What are the two `.bak` files for

`demo/ui_zh.py.bak` and `demo/ui_en.py.bak` are language masters left behind by an **older launcher**: that launcher switched between Chinese and English by copying the corresponding `.bak` over `ui.py`.

That path is dead. `ui.py` is now a 22-line dispatcher that loads `ui_zh` / `ui_en` / `ui_ja` / `ui_ru` according to `lang.json`, and both `.bak` files are byte-identical to `ui.py` — copying either one changes nothing. The current launcher does not touch these files at all; it reads and writes `lang.json` directly.

The `.bak` files are kept only for compatibility and can be deleted without affecting any functionality. The same goes for `config_zh.py.bak` / `config_en.py.bak`.

If you skip the launcher and run `python -m kimodo.demo` yourself, these `.bak` files can be ignored entirely.

## Installation

Prerequisite: a working Kimodo installation locally (with `.venv` and `models`). This repo only replaces demo-layer source.

1. Back up the same-named files on the target machine.
2. Copy the three directories under `kimodo/` over the Kimodo root, preserving paths.
3. Restart Kimodo.

The first launch creates `lang.json` in the Kimodo root (default `zh`). To change the language, use the **Language** dropdown at the top of the **Visualize** tab, or edit that file directly.

Two scripts in `deploy/` do this for you (timestamped backups first):

- `安装到本地.bat` — double-click; finds the sibling Kimodo directory and overwrites
- `部署.py` — specify the Kimodo root explicitly

```bat
部署.py --kimodo-root "D:\Kimodo\kimodo" --dry-run   # preview which files change
部署.py --kimodo-root "D:\Kimodo\kimodo"             # actually overwrite
```

## Local launcher (optional)

`launcher/` is the GUI shell used by the offline distribution package, written in tkinter, roughly 1,500 lines.

**It is not a standalone tool.** The launcher only does "check environment → start process → open browser". It ships no models and no runtime. It assumes the directory it sits in is already a complete offline package:

```
Kimodo离线包\
├─ .venv\              # virtual environment (the first thing the launcher looks for)
├─ python\             # standalone Python runtime
├─ models\hub\         # model weights, about 50 GB
├─ kimodo\             # demo source
├─ libraries\          # pose library
├─ launcher\           # this directory (optional; works either way)
├─ kimodo_launcher.py  # needed when running from source
└─ Kimodo启动器.exe     # build output, lives in the root
```

### The three files

| File | Purpose |
| --- | --- |
| `kimodo_launcher.py` | Launcher source |
| `start_kimodo.bat` | Runs the source with `.venv` directly, no build step |
| `打包启动器.bat` | Builds `Kimodo启动器.exe` with PyInstaller |

Drop the `launcher` folder into the offline package root, then start it either way:

- Double-click `launcher\start_kimodo.bat` (needs `.venv`)
- Double-click `Kimodo启动器.exe` in the root

### Three self-checks

![Launcher window: Python dependencies and required models all green, status "not running", GPU model and free VRAM shown below the status, start button enabled at bottom right](docs/launcher-main.png)

| Block | What it checks | If it fails |
| --- | --- | --- |
| Python dependencies | Imports via the venv python: torch / transformers / huggingface_hub / viser / numpy / scipy | Start button stays grey |
| System dependencies | Node.js ≥ 20 (affects frontend build only) | Yellow warning, does not block startup |
| Required models | 5 HF cache directories exist and meet a minimum size | Start button stays grey |

**When the start button becomes clickable**: all Python dependencies green **and** all 5 required models green. Otherwise the button is grey — that is a deliberate hard gate, not a bug.

Model paths are `~/.cache/huggingface/hub/models--<org>--<name>`; anything below 90% of the nominal size is reported as "incomplete".

### Compute device status

A small grey line under the status row tells you whether this machine is actually using the GPU:

- **Before starting**: reads `nvidia-smi` for the GPU model and "used / total". If free VRAM is below 1.5 GB the line turns orange and suggests closing VRAM-heavy programs. The SOMA model alone needs about 1.5 GB, so below that OOM becomes likely.
- **While running**: reads the `Using device:` line at the top of `kimodo_log.txt` in the root and shows `cuda:0` or `cpu`. `cpu` is flagged orange — it means torch is the CPU-only build, or the driver/CUDA is unavailable, and speed drops by more than an order of magnitude.
- **No NVIDIA card**: shows "no NVIDIA GPU detected", does not block startup.
- Refreshes every 15 seconds; the log is only read after startup, so the line switches from GPU info to the actual device once you click "Start Kimodo".

This line is **read-only** and cannot be toggled. The device is decided by PyTorch itself: GPU when `torch.cuda.is_available()` is true, otherwise CPU.

To move from CPU to GPU, just install the CUDA build of torch — the launcher needs no change:

```bat
.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall ^
  torch torchvision --index-url https://download.pytorch.org/whl/cu126
```

Turing architectures (RTX 20 series, GTX 16 series) only work with cu126 — do not install cu130, since CUDA 13 dropped sm_75. After installing, the `PyTorch` row shows `2.14.1+cu126` and the next start reports `cuda:0`. Direct downloads from `download.pytorch.org` run at about 100 KB/s in mainland China, i.e. hours for 2.6 GB; grab the wheels from the Aliyun mirror `mirrors.aliyun.com/pytorch-wheels/cu126/` and install locally instead.

### Interface language

There is a language dropdown under **Launch options**: **中文 / English / 日本語 / Русский**. Changing it rebuilds the window immediately; no restart needed.

![English launcher UI: title "Kimodo Launcher", dependency and model rows in English, language dropdown showing English](docs/launcher-en.png)

The launcher's own UI is built in Chinese and English only, but the dropdown controls **all four languages**:

| Selection | Launcher UI | Kimodo web UI |
| --- | --- | --- |
| 中文 | Chinese | Chinese |
| English | English | English |
| 日本語 | English, with a hint line | Japanese |
| Русский | English, with a hint line | Russian |

The value is written to `lang.json` in the package root — the same file the **Language** dropdown in the **Visualize** tab uses, so either place works. Selecting Japanese or Russian shows "no Japanese UI in the launcher yet, displaying English" next to the dropdown; everything else works normally.

The dropdown is refused while a model download or install is in progress: switching languages rebuilds every widget on screen and would lose the state of the running row.

The Chinese UI is shown in the screenshot under [Three self-checks](#three-self-checks) above.

### Buttons

| Button | Behaviour |
| --- | --- |
| Start Kimodo | Launches `.venv\Scripts\kimodo_demo.exe` with `TEXT_ENCODER_DEVICE=cpu` and `HF_HUB_OFFLINE=1` in the environment; output goes to `kimodo_log.txt` in the root |
| Stop server | Kills `kimodo_demo.exe` by image name, then cleans up leftover processes by package-directory prefix |
| Re-check | Re-runs the three self-checks |
| Check model updates | Compares remote shas online; needs an HF token (read from `~/.cache/huggingface/token`) |
| Install missing | Installs whatever is missing |
| Folder shortcuts | Root / custom nodes / input content / output motion |

Paths are derived from `sys.executable` (packaged) or `__file__` (running from source); no drive letters are hard-coded inside the launcher. A few things in the package are outside its control — see the next section.

### Building the exe

```bat
launcher\打包启动器.bat
```

Produces `dist\Kimodo启动器.exe` (about 11.8 MB); copy it to the package root. The script prefers `.venv\Scripts\python.exe` and falls back to the system `python`; if PyInstaller is missing it tells you what to install.

`dist/`, `build/` and `*.spec` are all in `.gitignore` — the exe is a build artifact and is not tracked.

### Four places to fix after moving the offline package

The launcher follows its directory, but **four things inside the package store absolute paths** and break when the whole folder moves. Typical symptoms: the start button turns grey, batch files flash and close, the console reports `No Python at ...`.

| Location | What to change |
| --- | --- |
| `.venv\pyvenv.cfg` | Update `home`, `executable` and `command` to the new path |
| `.venv\Scripts\*.exe` | Each console-script exe starts with `#!<python path>`; update it. `python.exe` / `pythonw.exe` are real interpreters and stay untouched |
| `.venv\Lib\site-packages\kimodo_portable.pth` | Point at the `kimodo` directory under the new package root |
| `~\.cache\huggingface\hub\models--*` | If these are directory junctions into `models\hub`, repoint them to the new path |

The fourth one is the easiest to miss: a junction takes no space and `Get-ChildItem` lists it happily, but once the target is gone the launcher reports "model not downloaded". To check:

```powershell
Get-ChildItem "$env:USERPROFILE\.cache\huggingface\hub" -Force |
  Select-Object Name, LinkType, Target
```

A `LinkType` of `Junction` whose `Target` no longer exists is broken. Fix it with `cmd /c mklink /J <link path> <new target>` — delete the old link first, then create the new one.

## Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `KIMODO_PROJECTS_DIR` | Project archive root | `<Kimodo root>/projects` |
| `KIMODO_POSE_LIBRARY` | Pose library root | `~/Kimodo/libraries` |
| `KIMODO_LANG_FILE` | UI language state file | `<Kimodo root>/lang.json` |

These let you keep test data, your pose library and your own projects separate. On first use of the pose library, set `KIMODO_POSE_LIBRARY` to the directory where you intend to keep `.pose` files, otherwise they land in `Kimodo/libraries` under your home directory.

**The easiest thing to forget when moving to another machine**: the `.pose` files in `libraries/` are independent data — they are not in the repo and not in `deploy/`'s overwrite list. Deploy only the code and that machine's pose library is empty: the UI looks fine, nothing errors, there are simply no poses. To bring them along, copy the whole `libraries` folder and point `KIMODO_POSE_LIBRARY` at it:

```bat
setx KIMODO_POSE_LIBRARY "D:\Kimodo\libraries"
```

`LIB_ROOT` is evaluated once at module import, so after changing the environment variable you **must restart Kimodo**; with the launcher, set the variable first and then double-click the launcher. Step-by-step instructions are in `安装说明.txt` in the repo root.

## Known limitations

- The timeline **does not support dragging segment blocks**. Upstream's viser frontend (`Timeline.tsx`) implements exactly five gestures (append at end / drag the seam to rescale / Shift to split / right-click to merge / right-click to delete), so reordering goes through the buttons on the right side of this repo instead.
- Middle segments cannot be resized by dragging their right edge — only the last one can. For middle segments, use "insert after" plus delete and rebuild.
- Generation is **one shot for the whole take**: `generation.generate()` computes the entire motion in a single pass, with no API for generating segments independently and splicing them. So after reordering segments the motion must be regenerated before it follows the new order.
- When the stamp frame exceeds the current motion length, the keyframe is still written but the pose is not replaced immediately (it takes effect after regeneration). This is deliberate: an early version silently clamped the frame number to make the replacement "look successful", which made stamps land in the wrong place.
- UI language **cannot be switched at runtime**; a restart is required. The UI is built once at startup and its four tabs plus dozens of callbacks are bound to that one language; hot switching would mean rebuilding everything and reattaching every handler, for little benefit and considerable risk.
- In the Japanese and Russian builds, the **Help tab has Japanese/Russian section headings but English body text**. The button names inside that text (`Enter Editing Mode`, `Clear All Constraints`) are printed on the UI in English anyway, so keeping them in English actually helps users find them.
- The **Pose Library** tab itself (`pose_library_panel.py` and the HTML embedded in `pose_library.py`) is still Chinese and does not follow the four-language switch. It is a separate small panel; translating it is a separate piece of work.

## License and attribution

This repo is based on [nv-tlabs/kimodo](https://github.com/nv-tlabs/kimodo) and follows Apache-2.0.

- `LICENSE` — upstream license text, unmodified
- `ATTRIBUTIONS.MD` — upstream attribution, unmodified
- `NOTICE.md` — description of this repo's modifications relative to upstream

Under Apache-2.0 section 4, redistribution must keep these files and state the modifications.