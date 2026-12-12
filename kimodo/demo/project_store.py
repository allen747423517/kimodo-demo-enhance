"""Kimodo 项目存档（会话持久化）。

解决的问题：Kimodo 网页每次刷新都会销毁服务端 ClientSession，提示词、关键帧约束、
已生成的动作全部丢失。本模块提供：

1. 项目目录：``<安装根>/projects/<项目名>/``（与 ``libraries`` 并列），内含
   ``meta.json`` + ``constraints.json`` + ``motion.npz``，格式与「示例」完全一致，
   因此可以直接复用示例加载链路还原。
2. 自动保存：``<安装根>/projects/_autosave/``，由 ``tick()`` 在主循环里按内容签名
   变化去抖写入（改动后约 2 秒落盘），页面刷新/关闭前最后一次改动也能留住。
3. 自动恢复：``maybe_restore()`` 在客户端建好会话后调用，把 ``_autosave`` 读回来。
4. 局部重算：``build_lock_constraints()`` 把「重算区间」之外的动作采样成模型级
   全帧约束，生成时锁死区间外，只有区间内重新推理。

本模块不依赖 viser；真正的写盘/读盘动作由 ``ui.py`` 注册到 ``PANELS`` 的回调完成
（那里才有 ``save_constraints`` / ``save_motion`` / ``load_example_from_path``）。
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Optional

AUTOSAVE_DIRNAME = "_autosave"
AUTOSAVE_LABEL = "上次自动保存"
PROJECT_FORMAT = "kimodo-demo-project"
PROJECT_FORMAT_VERSION = 1

# client_id -> {"snapshot": fn(dir, overwrite), "restore": fn(path), "params": fn(), "autosave": fn()}
PANELS: dict[int, dict] = {}

_STATE: dict[int, dict] = {}
_LOCK = threading.RLock()


# --------------------------------------------------------------------------- #
# 路径
# --------------------------------------------------------------------------- #
def install_root() -> Path:
    """Kimodo 安装根目录（``projects`` 的父目录）。

    源码布局：``<root>/kimodo/kimodo/demo/project_store.py`` → parents[3] 即 root。
    允许用环境变量 ``KIMODO_PROJECTS_DIR`` 直接指定 projects 目录（优先）。
    """
    env = os.environ.get("KIMODO_PROJECTS_DIR")
    if env:
        return Path(env).expanduser().resolve().parent
    here = Path(__file__).resolve()
    for candidate in (here.parents[3], here.parents[2]):
        if (candidate / "libraries").is_dir():
            return candidate
    return here.parents[3]


def projects_root() -> Path:
    env = os.environ.get("KIMODO_PROJECTS_DIR")
    root = Path(env).expanduser().resolve() if env else install_root() / "projects"
    root.mkdir(parents=True, exist_ok=True)
    return root


def autosave_dir() -> Path:
    path = projects_root() / AUTOSAVE_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


_BAD_CHARS = '<>:"/\\|?*'


def safe_name(name: str) -> str:
    """把用户输入的项目名变成安全的目录名。"""
    cleaned = "".join("_" if (c in _BAD_CHARS or ord(c) < 32) else c for c in (name or "")).strip(" .")
    return cleaned[:60] or "未命名项目"


def project_path(name: str) -> Path:
    return projects_root() / safe_name(name)


def is_within_projects(path: os.PathLike | str) -> bool:
    try:
        Path(path).resolve().relative_to(projects_root())
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# 读写
# --------------------------------------------------------------------------- #
def load_json(path: os.PathLike | str) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_json(path: os.PathLike | str, payload: dict) -> None:
    """原子写：先写 .tmp 再替换，避免刷新时读到半截文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def read_meta(path: os.PathLike | str) -> Optional[dict]:
    meta = load_json(Path(path) / "meta.json")
    if not meta:
        return None
    return meta


def list_projects() -> list[tuple[str, Path]]:
    """返回 [(展示名, 目录)]，按修改时间倒序；第一项是自动保存（若有）。"""
    root = projects_root()
    entries: list[tuple[float, str, Path]] = []
    auto = root / AUTOSAVE_DIRNAME
    if (auto / "meta.json").exists():
        try:
            ts = (auto / "meta.json").stat().st_mtime
        except OSError:
            ts = 0.0
        entries.append((ts, AUTOSAVE_LABEL, auto))
    for child in root.iterdir():
        if not child.is_dir() or child.name == AUTOSAVE_DIRNAME:
            continue
        meta_path = child / "meta.json"
        if not meta_path.exists():
            continue
        try:
            ts = meta_path.stat().st_mtime
        except OSError:
            ts = 0.0
        entries.append((ts, child.name, child))
    entries.sort(key=lambda x: x[0], reverse=True)
    return [(label, path) for _, label, path in entries]


def delete_project(path: os.PathLike | str) -> None:
    target = Path(path)
    if not is_within_projects(target) or target.resolve() == projects_root():
        raise ValueError(f"拒绝删除项目目录之外的内容: {target}")
    if not target.is_dir():
        raise FileNotFoundError(f"项目不存在: {target}")
    shutil.rmtree(target)


