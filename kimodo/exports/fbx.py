# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Binary FBX (7.4) export for Kimodo motions.

Maya, MotionBuilder and 3ds Max cannot import BVH directly, but they all import
FBX.  This module writes a self-contained binary FBX 7.4 scene holding nothing but

* one bone hierarchy (``Model::LimbNode`` plus a matching
  ``NodeAttribute::LimbNode`` with ``TypeFlags = Skeleton``), no mesh, no
  material, no constraint,
* one animation stack (``Take 001``) with per-bone Lcl Translation / Lcl Rotation
  FCurves on a single ``AnimLayer::BaseLayer``.

The file can be dropped straight into Maya for HumanIK / HIK retargeting.

Why a hand-written writer instead of the Autodesk FBX SDK: the offline Kimodo
bundle ships no ``fbx`` python binding, and requiring a 300 MB SDK download in an
offline package is not acceptable.  The FBX 7.4 binary container is a documented
record format, implemented here on top of ``struct`` + ``zlib`` only -- zero new
dependencies.

Conventions
-----------
Kimodo skeletons are right-handed, Y-up, +Z forward, in meters.  They are written
with ``UpAxis=+Y``, ``FrontAxis=+Z``, ``CoordAxis=+X`` and ``UnitScaleFactor=1``,
i.e. every coordinate is stored in centimeters -- the same convention Maya uses
when it exports a FBX from a centimeter scene.  Keeping the numbers in cm means the
rig lands at true size even in importers that ignore the unit conversion step (that
step shows up as an extra 100x scale on the root, which a merged / re-parented
import can lose).

The rest pose is always the standard T-pose (``skeleton.neutral_joints``): the
clip's local rotations are already relative to the principal axes, so they go
straight into ``Lcl Rotation`` with no rest-pose correction.

Rotations are baked as Euler XYZ (``eEulerXYZ``, the Maya/HumanIK default) with
per-channel 360-degree unwrapping, so no channel flips mid-clip.

The record layout mirrors the structure produced by Blender's FBX writer
(``io_scene_fbx/encode_bin.py``): 13-byte block sentinels for FBX < 7500,
zlib-compressed arrays above 128 bytes, ``name\\x00\\x01Class`` name/class
strings, per-object "named properties" written as child records (``Version``,
``MultiLayer``, ``Shading``, ...), and the footer id / padding / magic.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Union

import numpy as np
import torch

# ---------------------------------------------------------------------------
# FBX constants
# ---------------------------------------------------------------------------
FBX_VERSION = 7400
FBX_HEADER_VERSION = 1003
FBX_GLOBALSETTINGS_VERSION = 1000
FBX_SCENEINFO_VERSION = 100
FBX_TEMPLATES_VERSION = 100
FBX_MODELS_VERSION = 232
FBX_ANIM_KEY_VERSION = 4008

KTIME_PER_SECOND = 46186158000  # FBX 7.4 time units per second

# Key attribute flags used by Maya/Blender: cubic interpolation, generic clamp progressive.
KEY_ATTR_FLAGS = 1 << 2 | 1 << 8 | 1 << 13 | 1 << 14
KEY_ATTR_DATA_FLOAT = (0.0, 0.0, 9.419963346924634e-30, 0.0)

_HEAD_MAGIC = b"Kaydara FBX Binary\x20\x20\x00\x1a\x00"
_FOOT_ID = b"\xfa\xbc\xab\x09\xd0\xc8\xd4\x66\xb1\x76\xfb\x83\x1c\xf7\x26\x7e"
_FOOT_MAGIC = b"\xf8\x5a\x8c\x6a\xde\xf5\xd9\x7e\xec\xe9\x0c\xe3\x75\x8f\x29\x0b"
# The FBX SDK derives CRC checks from the timestamp embedded in the file; these
# two pinned values keep the output deterministic and accepted by every reader.
_FILE_ID = b"\x28\xb3\x2a\xeb\xb6\x24\xcc\xc2\xbf\xc8\xb0\x2a\xa9\x2b\xfc\xf1"
_CREATION_TIME = "1970-01-01 10:00:00:000"

