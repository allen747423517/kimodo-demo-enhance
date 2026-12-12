#!/usr/bin/env python3
"""把本仓库的增强文件部署到一份本地 Kimodo 上。

用法：
    python 部署.py --kimodo-root "D:\\Kimodo" --dry-run    # 只看会改哪些
    python 部署.py --kimodo-root "D:\\Kimodo"              # 真正覆盖

--kimodo-root 指向包含 kimodo/ 子目录的那一层（即 Kimodo 包根）。
如果指向的目录本身就是 kimodo 包（下面直接是 demo/），也能识别。

覆盖前会把目标文件另存为 <原文件名>.bak_升级前_<时间戳>，可以随时回滚。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_PKG = REPO_ROOT / "kimodo"

REQUIRED_MARKERS = ("demo/generation.py", "demo/ui.py", "exports/__init__.py")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


MAX_DEPTH = 3


def _is_pkg(p: Path) -> bool:
    return (p / "demo" / "generation.py").is_file() and (p / "demo" / "ui.py").is_file()


def resolve_package(root: Path) -> tuple[Path, str]:
    """在 root 及其子孙（最多 3 层）里找 Kimodo 包目录。"""
    root = root.expanduser().resolve()
    if not root.exists():
        raise SystemExit(f"路径不存在：{root}")

    if _is_pkg(root):
        return root, "root 自身"

    level = [root]
    for depth in range(1, MAX_DEPTH + 1):
        nxt = []
        for parent in level:
            try:
                children = [c for c in parent.iterdir() if c.is_dir()]
            except PermissionError:
                continue
            for child in sorted(children):
                if child.name in {"__pycache__", ".git", ".venv", "models", "deps", "python"}:
                    continue
                if _is_pkg(child):
                    return child, f"向下 {depth} 层：{child.relative_to(root)}"
                nxt.append(child)
        level = nxt
        if not level:
            break

    raise SystemExit(
        f"在 {root} 及下面 3 层里没找到 Kimodo 包目录（应包含 demo/generation.py）。\n"
        f"请把 --kimodo-root 指向解压后的 Kimodo 根目录。"
    )


def collect() -> list[Path]:
    files = []
    for p in SRC_PKG.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            files.append(p.relative_to(SRC_PKG))
    return sorted(files)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    ap = argparse.ArgumentParser(description="部署 Kimodo demo 增强补丁")
    ap.add_argument("--kimodo-root", required=True, help="Kimodo 包根目录")
    ap.add_argument("--dry-run", action="store_true", help="只列出将要改动的文件")
    ap.add_argument("--no-backup", action="store_true", help="不生成 .bak_升级前_* 备份（不建议）")
    args = ap.parse_args()

    pkg, how = resolve_package(Path(args.kimodo_root))
    print(f"目标 Kimodo 包目录：{pkg}   （识别方式：{how}）")

    # 防呆：目标就是补丁自带的那份源码时，复制会变成"自己拷自己"，结果 0 改动却报成功。
    if pkg.resolve() == SRC_PKG.resolve():
        raise SystemExit(
            "\n错误：--kimodo-root 指到了补丁自带的 kimodo 目录上，源和目标是同一份，"
            "这样跑等于什么也没做。\n"
            "请把 --kimodo-root 指向真正要升级的那份 Kimodo 根目录"
            "（例如 D:\\Kimodo，或解压出来的 Kimodo离线包 那一层）。\n"
            "提示：补丁包不要解压进 Kimodo 根目录里面，放在外面的任意位置都可以。"
        )

    missing = [m for m in REQUIRED_MARKERS if not (pkg / m).is_file()]
    if missing:
        print(f"警告：目标目录缺少这些文件 {missing}，可能不是完整的 Kimodo 包。")

    rels = collect()
    print(f"待部署文件：{len(rels)} 个\n")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    changed = same = 0
    backups: list[Path] = []

    for rel in rels:
        src = SRC_PKG / rel
        dst = pkg / rel
        dst.parent.mkdir(parents=True, exist_ok=True)

        src_hash = sha256(src)
        if dst.exists():
            dst_hash = sha256(dst)
            if dst_hash == src_hash:
                print(f"  = {rel.as_posix()}  已是最新，跳过")
                same += 1
                continue
            rel_txt = "覆盖"
            if not args.no_backup:
                bak = dst.with_name(dst.name + f".bak_升级前_{ts}")
                if args.dry_run:
                    print(f"  ~ {rel.as_posix()}  将备份为 {bak.name}")
                else:
                    shutil.copy2(dst, bak)
                    backups.append(bak)
        else:
            rel_txt = "新增"

        if args.dry_run:
            print(f"  {('+' if rel_txt == '新增' else '*')} {rel.as_posix()}  将{rel_txt}")
        else:
            shutil.copy2(src, dst)
            ok = sha256(dst) == src_hash
            print(f"  {'OK' if ok else 'FAIL'} {rel.as_posix()}  {rel_txt}  sha256={src_hash[:12]}")
            if not ok:
                print("    校验失败，部署中止。", file=sys.stderr)
                return 2
        changed += 1

    print()
    if args.dry_run:
        print(f"[预演] 将改动 {changed} 个文件，{same} 个已是最新。加不加 --dry-run 决定是否真的写。")
    else:
        print(f"完成：改动 {changed} 个文件，{same} 个已是最新。")
        if backups:
            print(f"已生成 {len(backups)} 份备份（后缀 .bak_升级前_{ts}），回滚时把它们改回原名即可。")
        print("\n下一步：重启 Kimodo，打开 demo 页面，左侧「生成」面板应能看到「项目（存档 / 自动恢复）」。")
        print("提示：如果用的是配套启动器，重启会拿 ui_zh.py.bak 覆盖 ui.py，")
        print("     所以这两个 .bak 必须和 ui.py 一起部署——本脚本已经一起处理了。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())