# --------------------------------------------------------------------------- #
# 注册与签名
# --------------------------------------------------------------------------- #
def register_panel(client_id: int, panel: dict) -> None:
    with _LOCK:
        PANELS[int(client_id)] = panel
        # 新会话先别自动保存：等 maybe_restore 决定「恢复」还是「以当前状态为基线」，
        # 否则空白会话会在恢复之前把上一次的存档覆盖掉。
        _STATE[int(client_id)] = {"sig": None, "last": 0.0, "checked": 0.0, "armed": False}


def _prime(client_id: int, session) -> None:
    """把当前状态记为基线并解锁自动保存。"""
    st = _STATE.setdefault(client_id, {"sig": None, "last": 0.0, "checked": 0.0, "armed": False})
    try:
        st["sig"] = signature(client_id, session)
    except Exception:
        st["sig"] = None
    st["last"] = time.time()
    st["armed"] = True


def get_panel(client_id: int) -> Optional[dict]:
    return PANELS.get(int(client_id))


def unregister_panel(client_id: int) -> None:
    with _LOCK:
        PANELS.pop(int(client_id), None)
        _STATE.pop(int(client_id), None)


def _motion_fingerprint(session) -> tuple:
    out = []
    for name, motion in list(session.motions.items()):
        try:
            total = float(motion.joints_pos.sum().item())
        except Exception:
            total = 0.0
        out.append((name, int(getattr(motion, "length", 0) or 0), round(total, 2)))
    return tuple(sorted(out))


def signature(client_id: int, session) -> tuple:
    """会话内容指纹：提示词、约束数量、动作、时长、模型、生成参数。"""
    prompts = ()
    try:
        prompts = tuple(
            sorted((p.text, int(p.start_frame), int(p.end_frame)) for p in session.client.timeline._prompts.values())
        )
    except Exception:
        prompts = ()
    tl = session.timeline_data or {}
    params = ()
    panel = get_panel(client_id)
    if panel and callable(panel.get("params")):
        try:
            params = tuple(panel["params"]())
        except Exception:
            params = ()
    return (
        session.model_name,
        round(float(session.cur_duration or 0.0), 4),
        prompts,
        len(tl.get("keyframes", {}) or {}),
        len(tl.get("intervals", {}) or {}),
        _motion_fingerprint(session),
        params,
    )


# --------------------------------------------------------------------------- #
# 自动保存 / 自动恢复 / 断开兜底
# --------------------------------------------------------------------------- #
def _snapshot(client_id: int, directory: os.PathLike | str, overwrite: bool = True) -> bool:
    panel = get_panel(client_id)
    if not panel or not callable(panel.get("snapshot")):
        return False
    panel["snapshot"](os.fspath(directory), overwrite)
    return True


def tick(demo, min_interval: float = 2.0, check_interval: float = 1.0) -> None:
    """主循环里调用：内容变了且超过去抖间隔就写一次 _autosave。

    ``check_interval`` 用来限制内容指纹的计算频率，避免每帧都算。
    """
    now = time.time()
    for client_id in list(getattr(demo, "client_sessions", {}).keys()):
        panel = get_panel(client_id)
        if not panel:
            continue
        try:
            if not panel.get("autosave_enabled", lambda: True)():
                continue
            session = demo.client_sessions.get(client_id)
            if session is None:
                continue
            st = _STATE.setdefault(client_id, {"sig": None, "last": 0.0, "checked": 0.0, "armed": False})
            if not st.get("armed"):
                continue
            if now - float(st.get("checked", 0.0)) < check_interval:
                continue
            st["checked"] = now
            sig = signature(client_id, session)
            if sig == st["sig"] and st["sig"] is not None:
                continue
            if now - float(st["last"]) < min_interval:
                continue
            _snapshot(client_id, autosave_dir(), True)
            st["sig"] = sig
            st["last"] = time.time()
        except Exception as exc:  # 自动保存绝不能拖垮主循环
            print(f"[project_store] 自动保存失败 (client {client_id}): {exc}")


def restore_snapshot(client_id: int, directory: os.PathLike | str) -> bool:
    panel = get_panel(client_id)
    if not panel or not callable(panel.get("restore")):
        return False
    panel["restore"](os.fspath(directory))
    return True


