# SPDX-License-Identifier: Apache-2.0
"""动作库 / Pose Library（Kimodo demo 附加模块，不属于上游代码）。

职责：
  1. 库的落盘结构（分类目录 + `<名称>.pose/` 条目，内含 pose.json 与 thumbnail.png）
  2. 缩略图生成（从关节位置画骨架正视图）
  3. 保存当前帧 / 把条目应用到播放头
  4. 浏览器网格页（Studio Library 风格：分类树 + 缩略图墙 + 右侧名称/备注）
  5. 与 demo 主线程之间的动作队列

设计要点见项目目录 `Kimodo动作库/动作库设计稿_v2.md`。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

FORMAT_VERSION = "1.0.0"
LIB_ROOT = Path(os.environ.get("KIMODO_POSE_LIBRARY") or r"E:\Ruanjian\Kimodo\libraries")
TRASH_DIRNAME = "_trash"
LOG_NAME = "_library.log"
CATEGORY_SEP = "/"
DEFAULT_CAT = "Kimodo-SOMA"
A_POSE_NAME = "A-pose"

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')


# ---------------------------------------------------------------- 基础工具

def library_root() -> Path:
    return Path(LIB_ROOT)


def ensure_layout() -> Path:
    root = library_root()
    root.mkdir(parents=True, exist_ok=True)
    (root / TRASH_DIRNAME).mkdir(exist_ok=True)
    (root / DEFAULT_CAT).mkdir(exist_ok=True)
    return root


def _log(text: str) -> None:
    try:
        root = library_root()
        root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(root / LOG_NAME, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (stamp, text))
    except Exception:
        pass


def safe_name(name: str, fallback: str = "Pose") -> str:
    name = (name or "").strip()
    name = _BAD_CHARS.sub("_", name)
    name = name.strip(" .")
    name = re.sub(r"\s+", " ", name)
    return name[:80] or fallback


def _rel(path: Path) -> str:
    return path.relative_to(library_root()).as_posix()


def _resolve(pid: str) -> Path:
    """把条目 id 解析成路径，并确保它仍在库根里（防目录穿越）。"""
    root = library_root().resolve()
    target = (root / pid.replace("\\", "/")).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError("非法条目路径: %s" % pid)
    return target


def _unique_dir(base: Path) -> Path:
    if not base.exists():
        return base
    i = 2
    while True:
        cand = base.parent / ("%s (%d).pose" % (base.name[:-5], i))
        if not cand.exists():
            return cand
        i += 1


# ---------------------------------------------------------------- 分类与条目

def list_categories():
    """返回 [(rel_path, depth)]，根为 ('', 0)；跳过 _trash。"""
    ensure_layout()
    root = library_root()
    out = [("", 0)]
    for p in sorted(root.rglob("*")):
        if not p.is_dir():
            continue
        parts = p.relative_to(root).parts
        if not parts or parts[0] == TRASH_DIRNAME:
            continue
        if p.name.endswith(".pose"):
            continue
        out.append((_rel(p), len(parts)))
    return out


def _read_meta(entry_dir: Path):
    f = entry_dir / "pose.json"
    try:
        with open(f, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def list_entries(cat: str = "", query: str = "", deep: bool = False):
    """列出条目；deep=True 时跨所有分类（search 用），每条带 cat 字段。"""
    ensure_layout()
    root = library_root()
    base = root / cat if cat else root
    if not base.exists():
        return []
    q = (query or "").strip().lower()
    rows = []
    bases = [base]
    if deep:
        bases = [root] if not cat else [root]
    for b in bases:
        for d in sorted(b.rglob("*.pose")):
            if not d.is_dir():
                continue
            parts = d.relative_to(root).parts
            if parts and parts[0] == TRASH_DIRNAME:
                continue
            meta = _read_meta(d)
            if meta is None:
                continue
            md = meta.get("metadata", {})
            name = md.get("name") or d.name[:-5]
            comment = md.get("comment") or ""
            if q and (q not in name.lower() and q not in comment.lower()):
                continue
            rows.append({
                "id": _rel(d),
                "cat": d.parent.relative_to(root).as_posix(),
                "name": name,
                "comment": comment,
                "skeleton": md.get("skeleton", ""),
                "model": md.get("model", ""),
                "source": md.get("source", ""),
                "frame": md.get("frame"),
                "thumb": (d / "thumbnail.png").exists() or (d / "thumbnail.jpg").exists(),
                "mtime": datetime.fromtimestamp(d.stat().st_mtime).strftime("%m-%d %H:%M"),
            })
    rows.sort(key=lambda r: r["name"].lower())
    return rows


# ---------------------------------------------------------------- 缩略图

def render_thumb_png(joints_pos, parents, out_path: Path, size=(160, 120), pad=10) -> bool:
    """用关节位置画一张骨架正视图（X 横、Y 竖），灰底深色骨架，接近 Studio Library 观感。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return False
    p = np.asarray(joints_pos, dtype=np.float64)
    if p.ndim != 2 or p.shape[1] != 3 or p.shape[0] == 0:
        return False
    xs, ys = p[:, 0], p[:, 1]
    span_x = max(float(xs.max() - xs.min()), 1e-6)
    span_y = max(float(ys.max() - ys.min()), 1e-6)
    scale = min((size[0] - 2 * pad) / span_x, (size[1] - 2 * pad) / span_y)
    cx = (size[0] - span_x * scale) / 2.0 - float(xs.min()) * scale
    cy = (size[1] + span_y * scale) / 2.0 + float(ys.min()) * scale

    def to_px(i):
        return (float(p[i, 0]) * scale + cx, -float(p[i, 1]) * scale + cy)

    img = Image.new("RGB", size, (38, 41, 46))
    dr = ImageDraw.Draw(img)
    par = None if parents is None else np.asarray(parents, dtype=int)
    if par is not None:
        for j, pj in enumerate(par):
            if pj < 0 or pj >= len(p):
                continue
            a, b = to_px(j), to_px(pj)
            dr.line([a, b], fill=(196, 201, 208), width=2)
    for j in range(len(p)):
        x, y = to_px(j)
        r = 2 if (par is None or par[j] < 0) else 1
        dr.ellipse([x - r, y - r, x + r, y + r], fill=(226, 231, 238))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return True