_ELEM_META_SIZE = 12  # 3 x uint32 for FBX < 7500
_SENTINEL_LEN = _ELEM_META_SIZE + 1  # 13 zero bytes
_SENTINEL = b"\x00" * _SENTINEL_LEN

# "Awful exceptions" (Blender's words): these need a block sentinel even when empty
# and last, otherwise readers mis-parse the remainder of the file.
_ALWAYS_SENTINEL = {b"AnimationStack", b"AnimationLayer"}

# UnitScaleFactor: how many centimeters one FBX unit stands for.  1 means the file
# stores plain centimeters (this is what Maya itself writes for a cm scene, and it is
# the only convention that survives importers that do not convert file units).
DEFAULT_UNIT_SCALE = 1.0


# ---------------------------------------------------------------------------
# math / shape helpers
# ---------------------------------------------------------------------------
def _coerce_batch(name: str, x: torch.Tensor, *, expected_ndim: int) -> np.ndarray:
    """Coerce (T, ...) or (1, T, ...) into a float64 numpy array of (T, ...)."""
    if x.ndim == expected_ndim + 1:
        if int(x.shape[0]) != 1:
            raise ValueError(
                f"{name} has batch dimension B={int(x.shape[0])}, but FBX export "
                "only supports a single clip (B==1)."
            )
        x = x[0]
    elif x.ndim != expected_ndim:
        raise ValueError(f"{name} must have shape (T, ...) or (1, T, ...); got {tuple(x.shape)}")
    return x.detach().to(torch.float64).cpu().numpy()


def _matrices_to_euler_xyz(mats: np.ndarray) -> np.ndarray:
    """Rotation matrices (..., 3, 3) -> XYZ Euler angles in degrees.

    ``eEulerXYZ`` means "rotate about X, then Y, then Z", i.e. the matrix is
    ``Rz @ Ry @ Rx`` -- the decomposition used here.
    """
    m = np.asarray(mats, dtype=np.float64)
    r20 = np.clip(m[..., 2, 0], -1.0, 1.0)
    y = np.arcsin(-r20)
    cy = np.cos(y)
    gimbal = np.abs(cy) < 1e-6
    x = np.where(gimbal, np.arctan2(-m[..., 1, 2], m[..., 1, 1]), np.arctan2(m[..., 2, 1], m[..., 2, 2]))
    z = np.where(gimbal, 0.0, np.arctan2(m[..., 1, 0], m[..., 0, 0]))
    return np.degrees(np.stack([x, y, z], axis=-1))


def _unwrap_degrees(euler: np.ndarray) -> np.ndarray:
    """Remove 360-degree jumps along the time axis (shape (T, J, 3))."""
    out = np.array(euler, dtype=np.float64, copy=True)
    if out.shape[0] < 2:
        return out
    for t in range(1, out.shape[0]):
        out[t] = out[t] + 360.0 * np.round((out[t - 1] - out[t]) / 360.0)
    return out


def _euler_xyz_to_matrix(euler_deg) -> np.ndarray:
    """Inverse of :func:`_matrices_to_euler_xyz`; used by the self-check and tests."""
    x, y, z = np.radians(np.asarray(euler_deg, dtype=np.float64))
    cx, sx = np.cos(x), np.sin(x)
    cy, sy = np.cos(y), np.sin(y)
    cz, sz = np.cos(z), np.sin(z)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float64)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float64)
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float64)
    return rz @ ry @ rx