def maybe_restore(demo, client, delay: float = 1.2) -> None:
    """新会话就绪后，延迟一点把上次自动保存读回来。

    无论恢不恢复，都会把当前状态记为基线（``_prime``）后才允许自动保存，
    这样空白会话不会在恢复之前把上一次的存档覆盖掉。
    """
    client_id = client.client_id
    panel = get_panel(client_id)
    if not panel:
        return
    session = demo.client_sessions.get(client_id)
    auto = projects_root() / AUTOSAVE_DIRNAME
    has_snapshot = (auto / "meta.json").exists()
    try:
        want_restore = bool(panel.get("autorestore_enabled", lambda: False)()) and has_snapshot
    except Exception:
        want_restore = False

    if not want_restore:
        if session is not None:
            _prime(client_id, session)
        return

    def _run() -> None:
        try:
            if client_id not in demo.client_sessions:
                return
            restore_snapshot(client_id, auto)
            print(f"[project_store] 已自动恢复上次会话: {auto}")
        except Exception as exc:
            print(f"[project_store] 自动恢复失败: {exc}")
        finally:
            sess = demo.client_sessions.get(client_id)
            if sess is not None:
                _prime(client_id, sess)

    timer = threading.Timer(max(0.0, delay), _run)
    timer.daemon = True
    timer.start()


def flush(demo, client_id: int) -> None:
    """断开连接前兜底写一次（保留最后一次改动）。"""
    panel = get_panel(client_id)
    if not panel:
        return
    st = _STATE.get(client_id) or {}
    if not st.get("armed"):
        # 还没恢复/没建立基线：不要把空白会话写进存档
        unregister_panel(client_id)
        return
    try:
        if panel.get("autosave_enabled", lambda: False)():
            _snapshot(client_id, autosave_dir(), True)
    except Exception as exc:
        print(f"[project_store] 断开时保存失败: {exc}")
    finally:
        unregister_panel(client_id)


# --------------------------------------------------------------------------- #
# 局部重算：把区间外动作变成模型级约束
# --------------------------------------------------------------------------- #
def build_lock_constraints(session, model_skeleton, start_frame: int, end_frame: int, device: str, max_frames: int = 400):
    """返回 [FullBodyConstraintSet]，覆盖 [0, start) 与 (end, T) 的每一帧。

    这些约束不进入 viser 的约束轨道（不产生多余网格），直接挂在
    ``session.extra_model_constraints`` 上，由 ``compute_model_constraints_lst``
    一次性消费，因此只在本次生成生效。
    """
    import torch

    if not session.motions:
        return []
    motion = max(session.motions.values(), key=lambda m: int(getattr(m, "length", 0) or 0))
    joints_pos = motion.joints_pos
    joints_rot = motion.joints_rot
    total = int(joints_pos.shape[0])
    if total <= 0:
        return []

    start = max(0, int(start_frame))
    end = min(total - 1, int(end_frame))
    if end < start:
        return []

    indices = [i for i in range(total) if i < start or i > end]
    if not indices:
        return []

    step = 1
    if len(indices) > max_frames:
        step = max(1, int(round(len(indices) / max_frames)))
    indices = indices[::step]

    idx = torch.tensor(indices, dtype=torch.long, device=device)
    pos = joints_pos[idx].to(device=device, dtype=torch.float32)
    rot = joints_rot[idx].to(device=device, dtype=torch.float32)

    src_joints = int(pos.shape[1])
    try:
        target_joints = int(model_skeleton.nbjoints)
    except Exception:
        target_joints = src_joints
    if src_joints != target_joints:
        try:
            skel_slice = model_skeleton.get_skel_slice(session.skeleton)
            pos = pos[:, skel_slice]
            rot = rot[:, skel_slice]
        except Exception:
            raise ValueError(
                f"锁定时段失败：动作关节数 {src_joints} 与模型骨骼关节数 {target_joints} 不匹配"
            )

    from kimodo.constraints import FullBodyConstraintSet

    return [
        FullBodyConstraintSet(
            model_skeleton,
            idx,
            pos,
            rot,
        )
    ]

# --------------------------------------------------------------------------- #
# 新建空白项目：先备份，再清空
# --------------------------------------------------------------------------- #
BACKUP_PREFIX = "备份_"
BACKUP_KEEP = 5


def backup_dir() -> Path:
    """为「新建空白项目」生成一个备份目录：``projects/备份_YYYY-mm-dd_HH-MM-SS``。"""
    root = projects_root()
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    target = root / f"{BACKUP_PREFIX}{stamp}"
    n = 1
    while target.exists():
        n += 1
        target = root / f"{BACKUP_PREFIX}{stamp}_{n}"
    target.mkdir(parents=True, exist_ok=True)
    return target


def prune_backups(keep: int = BACKUP_KEEP) -> list:
    """只保留最近 ``keep`` 个自动备份，返回被删掉的目录名。"""
    root = projects_root()
    entries = []
    for child in root.iterdir():
        if not child.is_dir() or not child.name.startswith(BACKUP_PREFIX):
            continue
        try:
            entries.append((child.stat().st_mtime, child))
        except OSError:
            continue
    entries.sort(key=lambda item: item[0], reverse=True)
    removed = []
    for _, child in entries[max(0, int(keep)):]:
        try:
            shutil.rmtree(child)
            removed.append(child.name)
        except OSError as exc:
            print(f"[project_store] 清理旧备份失败 {child.name}: {exc}")
    return removed


def mark_baseline(client_id: int, session) -> None:
    """把当前状态记为自动保存基线（新建 / 恢复完成后调用）。"""
    _prime(client_id, session)