def _parents_of(skeleton):
    try:
        return np.asarray(skeleton.joint_parents.detach().cpu(), dtype=int)
    except Exception:
        return None


# ---------------------------------------------------------------- 读写条目

def save_pose(cat, name, comment, skeleton_name, joints_pos, joints_rot,
              model="", frame=None, source="kimodo", source_rig="", thumb_png_path=None):
    ensure_layout()
    root = library_root()
    cat_dir = root / cat if cat else root
    cat_dir.mkdir(parents=True, exist_ok=True)
    name = safe_name(name)
    entry = _unique_dir(cat_dir / ("%s.pose" % name))
    entry.mkdir(parents=True, exist_ok=False)

    pos = np.asarray(joints_pos, dtype=np.float64)
    rot = np.asarray(joints_rot, dtype=np.float64)
    payload = {
        "metadata": {
            "version": FORMAT_VERSION,
            "name": entry.name[:-5],
            "comment": comment or "",
            "skeleton": skeleton_name,
            "model": model or "",
            "source": source,
            "source_rig": source_rig or "",
            "frame": frame,
            "ctime": str(int(time.time())),
            "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
        },
        "pose": {
            "joints_pos": np.round(pos, 6).tolist(),
            "joints_rot": np.round(rot, 6).tolist(),
        },
    }
    with open(entry / "pose.json", "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    if thumb_png_path:
        src = Path(thumb_png_path)
        if src.suffix.lower() in (".jpg", ".jpeg"):
            try:
                from PIL import Image
                Image.open(src).convert("RGB").resize((160, 120)).save(entry / "thumbnail.png", "PNG")
            except Exception:
                pass
        elif src.exists():
            try:
                shutil.copyfile(src, entry / "thumbnail.png")
            except Exception:
                pass
    _log("save  %s  (%s, %d joints)" % (_rel(entry), skeleton_name, len(pos)))
    return _rel(entry)


def load_pose(pid):
    entry = _resolve(pid)
    meta = _read_meta(entry)
    if meta is None:
        raise FileNotFoundError("条目读不出来: %s" % pid)
    return {
        "metadata": meta.get("metadata", {}),
        "joints_pos": np.asarray(meta["pose"]["joints_pos"], dtype=np.float32),
        "joints_rot": np.asarray(meta["pose"]["joints_rot"], dtype=np.float32),
        "dir": entry,
    }


def update_pose(pid, name=None, comment=None):
    entry = _resolve(pid)
    meta = _read_meta(entry)
    if meta is None:
        raise FileNotFoundError(pid)
    md = meta.setdefault("metadata", {})
    if comment is not None:
        md["comment"] = comment
    new_pid = pid
    if name is not None and safe_name(name) != md.get("name"):
        new_name = safe_name(name)
        target = _unique_dir(entry.parent / ("%s.pose" % new_name))
        entry.rename(target)
        entry = target
        md["name"] = target.name[:-5]
        new_pid = _rel(target)
    with open(entry / "pose.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
    _log("update %s -> name=%s" % (pid, md.get("name")))
    return new_pid


def delete_pose(pid):
    entry = _resolve(pid)
    trash = library_root() / TRASH_DIRNAME
    trash.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = trash / ("%s_%s" % (stamp, entry.name))
    entry.rename(target)
    _log("delete %s -> %s" % (pid, _rel(target)))
    return _rel(target)


def make_category(parent_cat, name):
    ensure_layout()
    name = safe_name(name, "New")
    base = library_root() / parent_cat if parent_cat else library_root()
    base.mkdir(parents=True, exist_ok=True)
    target = base / name
    target.mkdir(exist_ok=True)
    _log("mkdir %s" % _rel(target))
    return _rel(target)


# ---------------------------------------------------------------- A-pose 预置

def _rot_axis(axis, deg):
    axis = np.asarray(axis, dtype=np.float64)
    axis = axis / (np.linalg.norm(axis) + 1e-12)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    ang = np.deg2rad(deg)
    return np.eye(3) + np.sin(ang) * k + (1 - np.cos(ang)) * (k @ k)


def _make_a_pose(skeleton):
    """rest 姿态的基础上把两条手臂压到「水平向下 45°」，得到真正的 A-pose。

    旋转轴与方向不写死：分别试三根轴 / 两个方向 / 20°~70°，
    取「手相对上臂关节的垂直下落量最接近 arm_len·sin45°」的那一个，
    这样 somaskel30 / g1 / smplx 各自的 rest 朝向不同也能自适应。
    """
    import torch

    names = list(getattr(skeleton, "bone_order_names", []))
    j = int(getattr(skeleton, "nbjoints"))
    local = np.tile(np.eye(3), (j, 1, 1)).astype(np.float64)

    def rfk(loc):
        g, p, _ = skeleton.fk(torch.as_tensor(loc, dtype=torch.float32),
                              torch.zeros(3, dtype=torch.float32))
        return (np.asarray(p.detach().cpu(), dtype=np.float64),
                np.asarray(g.detach().cpu(), dtype=np.float64))

    pos0, rot0 = rfk(local)
    arms = []
    for side in ("Left", "Right"):
        up_name = side + "Arm"
        hand_name = side + "Hand"
        if up_name not in names or hand_name not in names:
            continue
        up, hand = names.index(up_name), names.index(hand_name)
        arm_len = float(np.linalg.norm(pos0[hand] - pos0[up]))
        best = None
        for axis in np.eye(3):
            for sign in (1, -1):
                for deg in range(20, 71, 5):
                    cand = local.copy()
                    cand[up] = _rot_axis(axis, sign * deg)
                    pos, rot = rfk(cand)
                    drop = float(pos[hand][1] - pos0[up][1])
                    drift = float(abs(pos[hand][2] - pos0[hand][2]))
                    score = abs(drop + 0.7071 * arm_len) + 0.2 * drift
                    if best is None or score < best[0]:
                        best = (score, cand, pos, rot, deg, tuple(axis), sign)
        if best is not None:
            local = best[1]
            arms.append((up_name, best[4], best[5], best[6]))
    pos, rot = rfk(local)
    if arms:
        _log("a-pose arms: %s" % (arms,))
    return pos, rot


def ensure_a_pose(skeleton, cat=DEFAULT_CAT):
    """首次启动时补一条 A-pose（手臂 45° 下垂），并把最低点抬到脚底 y=0。"""
    ensure_layout()
    root = library_root()
    skel_name = getattr(skeleton, "name", "") or ""
    if not skel_name:
        return None
    for row in list_entries(cat):
        if row["name"].lower() == A_POSE_NAME.lower() and row["skeleton"] == skel_name:
            return row["id"]
    try:
        pos, rot = _make_a_pose(skeleton)
        pos = np.asarray(pos, dtype=np.float64).copy()
        pos[:, 1] -= pos[:, 1].min()
        parents = _parents_of(skeleton)
        pid = save_pose(cat, A_POSE_NAME, "默认 A-pose（手臂下垂 45°，脚底 y=0）",
                        skel_name, pos, rot, model="", frame=None, source="kimodo")
        if parents is not None:
            render_thumb_png(pos, parents, _resolve(pid) / "thumbnail.png")
        _log("a-pose created for %s" % skel_name)
        return pid
    except Exception as exc:  # 生成失败不该拖垮 demo
        _log("a-pose failed: %r" % (exc,))
        return None


# ---------------------------------------------------------------- 会话侧动作

def _primary_motion(session):
    motions = getattr(session, "motions", None)
    if not motions:
        return None
    return list(motions.values())[0]


def _as_arr(x):
    """motion.get_joints_* 返回的是 numpy（playback.py 里已 to_numpy），也兼容 tensor。"""
    if hasattr(x, "detach"):
        x = x.detach().cpu()
    return np.asarray(x, dtype=np.float64)


def save_from_session(session, cat, name, comment):
    """把 session 当前帧存成一条姿势；返回给用户看的中文结果。"""
    if session is None:
        return "没有活动会话，先点一下 3D 视图再试"
    motion = _primary_motion(session)
    if motion is None:
        return "还没有动作，先生成一段再存"
    skeleton = getattr(session, "skeleton", None)
    frame = int(getattr(session, "frame_idx", 0))
    frame = max(0, min(frame, int(getattr(motion, "length", frame + 1)) - 1))
    try:
        pos = _as_arr(motion.get_joints_pos(frame))
        rot = _as_arr(motion.get_joints_rot(frame))
        if pos.ndim == 3:
            pos = pos[0]
        if rot.ndim == 4:
            rot = rot[0]
    except Exception as exc:
        return "取不到这一帧的姿势: %r" % (exc,)
    pid = save_pose(cat, name, comment, getattr(skeleton, "name", ""), pos, rot,
                    model=getattr(session, "model_name", "") or "", frame=frame)
    parents = _parents_of(skeleton) if skeleton is not None else None
    if parents is not None:
        try:
            render_thumb_png(pos, parents, _resolve(pid) / "thumbnail.png")
        except Exception:
            pass
    return "已保存：%s  ·  %d 关节  ·  第 %d 帧" % (pid, len(pos), frame)


def _playhead_frame(session):
    """取播放头当前位置：优先 viser 时间轴的真实指针，退回 session.frame_idx。"""
    frame = None
    timeline = getattr(getattr(session, "client", None), "timeline", None)
    if timeline is not None:
        for attr in ("_current_frame", "current_frame"):
            try:
                val = getattr(timeline, attr)
            except Exception:
                continue
            if isinstance(val, (int, float)):
                frame = int(val)
                break
    if frame is None:
        frame = int(getattr(session, "frame_idx", 0))
    max_frame = getattr(session, "max_frame_idx", None)
    if isinstance(max_frame, (int, float)):
        frame = max(0, min(frame, int(max_frame)))
    else:
        frame = max(0, frame)
    return frame


def _clear_fullbody_at(session, cset, frame):
    """同一帧已有全身关键帧就换成新的（时间轴标记也一起清掉，避免叠两个钻石）。"""
    td = getattr(session, "timeline_data", None) or {}
    kfs = td.get("keyframes") if isinstance(td, dict) else None
    timeline = getattr(getattr(session, "client", None), "timeline", None)
    kids = []
    try:
        kids = list(cset.frame2keyid.get(frame, []))
    except Exception:
        kids = []
    for kid in kids:
        try:
            cset.remove_keyframe(kid, frame)
        except Exception:
            pass
        if isinstance(kfs, dict):
            kfs.pop(kid, None)
        if timeline is not None:
            try:
                timeline.remove_keyframe(kid)
            except Exception:
                pass


def _add_timeline_marker(session, frame):
    """在时间轴的 Full-Body 轨道上补一个钻石，返回它的 id（没有轨道就返回 None）。"""
    td = getattr(session, "timeline_data", None)
    timeline = getattr(getattr(session, "client", None), "timeline", None)
    if not isinstance(td, dict) or timeline is None:
        return None
    track_id = (td.get("tracks_ids") or {}).get("Full-Body")
    if not track_id:
        return None
    try:
        kid = timeline.add_keyframe(track_id, frame)
    except Exception:
        return None
    kfs = td.setdefault("keyframes", {})
    kfs[kid] = {"track_id": track_id, "frame": frame, "locked": False,
                "opacity": 1.0, "value": None}
    return kid


def apply_to_session(app, session, pid):
    """把库里的姿势插到播放头所在的那一帧（全身关键帧 + 时间轴钻石）。"""
    if session is None:
        _log("apply skipped: no session (pid=%s)" % pid)
        return ("动作库窗口连的不是当前会话：请关掉它，回到 Kimodo 页面「动作库」标签页，"
                "重新点「打开动作库窗口」")
    entry = load_pose(pid)
    md = entry["metadata"]
    skeleton = getattr(session, "skeleton", None)
    cur_skel = getattr(skeleton, "name", "") if skeleton is not None else ""
    if md.get("skeleton") and cur_skel and md["skeleton"] != cur_skel:
        _log("apply rejected %s: skeleton %s != %s" % (pid, md["skeleton"], cur_skel))
        return "骨架不符：条目是 %s，当前模型是 %s" % (md["skeleton"], cur_skel)
    pos = entry["joints_pos"]
    rot = entry["joints_rot"]
    if skeleton is not None and pos.shape[0] != int(getattr(skeleton, "nbjoints", pos.shape[0])):
        _log("apply rejected %s: joints %d != %d" % (pid, pos.shape[0], int(skeleton.nbjoints)))
        return "关节数不符：条目 %d，当前骨架 %d" % (pos.shape[0], int(skeleton.nbjoints))
    try:
        import torch
        t_pos = torch.as_tensor(pos, dtype=torch.float32)
        t_rot = torch.as_tensor(rot, dtype=torch.float32)
        frame = _playhead_frame(session)
        # 帧号绝对不能改。用户点在哪一帧就必须打到哪一帧，否则打点会整体漂移
        # （v6 曾在这里钳到最后一帧，结果所有打点都挤到同一帧）。
        # 动作长度不够时只影响「能不能顺手替换姿势」，约束照样写在正确位置。
        _motion0 = _primary_motion(session)
        _len0 = int(getattr(_motion0, "length", 0)) if _motion0 is not None else 0
        out_of_range = _len0 > 0 and frame >= _len0
        cset = session.constraints["Full-Body"]
        _clear_fullbody_at(session, cset, frame)
        kid = _add_timeline_marker(session, frame)
        if kid is None:
            kid = "lib_%d" % int(time.time() * 1000)
        cset.add_keyframe(keyframe_id=kid, frame_idx=frame,
                          joints_pos=t_pos, joints_rot=t_rot)
        # 真正把这一帧的角色姿势换掉（等价于 demo 的「吸附到约束」），否则只会多出红线框
        baked = False
        motion = _primary_motion(session)
        if motion is not None and hasattr(motion, "update_pose_at_frame"):
            try:
                if frame < int(getattr(motion, "length", frame + 1)):
                    motion.update_pose_at_frame(frame, joints_pos=t_pos, joints_rot=t_rot)
                    motion.set_frame(frame)
                    baked = True
            except Exception as exc:
                _log("bake pose failed: %r" % (exc,))
        if app is not None:
            cid = getattr(getattr(session, "client", None), "client_id", None)
            if cid is not None and hasattr(app, "set_frame"):
                try:
                    app.set_frame(cid, frame)  # 指针与 3D 视图同步到刚写入的这一帧
                except Exception:
                    pass
            if hasattr(app, "_apply_constraint_overlay_visibility"):
                try:
                    app._apply_constraint_overlay_visibility(session)
                except Exception:
                    pass
        _cid = getattr(getattr(session, "client", None), "client_id", None)
        _log("apply %s @ frame %d baked=%s motion_len=%d oor=%s cid=%s" % (
            pid, frame, baked, _len0, out_of_range, _cid))
        name_txt = md.get("name") or pid
        if baked:
            return "已应用到第 %d 帧（角色姿势已替换）：%s" % (frame, name_txt)
        if _motion0 is None:
            return ("第 %d 帧已打点（约束关键帧），但当前会话没有动作，角色身上看不出变化；"
                    "点「生成」后姿势才会作用到角色：%s" % (frame, name_txt))
        if out_of_range:
            return ("第 %d 帧已打点（约束关键帧），但当前动作只到第 %d 帧，这一帧没有动作可替换，"
                    "角色暂时看不出变化；重新生成后这段才会按新姿势算：%s" % (frame, _len0, name_txt))
        return "第 %d 帧已加约束关键帧，角色姿势未替换（动作长度 %d 帧）：%s" % (
            frame, _len0, name_txt)
    except Exception as exc:
        _log("apply failed: %s -> %r" % (pid, exc))
        return "应用失败: %r" % (exc,)


# ---------------------------------------------------------------- 动作队列

_QUEUE = []
_QUEUE_LOCK = threading.Lock()
_STATUS = {}
# 最近一次 _find_session 的解析结果：网页绑的编号 / 是否做了兜底 / 实际用的编号
_LAST_MATCH = {"cid": "", "switched": False, "actual": ""}


def set_status(client_id, text):
    _STATUS[str(client_id)] = text


def get_status(client_id):
    return _STATUS.get(str(client_id), "就绪")


def enqueue(action):
    with _QUEUE_LOCK:
        _QUEUE.append(action)


_A_POSE_SEEDED = set()


def _seed_a_pose(app):
    """每个骨架第一次见到时补一条 A-pose；失败也只尝试一次，避免拖慢主循环。"""
    for session in list(getattr(app, "client_sessions", {}).values()):
        skel = getattr(session, "skeleton", None)
        if skel is None:
            continue
        key = "%s:%s" % (getattr(skel, "name", ""), getattr(skel, "nbjoints", ""))
        if key in _A_POSE_SEEDED:
            continue
        _A_POSE_SEEDED.add(key)
        try:
            ensure_a_pose(skel)
        except Exception as exc:
            _log("a-pose seed failed: %r" % (exc,))


def _find_session(app, cid):
    """client_id 在 demo 里是 int，网页传过来是字符串，两边都要能对上。

    动作库是独立窗口，URL 里的 client 编号在打开那一刻就写死了；而 viser 页面每
    刷新/重连一次编号就会变，旧窗口于是指向一个已经不存在的会话。本地单人使用时
    只要当前只有一个会话就直接用它，并把「做过兜底」记进 _LAST_MATCH，
    让状态栏能说清楚，而不是干巴巴一句「没有活动会话」。
    """
    global _LAST_MATCH
    _LAST_MATCH = {"cid": str(cid) if cid not in (None, "") else "", "switched": False, "actual": ""}
    sessions = getattr(app, "client_sessions", {}) or {}
    if not sessions:
        return None
    if cid not in (None, ""):
        for key, sess in sessions.items():
            if str(key) == str(cid):
                _LAST_MATCH["actual"] = str(key)
                return sess
        # 编号对不上：只有一个会话时兜底，避免「点了应用毫无反应」
        if len(sessions) == 1:
            only_key, only_sess = next(iter(sessions.items()))
            _LAST_MATCH.update({"switched": True, "actual": str(only_key)})
            _log("client %s 找不到，已自动兜底到唯一会话 %s" % (cid, only_key))
            return only_sess
        return None
    if len(sessions) == 1:
        only_key, only_sess = next(iter(sessions.items()))
        _LAST_MATCH["actual"] = str(only_key)
        return only_sess
    return None


def tick(app):
    """由 demo 主线程每个循环调用一次：预置 A-pose + 消化浏览器端排进来的动作。"""
    _seed_a_pose(app)
    with _QUEUE_LOCK:
        pending = list(_QUEUE)
        del _QUEUE[:]
    if not pending:
        return
    for act in pending:
        cid = act.get("client") or ""
        session = _find_session(app, cid)
        kind = act.get("type")
        try:
            if kind == "save":
                msg = save_from_session(session, act.get("cat", DEFAULT_CAT),
                                        act.get("name", ""), act.get("comment", ""))
            elif kind == "apply":
                msg = apply_to_session(app, session, act.get("pid", ""))
            else:
                msg = "未知动作: %s" % kind
        except Exception as exc:
            _log("queue action failed: %s -> %r" % (kind, exc))
            msg = "执行失败: %r" % (exc,)
        if _LAST_MATCH.get("switched"):
            msg = "（动作库窗口绑的是旧会话 %s，已自动切到当前会话 %s）%s" % (
                _LAST_MATCH.get("cid"), _LAST_MATCH.get("actual"), msg)
        set_status(cid, msg)


# ---------------------------------------------------------------- 网页

_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Kimodo 动作库</title>
<style>
:root{--bg:#1f2126;--panel:#2b2e34;--panel2:#33373e;--line:#43474f;--fg:#e7eaef;--dim:#9aa1ac;--hi:#58b0ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:13px/1.5 "Microsoft YaHei",system-ui,sans-serif;height:100vh;display:flex;flex-direction:column}
header{display:flex;gap:10px;align-items:center;padding:10px 14px;background:var(--panel);border-bottom:1px solid var(--line)}
header h1{font-size:15px;margin:0 8px 0 0;font-weight:700}
.btn{background:var(--panel2);color:var(--fg);border:1px solid var(--line);border-radius:4px;padding:5px 10px;cursor:pointer;font-size:12px}
.btn:hover{border-color:var(--hi)}
.btn.primary{background:var(--hi);color:#0b1720;border-color:var(--hi);font-weight:700}
input,textarea{background:#22252a;color:var(--fg);border:1px solid var(--line);border-radius:4px;padding:5px 8px;font:inherit;width:100%}
main{flex:1;display:flex;min-height:0}
#tree{width:190px;background:var(--panel);border-right:1px solid var(--line);overflow:auto;padding:8px 0}
#tree .cat{padding:4px 10px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--dim)}
#tree .cat:hover{background:var(--panel2)}
#tree .cat.on{background:#2f3d4d;color:var(--fg)}
#mid{flex:1;display:flex;flex-direction:column;min-width:0}
.grid{flex:1;overflow:auto;padding:12px;display:grid;grid-template-columns:repeat(auto-fill,112px);gap:10px;align-content:start}
.tile{border:1px solid var(--line);border-radius:3px;background:var(--panel2);cursor:pointer;overflow:hidden}
.tile img{display:block;width:110px;height:82px;object-fit:cover;background:#26292e}
.tile span{display:block;padding:3px 5px;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--fg)}
.tile.on{border-color:var(--hi);box-shadow:0 0 0 1px var(--hi) inset}
.tile .sk{float:right;color:var(--dim);font-size:10px}
#side{width:290px;background:var(--panel);border-left:1px solid var(--line);padding:10px;overflow:auto}
#preview{width:270px;height:200px;background:#26292e;border:1px solid var(--line);object-fit:contain;display:block;margin-bottom:8px}
label{display:block;color:var(--dim);font-size:11px;margin:8px 0 3px}
.row{display:flex;gap:6px;margin-top:10px}
.row .btn{flex:1}
.sec{margin:14px 0 2px;padding-top:10px;border-top:1px solid var(--line);color:var(--fg);font-size:12px;font-weight:700}
#savecur{width:100%;margin-top:8px;padding:9px;font-size:13px}
#toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:#000c;color:#fff;padding:8px 14px;border-radius:6px;opacity:0;transition:opacity .2s;pointer-events:none}
#modal{position:fixed;inset:0;background:#0009;display:none;align-items:center;justify-content:center}
#modal .box{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:16px;width:340px}
</style></head><body>
<header>
  <h1>Kimodo 动作库</h1>
  <div style="position:relative">
    <button class="btn" id="addbtn">＋ 新建 ▾</button>
    <div id="addmenu" style="display:none;position:absolute;top:30px;left:0;background:var(--panel2);border:1px solid var(--line);border-radius:4px;min-width:160px;z-index:9">
      <div class="cat" style="padding:7px 10px;cursor:pointer" onclick="mkFolder()">📁 新建文件夹</div>
      <div class="cat" style="padding:7px 10px;cursor:pointer" onclick="newPose()">🧍 把当前帧存成 Pose</div>
    </div>
  </div>
  <input id="q" placeholder="搜索名称 / 备注…" style="width:220px" oninput="refresh()">
  <button class="btn" onclick="refresh()">⟳ 刷新</button>
  <span id="stat" style="margin-left:auto;color:var(--dim)">就绪</span>
</header>
<main>
  <div id="tree"></div>
  <div id="mid"><div class="grid" id="grid"></div></div>
  <div id="side">
    <img id="preview" alt="" src="data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='260' height='195'><rect width='100%25' height='100%25' fill='%2326292e'/><text x='50%25' y='50%25' fill='%23555b66' font-size='12' text-anchor='middle'>选中一个 Pose 预览</text></svg>">
    <label>Name</label><input id="name" placeholder="选中条目后可改名">
    <label>Comment</label><textarea id="comment" rows="3" placeholder="备注"></textarea>
    <div class="row"><button class="btn primary" id="applybtn" onclick="applySel()" title="写到时间轴指针所在的那一帧，并替换该帧角色姿势">应用到指针所在帧</button>
      <button class="btn" onclick="saveEdit()">保存修改</button></div>
    <div class="row"><button class="btn" onclick="delSel()">删除</button>
      <button class="btn" onclick="openFolder()">在资源管理器打开</button></div>
    <div style="color:var(--dim);font-size:11px;margin-top:10px" id="meta"></div>
    <div class="sec">新建 · 把当前帧存成 Pose</div>
    <label>分类</label><input id="newcat" list="catlist" placeholder="例如 Kimodo-SOMA / Mixamo">
    <datalist id="catlist"></datalist>
    <label>名称</label><input id="newname" placeholder="必填，例如 坐姿写字">
    <label>备注（可选）</label><textarea id="newcomment" rows="2"></textarea>
    <button class="btn primary" id="savecur" onclick="saveCurrent()">💾 存当前帧为 Pose（自动生成预览图）</button>
  </div>
</main>
<div id="toast"></div>
<div id="modal"><div class="box">
  <b id="mtitle">新建 Pose</b>
  <label>名称</label><input id="mname">
  <label>备注（可选）</label><textarea id="mcomment" rows="2"></textarea>
  <div class="row"><button class="btn primary" onclick="doSave()">保存</button><button class="btn" onclick="closeModal()">取消</button></div>
</div></div>
<script>
const CLIENT = new URLSearchParams(location.search).get("client") || "";
let CAT = new URLSearchParams(location.search).get("cat") || "";
let SEL = null, LASTMSG = '';
function toast(t){const e=document.getElementById('toast');e.textContent=t;e.style.opacity=1;clearTimeout(e._t);e._t=setTimeout(()=>e.style.opacity=0,2600);}
async function api(path, body){
  const opt = body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {};
  const r = await fetch(path, opt); return r.json();
}
async function refresh(){
  const q = document.getElementById('q').value.trim();
  const s = await api('/api/state?cat='+encodeURIComponent(CAT)+'&q='+encodeURIComponent(q));
  const tree = document.getElementById('tree'); tree.innerHTML='';
  (s.categories||[]).forEach(c=>{
    const d=document.createElement('div'); d.className='cat'+(c.path===CAT?' on':'');
    d.style.paddingLeft=(10+c.depth*14)+'px'; d.textContent=(c.depth? '　'.repeat(c.depth-1)+'├ ':'🏠 ')+(c.name||'库根');
    d.onclick=()=>{CAT=c.path;document.getElementById('q').value='';refresh();};
    tree.appendChild(d);
  });
  const dl=document.getElementById('catlist'); dl.innerHTML='';
  (s.categories||[]).forEach(c=>{ if(c.path){const o=document.createElement('option');o.value=c.path;dl.appendChild(o);} });
  if(!document.getElementById('newcat').value) document.getElementById('newcat').value=CAT||'Kimodo-SOMA';
  const grid=document.getElementById('grid'); grid.innerHTML='';
  (s.entries||[]).forEach(en=>{
    const t=document.createElement('div'); t.className='tile'+(SEL&&SEL.id===en.id?' on':'');
    t.innerHTML='<img loading="lazy" src="'+en.thumb_url+'"><span title="'+en.name+'">'+en.name+
      '<span class="sk">'+ (en.skeleton==='somaskel77'?'SOMA':(en.skeleton||'')) +'</span></span>'+
      (s.deep? '<span style="color:#9aa1ac;font-size:10px;padding:0 5px 3px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="'+en.cat+'">'+en.cat+'</span>':'');
    t.onclick=()=>select(en); t.ondblclick=()=>applyOne(en.id);
    grid.appendChild(t);
  });
  if(!(s.entries||[]).length) grid.innerHTML='<div style="color:var(--dim);padding:16px">这个分类还没有 Pose。左上角 ＋ → 把当前帧存成 Pose。</div>';
  document.getElementById('stat').textContent = s.entries.length+' 条 · 分类 '+CAT;
  pollStatus();
}
function select(en){SEL=en;document.getElementById('preview').src=en.thumb_url;
  document.getElementById('name').value=en.name;document.getElementById('comment').value=en.comment||'';
  document.getElementById('meta').textContent='第 '+(en.frame??'-')+' 帧 · '+(en.skeleton||'')+' · '+en.mtime;
  refresh();}
async function pollStatus(){
  try{const s=await api('/api/status?client='+encodeURIComponent(CLIENT));
    if(s.msg){document.getElementById('stat').textContent=s.msg;
      if(s.msg!==LASTMSG){LASTMSG=s.msg;
        if(s.msg.indexOf('已保存')===0){setTimeout(refresh,300);}}}}
  catch(e){}
}
setInterval(pollStatus, 1500);
function applySel(){ if(!SEL) return toast('先选一个 Pose'); applyOne(SEL.id); }
async function applyOne(id){
  const r=await api('/api/apply',{pid:id,client:CLIENT});
  toast(r.ok? '已排队：应用到指针所在帧' : r.msg);
}
function saveEdit(){ if(!SEL) return toast('先选一个 Pose');
  api('/api/update',{pid:SEL.id,name:document.getElementById('name').value,comment:document.getElementById('comment').value})
   .then(r=>{toast(r.msg); SEL=null; refresh();});
}
function delSel(){ if(!SEL) return toast('先选一个 Pose');
  if(!confirm('删除 '+SEL.name+' ？会移入 _trash（可恢复）')) return;
  api('/api/delete',{pid:SEL.id}).then(r=>{toast(r.msg);SEL=null;refresh();});
}
function mkFolder(){ document.getElementById('addmenu').style.display='none';
  const n=prompt('新文件夹名称：'); if(!n) return;
  api('/api/mkdir',{parent:CAT,name:n}).then(r=>{toast(r.msg);refresh();});
}
function newPose(){ document.getElementById('addmenu').style.display='none';
  document.getElementById('mtitle').textContent='把当前帧存成 Pose → '+ (CAT||'库根');
  document.getElementById('mname').value=''; document.getElementById('mcomment').value='';
  document.getElementById('modal').style.display='flex'; document.getElementById('mname').focus();
}
function closeModal(){document.getElementById('modal').style.display='none';}
function doSave(){
  const name=document.getElementById('mname').value.trim(); if(!name) return toast('先填名称');
  api('/api/save',{cat:CAT,name:name,comment:document.getElementById('mcomment').value,client:CLIENT})
   .then(r=>{toast(r.msg);closeModal();setTimeout(refresh,800);});
}
function openFolder(){ api('/api/open').then(r=>toast(r.msg)); }
async function saveCurrent(){
  const name=document.getElementById('newname').value.trim();
  if(!name) return toast('先填名称');
  const cat=document.getElementById('newcat').value.trim()||CAT||'Kimodo-SOMA';
  const btn=document.getElementById('savecur'); btn.disabled=true;
  const r=await api('/api/save',{cat:cat,name:name,comment:document.getElementById('newcomment').value,client:CLIENT});
  toast(r.msg);
  if(r.ok){
    CAT=cat; document.getElementById('newname').value=''; document.getElementById('newcomment').value='';
    setTimeout(()=>{btn.disabled=false;refresh();},900);
  } else { btn.disabled=false; }
}
document.getElementById('addbtn').onclick=()=>{const m=document.getElementById('addmenu');m.style.display=m.style.display==='none'?'block':'none';};
document.addEventListener('click',e=>{if(!e.target.closest('#addbtn'))document.getElementById('addmenu').style.display='none';});
refresh();
</script></body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "KimodoPoseLibrary/1.0"

    def log_message(self, fmt, *args):  # 静音
        return

    # ---- helpers
    def _send(self, code, body: bytes, ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 4 * 1024 * 1024:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return {}

    # ---- GET
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        path = parsed.path
        try:
            if path == "/":
                self._send(200, _PAGE.encode("utf-8"))
            elif path == "/api/state":
                cat = (qs.get("cat") or [""])[0]
                query = (qs.get("q") or [""])[0]
                entries = list_entries(cat, query, deep=bool(query))
                for e in entries:
                    e["thumb_url"] = "/thumb?pid=" + urllib.parse.quote(e["id"])
                cats = [{"path": p, "depth": d,
                         "name": (p.split(CATEGORY_SEP)[-1] if p else "")}
                        for p, d in list_categories()]
                self._json({"categories": cats, "entries": entries, "deep": bool(query)})
            elif path == "/thumb":
                pid = (qs.get("pid") or [""])[0]
                entry = _resolve(pid)
                for fn in ("thumbnail.png", "thumbnail.jpg"):
                    f = entry / fn
                    if f.exists():
                        data = f.read_bytes()
                        self._send(200, data, "image/png" if fn.endswith("png") else "image/jpeg")
                        return
                self._send(404, b"no thumb", "text/plain")
            elif path == "/api/status":
                cid = (qs.get("client") or [""])[0]
                self._json({"msg": get_status(cid)})
            elif path == "/api/open":
                opened = _open_in_explorer(library_root())
                self._json({"msg": opened})
            else:
                self._send(404, b"not found", "text/plain")
        except Exception as exc:
            self._json({"ok": False, "msg": repr(exc)}, 500)

    # ---- POST
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        data = self._body()
        try:
            if parsed.path == "/api/save":
                enqueue({"type": "save", "client": data.get("client", ""),
                         "cat": data.get("cat", DEFAULT_CAT),
                         "name": data.get("name", ""), "comment": data.get("comment", "")})
                self._json({"ok": True, "msg": "已排队：保存当前帧"})
            elif parsed.path == "/api/apply":
                enqueue({"type": "apply", "client": data.get("client", ""),
                         "pid": data.get("pid", "")})
                self._json({"ok": True, "msg": "已排队：应用到指针所在帧"})
            elif parsed.path == "/api/update":
                pid = update_pose(data.get("pid", ""), data.get("name"), data.get("comment"))
                self._json({"ok": True, "msg": "已保存修改", "id": pid})
            elif parsed.path == "/api/delete":
                moved = delete_pose(data.get("pid", ""))
                self._json({"ok": True, "msg": "已移入 _trash: %s" % moved})
            elif parsed.path == "/api/mkdir":
                rel = make_category(data.get("parent", ""), data.get("name", ""))
                self._json({"ok": True, "msg": "已新建分类: %s" % rel, "path": rel})
            else:
                self._json({"ok": False, "msg": "not found"}, 404)
        except Exception as exc:
            self._json({"ok": False, "msg": repr(exc)}, 500)


_SERVER = None
_SERVER_LOCK = threading.Lock()


def _open_in_explorer(path: Path) -> str:
    try:
        if os.name == "nt":
            os.startfile(str(path))  # noqa: S606
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(path)])
        return "已打开库目录：%s" % path
    except Exception as exc:
        return "打不开目录（%r），库在：%s" % (exc, path)


def start_server(port: int = 0) -> int:
    """启动本地网格服务（只监听 127.0.0.1），返回端口。重复调用复用同一实例。"""
    global _SERVER
    with _SERVER_LOCK:
        if _SERVER is not None:
            return _SERVER.server_address[1]
        ensure_layout()
        httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        httpd.daemon_threads = True
        t = threading.Thread(target=httpd.serve_forever, name="kimodo-pose-library", daemon=True)
        t.start()
        _SERVER = httpd
        _log("server started on 127.0.0.1:%d" % httpd.server_address[1])
        return httpd.server_address[1]


def page_url(port: int, client_id: str = "", cat: str = "") -> str:
    url = "http://127.0.0.1:%d/" % int(port)
    qs = []
    if client_id:
        qs.append("client=" + urllib.parse.quote(str(client_id)))
    if cat:
        qs.append("cat=" + urllib.parse.quote(cat))
    return url + ("?" + "&".join(qs) if qs else "")