# ---------------------------------------------------------------------------
# minimal binary FBX element tree
# ---------------------------------------------------------------------------
class _Elem:
    """One FBX record: name, property list, children."""

    __slots__ = ("id", "props", "types", "elems", "_end", "_plen")

    def __init__(self, elem_id: bytes):
        if len(elem_id) > 255:
            raise ValueError(f"FBX element name too long: {elem_id!r}")
        self.id = elem_id
        self.props: list[bytes] = []  # packed property payloads
        self.types: bytearray = bytearray()
        self.elems: list["_Elem"] = []
        self._end = -1
        self._plen = -1

    # -- property helpers ---------------------------------------------------
    def _add(self, type_char: bytes, packed: bytes) -> "_Elem":
        self.types += type_char
        self.props.append(packed)
        return self

    def i32(self, value) -> "_Elem":
        return self._add(b"I", struct.pack("<i", int(value)))

    def i64(self, value) -> "_Elem":
        return self._add(b"L", struct.pack("<q", int(value)))

    def f32(self, value) -> "_Elem":
        return self._add(b"F", struct.pack("<f", float(value)))

    def f64(self, value) -> "_Elem":
        return self._add(b"D", struct.pack("<d", float(value)))

    def char(self, value: bytes) -> "_Elem":
        return self._add(b"C", value)

    def string(self, value) -> "_Elem":
        data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        return self._add(b"S", struct.pack("<I", len(data)) + data)

    def blob(self, data: bytes) -> "_Elem":
        data = bytes(data)
        return self._add(b"R", struct.pack("<I", len(data)) + data)

    def _array(self, type_char: bytes, fmt: str, values) -> "_Elem":
        arr = np.asarray(values, dtype=fmt)
        data = arr.tobytes()
        if len(data) <= 128:
            packed = struct.pack("<III", arr.size, 0, len(data)) + data
        else:
            comp = zlib.compress(data, 1)
            packed = struct.pack("<III", arr.size, 1, len(comp)) + comp
        return self._add(type_char, packed)

    def i32_array(self, values) -> "_Elem":
        return self._array(b"i", "<i4", values)

    def i64_array(self, values) -> "_Elem":
        return self._array(b"l", "<i8", values)

    def f32_array(self, values) -> "_Elem":
        return self._array(b"f", "<f4", values)

    def f64_array(self, values) -> "_Elem":
        return self._array(b"d", "<f8", values)

    # -- tree helpers -------------------------------------------------------
    def sub(self, elem_id: bytes) -> "_Elem":
        child = _Elem(elem_id)
        self.elems.append(child)
        return child

    def s32(self, elem_id: bytes, value) -> "_Elem":
        """A Blender-style "named property": a child record with one int32."""
        return self.sub(elem_id).i32(value)

    def prop70(self, name, type_name, label, flags, values=()) -> "_Elem":
        """Append one ``P:`` record to a ``Properties70`` element."""
        p = self.sub(b"P")
        p.string(name).string(type_name).string(label).string(flags)
        for kind, value in values:
            if kind == "int":
                p.i32(value)
            elif kind == "i64":
                p.i64(value)
            elif kind == "double":
                p.f64(value)
            elif kind == "float":
                p.f32(value)
            elif kind == "string":
                p.string(value)
            else:  # pragma: no cover - programming error
                raise ValueError(f"unknown property value kind {kind!r}")
        return p

    # -- serialization ------------------------------------------------------
    def _calc(self, offset: int, is_last: bool) -> int:
        offset += _ELEM_META_SIZE + 1 + len(self.id)
        self._plen = sum(1 + len(p) for p in self.props)
        offset += self._plen
        offset = self._calc_children(offset, is_last)
        self._end = offset
        return offset

    def _calc_children(self, offset: int, is_last: bool) -> int:
        if self.elems:
            last = self.elems[-1]
            for child in self.elems:
                offset = child._calc(offset, child is last)
            offset += _SENTINEL_LEN
        elif (not self.props and not is_last) or self.id in _ALWAYS_SENTINEL:
            offset += _SENTINEL_LEN
        return offset

    def _write(self, out: bytearray, is_last: bool) -> None:
        out += struct.pack("<3I", self._end, len(self.props), self._plen)
        out += bytes((len(self.id),))
        out += self.id
        for type_char, data in zip(self.types, self.props):
            out += bytes((type_char,))
            out += data
        self._write_children(out, is_last)

    def _write_children(self, out: bytearray, is_last: bool) -> None:
        if self.elems:
            last = self.elems[-1]
            for child in self.elems:
                child._write(out, child is last)
            out += _SENTINEL
        elif (not self.props and not is_last) or self.id in _ALWAYS_SENTINEL:
            out += _SENTINEL


def _serialize(root: _Elem) -> bytes:
    """Serialize a root element's children into a complete binary FBX 7.4 file."""
    out = bytearray()
    out += _HEAD_MAGIC
    out += struct.pack("<I", FBX_VERSION)

    root._calc_children(len(out), False)
    root._write_children(out, False)

    # Footer: id, four zero bytes, 16-byte aligned zero padding, version, zeros, magic.
    out += _FOOT_ID
    out += b"\x00" * 4
    pad = ((len(out) + 15) & ~15) - len(out)
    if pad == 0:
        pad = 16
    out += b"\x00" * pad
    out += struct.pack("<I", FBX_VERSION)
    out += b"\x00" * 120
    out += _FOOT_MAGIC
    return bytes(out)


def _name_class(name: str, cls: str) -> bytes:
    """``Hips\\x00\\x01Model`` -- how FBX 7.4 stores an object's name+class."""
    return f"{name}\x00\x01{cls}".encode("utf-8")


# ---------------------------------------------------------------------------
# exporter
# ---------------------------------------------------------------------------
def motion_to_fbx(
    local_rot_mats: torch.Tensor,
    root_positions: torch.Tensor,
    *,
    skeleton,
    fps: float,
    standard_tpose: bool = True,
    unit_scale: float = DEFAULT_UNIT_SCALE,
    anim_stack_name: str = "Take 001",
    tpose_lead_frame: bool = True,
) -> bytes:
    """Convert local rotations and root positions to binary FBX 7.4 bytes.

    Args:
        local_rot_mats: (T, J, 3, 3) or (1, T, J, 3, 3) local rotation matrices,
            expressed relative to the standard T-pose skeleton.
        root_positions: (T, 3) or (1, T, 3) root joint positions in meters.
        skeleton: Skeleton with ``bone_order_names``, ``joint_parents``,
            ``root_idx`` and ``neutral_joints``.
        fps: Frames per second of the clip; drives FBX key times.
        standard_tpose: If True, the FBX rest pose is the standard T-pose
            (``neutral_joints``) and the rotations are written as-is. If False, the
            rest pose is the BONES-SEED rest (``bvh_neutral_joints``) and the
            rotations are re-expressed with ``skeleton.from_standard_tpose()`` —
            the same two conventions ``motion_to_bvh`` exposes.
        unit_scale: ``UnitScaleFactor`` = how many centimeters one FBX unit stands
            for.  Coordinates are computed in meters and then written as
            ``meters * 100 / unit_scale`` file units, so the default ``1.0`` stores
            plain centimeters (what Maya writes for a cm scene) and ``100.0`` stores
            meters.
        anim_stack_name: Name of the animation stack (Maya take) in the file.
        tpose_lead_frame: If True (default), one extra frame is prepended at frame 0
            that holds the rest pose (identity local rotations, root on the T-pose
            hips), so the clip is ``0..T`` with frame 0 = clean T-pose and frames
            ``1..T`` = the motion.  HumanIK captures its T-Stance from the *current*
            frame when a source character is defined; defining on frame 0 is then
            guaranteed to capture a true T-pose instead of a mid-motion pose (which
            folds the retargeted character into a ball).

    Returns:
        Complete ``.fbx`` file content as ``bytes``.
    """
    if getattr(skeleton, "name", "") == "somaskel30":
        local_rot_mats = skeleton.to_SOMASkeleton77(local_rot_mats)
        skeleton = skeleton.somaskel77

    fps = float(fps)
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError(f"fps must be a positive number, got {fps!r}")

    rot = _coerce_batch("local_rot_mats", local_rot_mats, expected_ndim=4)
    root_xyz = _coerce_batch("root_positions", root_positions, expected_ndim=2)
    if rot.shape[0] != root_xyz.shape[0]:
        raise ValueError(
            f"local_rot_mats has T={rot.shape[0]} frames but root_positions has T={root_xyz.shape[0]}."
        )

    joint_names = list(skeleton.bone_order_names)
    parents = skeleton.joint_parents.detach().cpu().numpy().astype(int)
    root_idx = int(skeleton.root_idx)
    J = len(joint_names)
    if rot.shape[1] != J:
        raise ValueError(f"skeleton has J={J} joints but local_rot_mats has J={rot.shape[1]}.")
    T = int(rot.shape[0])
    if T == 0:
        raise ValueError("cannot export an empty clip (T=0).")

    neutral_std = skeleton.neutral_joints.detach().cpu().to(torch.float64).numpy()

    if tpose_lead_frame:
        # Frame 0 = the rest pose itself: identity local rotations put every bone on its
        # T-pose direction, and the root sits on the T-pose hips.  Prepending this in
        # *standard T-pose* space means the --standard_tpose=False branch below still
        # converts it correctly to the BONES-SEED expression of the same T-pose.
        rot = np.concatenate(
            [np.broadcast_to(np.eye(3, dtype=np.float64), (1, J, 3, 3)).copy(), rot], axis=0
        )
        root_xyz = np.concatenate([neutral_std[root_idx][None, :].copy(), root_xyz], axis=0)
        T += 1

    if standard_tpose:
        neutral = neutral_std
    else:
        # Same convention switch as motion_to_bvh(standard_tpose=False): re-express the
        # rotations on the BONES-SEED rest pose and use that rest for the FBX skeleton.
        rot_t = torch.as_tensor(rot, dtype=torch.float64, device=skeleton.neutral_joints.device)
        rot_t, _ = skeleton.from_standard_tpose(rot_t)
        rot = rot_t.detach().cpu().to(torch.float64).numpy()
        neutral = skeleton.bvh_neutral_joints.detach().cpu().to(torch.float64).numpy()

    euler = _unwrap_degrees(_matrices_to_euler_xyz(rot))  # (T, J, 3), degrees
    ktimes = np.array([int(round(t * KTIME_PER_SECOND / fps)) for t in range(T)], dtype=np.int64)

    # File units per meter: meters * len_k lands in file units, and UnitScaleFactor
    # tells the reader how many cm one file unit is.
    len_k = 100.0 / float(unit_scale)

    rest_trans = np.zeros((J, 3), dtype=np.float64)
    for i in range(J):
        rest_trans[i] = neutral[i] if i == root_idx else neutral[i] - neutral[int(parents[i])]
    rest_trans *= len_k

    # --- ids (any distinct int64 values work) -----------------------------
    _next = [1000000]

    def new_id() -> int:
        _next[0] += 1
        return _next[0]

    model_ids = [new_id() for _ in range(J)]
    attr_ids = [new_id() for _ in range(J)]
    stack_id = new_id()
    layer_id = new_id()
    doc_id = new_id()

    hierarchy: list[tuple[bytes, int, int]] = []  # (kind, src, dst)
    prop_conns: list[tuple[bytes, int, int, bytes]] = []  # OP: src, dst, property

    root = _Elem(b"")

    # --- header -----------------------------------------------------------
    hdr = root.sub(b"FBXHeaderExtension")
    hdr.s32(b"FBXHeaderVersion", FBX_HEADER_VERSION)
    hdr.s32(b"FBXVersion", FBX_VERSION)
    hdr.s32(b"EncryptionType", 0)
    stamp = hdr.sub(b"CreationTimeStamp")
    stamp.s32(b"Version", 1000)
    for tag, value in (
        (b"Year", 1970),
        (b"Month", 1),
        (b"Day", 1),
        (b"Hour", 10),
        (b"Minute", 0),
        (b"Second", 0),
        (b"Millisecond", 0),
    ):
        stamp.s32(tag, value)
    hdr.sub(b"Creator").string("Kimodo FBX exporter")
    # SceneInfo is mandatory for a fully valid file ("seems mandatory" per Blender).
    scene_info = hdr.sub(b"SceneInfo")
    scene_info.string(b"GlobalInfo\x00\x01SceneInfo")
    scene_info.string("UserData")
    scene_info.sub(b"Type").string("UserData")
    scene_info.s32(b"Version", FBX_SCENEINFO_VERSION)
    meta = scene_info.sub(b"MetaData")
    meta.s32(b"Version", FBX_SCENEINFO_VERSION)
    for tag in (b"Title", b"Subject", b"Author", b"Keywords", b"Revision", b"Comment"):
        meta.sub(tag).string("")

    # FileId / CreationTime / Creator are root-level records (not properties of the root).
    root.sub(b"FileId").blob(_FILE_ID)
    root.sub(b"CreationTime").string(_CREATION_TIME)
    root.sub(b"Creator").string("Kimodo FBX exporter")

    # --- global settings --------------------------------------------------
    gs = root.sub(b"GlobalSettings")
    gs.s32(b"Version", FBX_GLOBALSETTINGS_VERSION)
    props = gs.sub(b"Properties70")
    props.prop70("UpAxis", "int", "Integer", "", [("int", 1)])
    props.prop70("UpAxisSign", "int", "Integer", "", [("int", 1)])
    props.prop70("FrontAxis", "int", "Integer", "", [("int", 2)])
    props.prop70("FrontAxisSign", "int", "Integer", "", [("int", 1)])
    props.prop70("CoordAxis", "int", "Integer", "", [("int", 0)])
    props.prop70("CoordAxisSign", "int", "Integer", "", [("int", 1)])
    props.prop70("OriginalUpAxis", "int", "Integer", "", [("int", 1)])
    props.prop70("OriginalUpAxisSign", "int", "Integer", "", [("int", 1)])
    props.prop70("UnitScaleFactor", "double", "Number", "", [("double", float(unit_scale))])
    props.prop70("OriginalUnitScaleFactor", "double", "Number", "", [("double", float(unit_scale))])
    props.prop70("AmbientColor", "ColorRGB", "Color", "", [("double", 0.0)] * 3)
    props.prop70("DefaultCamera", "KString", "", "", [("string", "Producer Perspective")])
    props.prop70("TimeMode", "enum", "", "", [("int", 0)])  # 0 = default (frames per second)
    props.prop70("TimeSpanStart", "KTime", "Time", "", [("i64", 0)])
    props.prop70("TimeSpanStop", "KTime", "Time", "", [("i64", int(ktimes[-1]))])
    props.prop70("CustomFrameRate", "double", "Number", "", [("double", fps)])

    # --- documents --------------------------------------------------------
    docs = root.sub(b"Documents")
    docs.s32(b"Count", 1)
    doc = docs.sub(b"Document")
    doc.i64(doc_id)
    doc.string("Scene")
    doc.string("Scene")
    dprops = doc.sub(b"Properties70")
    dprops.prop70("SourceObject", "object", "", "", [])
    dprops.prop70("ActiveAnimStackName", "KString", "", "", [("string", anim_stack_name)])
    doc.sub(b"RootNode").i64(0)

    root.sub(b"References")

    # --- definitions ------------------------------------------------------
    n_curve_nodes = 2 * J
    n_curves = 6 * J
    defs = root.sub(b"Definitions")
    defs.s32(b"Version", FBX_TEMPLATES_VERSION)
    defs.s32(b"Count", 2 * J + 3 + n_curve_nodes + n_curves)
    for type_name, count, template in (
        ("GlobalSettings", 1, None),
        ("Model", J, b"FbxNode"),
        ("NodeAttribute", J, None),
        ("AnimationStack", 1, b"FbxAnimStack"),
        ("AnimationLayer", 1, b"FbxAnimLayer"),
        ("AnimationCurveNode", n_curve_nodes, b"FbxAnimCurveNode"),
        ("AnimationCurve", n_curves, None),
    ):
        ot = defs.sub(b"ObjectType")
        ot.string(type_name)
        ot.s32(b"Count", count)
        if template is not None:
            ot.sub(b"PropertyTemplate").string(template).sub(b"Properties70")

    # --- objects ----------------------------------------------------------
    objects = root.sub(b"Objects")

    for i, name in enumerate(joint_names):
        attr = objects.sub(b"NodeAttribute")
        attr.i64(attr_ids[i])
        attr.string(_name_class(name, "NodeAttribute"))
        attr.string("LimbNode")
        attr.sub(b"TypeFlags").string("Skeleton")
        attr.sub(b"Properties70")
        hierarchy.append((b"OO", attr_ids[i], model_ids[i]))

        model = objects.sub(b"Model")
        model.i64(model_ids[i])
        model.string(_name_class(name, "Model"))
        model.string("LimbNode")
        model.s32(b"Version", FBX_MODELS_VERSION)
        mprops = model.sub(b"Properties70")
        mprops.prop70("RotationActive", "bool", "", "", [("int", 1)])
        mprops.prop70("InheritType", "enum", "", "", [("int", 1)])
        mprops.prop70("ScalingMax", "Vector3D", "Vector", "", [("double", 0.0)] * 3)
        mprops.prop70("DefaultAttributeIndex", "int", "Integer", "", [("int", 0)])
        mprops.prop70("Lcl Translation", "Lcl Translation", "", "A", [("double", float(v)) for v in rest_trans[i]])
        mprops.prop70("Lcl Rotation", "Lcl Rotation", "", "A", [("double", 0.0)] * 3)
        mprops.prop70("Lcl Scaling", "Lcl Scaling", "", "A", [("double", 1.0)] * 3)
        model.s32(b"MultiLayer", 0)
        model.s32(b"MultiTake", 0)
        model.sub(b"Shading").char(b"\x01")
        model.sub(b"Culling").string("CullingOff")

    # --- animation stack / layer -----------------------------------------
    stack = objects.sub(b"AnimationStack")
    stack.i64(stack_id)
    stack.string(f"{anim_stack_name}\x00\x01AnimStack".encode("utf-8"))
    stack.string("")
    sprops = stack.sub(b"Properties70")
    last_ktime = int(ktimes[-1])
    sprops.prop70("LocalStart", "KTime", "Time", "", [("i64", 0)])
    sprops.prop70("LocalStop", "KTime", "Time", "", [("i64", last_ktime)])
    sprops.prop70("ReferenceStart", "KTime", "Time", "", [("i64", 0)])
    sprops.prop70("ReferenceStop", "KTime", "Time", "", [("i64", last_ktime)])

    layer = objects.sub(b"AnimationLayer")
    layer.i64(layer_id)
    layer.string(f"{anim_stack_name}\x00\x01AnimLayer".encode("utf-8"))
    layer.string("")

    def add_curve_node(channel: str, default_values: np.ndarray) -> int:
        node_id = new_id()
        node = objects.sub(b"AnimationCurveNode")
        node.i64(node_id)
        node.string(f"{channel}\x00\x01AnimCurveNode".encode("utf-8"))
        node.string("")
        nprops = node.sub(b"Properties70")
        for axis, value in zip("XYZ", default_values):
            nprops.prop70(f"d|{axis}", "Number", "", "A", [("double", float(value))])
        hierarchy.append((b"OO", node_id, layer_id))
        return node_id

    def add_curve(series: np.ndarray) -> int:
        curve_id = new_id()
        curve = objects.sub(b"AnimationCurve")
        curve.i64(curve_id)
        curve.string(b"\x00\x01AnimCurve")
        curve.string("")
        curve.sub(b"Default").f64(float(series[0]))
        curve.s32(b"KeyVer", FBX_ANIM_KEY_VERSION)
        curve.sub(b"KeyTime").i64_array(ktimes[: series.size])
        curve.sub(b"KeyValueFloat").f32_array(np.asarray(series, dtype=np.float32))
        curve.sub(b"KeyAttrFlags").i32_array([KEY_ATTR_FLAGS])
        curve.sub(b"KeyAttrDataFloat").f32_array(KEY_ATTR_DATA_FLOAT)
        curve.sub(b"KeyAttrRefCount").i32_array([int(series.size)])
        return curve_id

    def add_channel(model_id: int, channel: str, prop_name: bytes, series: np.ndarray) -> None:
        """series: (T, 3) channel values; constant axes collapse to a single key."""
        node_id = add_curve_node(channel, series[0])
        prop_conns.append((b"OP", node_id, model_id, prop_name))
        for axis in range(3):
            column = series[:, axis]
            if float(np.ptp(column)) <= 1e-9:
                column = column[:1]
            curve_id = add_curve(column)
            prop_conns.append((b"OP", curve_id, node_id, f"d|{'XYZ'[axis]}".encode()))

    for i in range(J):
        trans = np.tile(rest_trans[i], (T, 1))
        if i == root_idx:
            trans[:, :] = root_xyz * len_k
        add_channel(model_ids[i], "T", b"Lcl Translation", trans)
        add_channel(model_ids[i], "R", b"Lcl Rotation", euler[:, i, :])

    # --- connections ------------------------------------------------------
    # Hierarchy first: Hips to the scene root, then child -> parent for the rest.
    hierarchy.insert(0, (b"OO", model_ids[root_idx], 0))
    for i, p in enumerate(parents):
        if i == root_idx or int(p) < 0:
            continue
        hierarchy.append((b"OO", model_ids[i], model_ids[int(p)]))
    hierarchy.append((b"OO", layer_id, stack_id))

    conns = root.sub(b"Connections")

    def add_conn(kind: bytes, src: int, dst: int, prop: bytes | None = None) -> None:
        e = conns.sub(b"C")
        e.string(kind).i64(src).i64(dst)
        if prop is not None:
            e.string(prop)

    for kind, src, dst in hierarchy:
        add_conn(kind, src, dst)
    for kind, src, dst, prop in prop_conns:
        add_conn(kind, src, dst, prop)

    # --- takes (legacy take table, expected by older importers) -----------
    takes = root.sub(b"Takes")
    takes.sub(b"Current").string("")
    take = takes.sub(b"Take").string(anim_stack_name)
    take.sub(b"FileName").string(f"{anim_stack_name}.tak")
    take.sub(b"LocalTime").i64(0).i64(0)
    take.sub(b"ReferenceTime").i64(0).i64(0)

    return _serialize(root)


def motion_to_fbx_bytes(
    local_rot_mats: torch.Tensor,
    root_positions: torch.Tensor,
    *,
    skeleton,
    fps: float,
    standard_tpose: bool = True,
    unit_scale: float = DEFAULT_UNIT_SCALE,
    anim_stack_name: str = "Take 001",
    tpose_lead_frame: bool = True,
) -> bytes:
    """Alias of :func:`motion_to_fbx`, kept for symmetry with the BVH helpers."""
    return motion_to_fbx(
        local_rot_mats,
        root_positions,
        skeleton=skeleton,
        fps=fps,
        standard_tpose=standard_tpose,
        unit_scale=unit_scale,
        anim_stack_name=anim_stack_name,
        tpose_lead_frame=tpose_lead_frame,
    )


def save_motion_fbx(
    path: Union[str, Path],
    local_rot_mats: torch.Tensor,
    root_positions: torch.Tensor,
    *,
    skeleton,
    fps: float,
    standard_tpose: bool = True,
    unit_scale: float = DEFAULT_UNIT_SCALE,
    anim_stack_name: str = "Take 001",
    tpose_lead_frame: bool = True,
) -> None:
    """Write local rotations and root positions to a binary FBX file at the given path."""
    data = motion_to_fbx(
        local_rot_mats,
        root_positions,
        skeleton=skeleton,
        fps=fps,
        standard_tpose=standard_tpose,
        unit_scale=unit_scale,
        anim_stack_name=anim_stack_name,
        tpose_lead_frame=tpose_lead_frame,
    )
    Path(path).write_bytes(data)
