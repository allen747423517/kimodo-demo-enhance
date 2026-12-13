"""
Kimodo 一键启动器
类似秋葉ComfyUI启动器风格
- 环境检测（Python 依赖 / 系统依赖 / 模型文件）
- 启动时后台联网检查模型版本，模型行提供「下载 / 更新」按钮，由用户手动决定是否更新
"""
import os
import sys
import json
import socket
import shutil
import subprocess
import threading
import urllib.request
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import webbrowser

# ============ 配置 ============
# 兼容 PyInstaller 打包后的 exe
if getattr(sys, 'frozen', False):
    # 打包后的 exe 运行时
    PROJECT_DIR = Path(sys.executable).parent.resolve()
else:
    # 普通 Python 运行时
    PROJECT_DIR = Path(__file__).parent.resolve()

VENV_DIR = PROJECT_DIR / ".venv"
VENV_PYTHON = VENV_DIR / "Scripts" / "python.exe"
VENV_PIP = VENV_DIR / "Scripts" / "pip.exe"
VENV_KIMODO_DEMO = VENV_DIR / "Scripts" / "kimodo_demo.exe"
VENV_HF_CLI = VENV_DIR / "Scripts" / "hf.exe"

# 文件夹路径
INPUT_DIR = PROJECT_DIR / "input"
OUTPUT_DIR = PROJECT_DIR / "output"
CUSTOM_NODES_DIR = PROJECT_DIR / "kimodo"

# 模型缓存目录
HF_CACHE_DIR = Path.home() / ".cache" / "huggingface" / "hub"
HF_TOKEN_FILE = Path.home() / ".cache" / "huggingface" / "token"

# Kimodo Demo 地址
KIMODO_URL = "http://127.0.0.1:7860"

# 网络代理候选（本地常用）；按顺序探测，探测不到则直连
PROXY_CANDIDATES = [
    ("127.0.0.1", 7890),   # Clash / FlClash 混合端口
    ("127.0.0.1", 7891),
    ("127.0.0.1", 7897),
    ("127.0.0.1", 8001),
    ("127.0.0.1", 10809),
    ("127.0.0.1", 10808),
]
PROXY_HOST = "127.0.0.1"
PROXY_PORT = 7890
HF_API_BASE = "https://huggingface.co/api/models"
NET_TIMEOUT = 6


# ============ 界面语言 ============
# 与 Kimodo 网页界面共用包根的 lang.json：网页端四语，启动器只有中/英两套界面。
# 选日/俄时启动器回落英文，网页仍按所选语言显示。
LANG_FILE = PROJECT_DIR / "lang.json"
SUPPORTED_LANGS = ("zh", "en", "ja", "ru")
LANG_DISPLAY = {"zh": "中文", "en": "English", "ja": "日本語", "ru": "Русский"}

_LANG = "zh"


def read_lang() -> str:
    """读 lang.json，非法或读不到时回落中文。"""
    try:
        data = json.loads(LANG_FILE.read_text(encoding="utf-8"))
        code = str(data.get("lang", "zh")).strip().lower()
        return code if code in SUPPORTED_LANGS else "zh"
    except Exception:
        return "zh"


def save_lang(code: str) -> str:
    """写 lang.json，返回实际写入的语言代码。"""
    code = code if code in SUPPORTED_LANGS else "zh"
    try:
        LANG_FILE.write_text(
            json.dumps({"lang": code}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        pass
    return code


def launcher_lang() -> str:
    """启动器自身界面语言：只有 zh / en，日俄回落 en。"""
    return "zh" if read_lang() == "zh" else "en"


def T(key: str, **kw) -> str:
    """按当前界面语言取文案，缺失 key 时回退中文。"""
    table = TEXTS.get(_LANG) or TEXTS["zh"]
    s = table.get(key)
    if s is None:
        s = TEXTS["zh"].get(key, key)
    return s.format(**kw) if kw else s


def dep_name(dep: dict) -> str:
    """依赖/模型显示名：英文界面取 name_en。"""
    if _LANG == "en":
        return dep.get("name_en") or dep.get("name", "")
    return dep.get("name", "")


TEXTS = {
    "zh": {
        "app_title": "Kimodo 一键启动器",
        "hero_title": "🚀 Kimodo 一键启动器",
        "hero_sub": "NVIDIA Spatial Intelligence Lab · 文本生成3D动作",
        "sec_folder": "📁 文件夹快捷入口",
        "btn_root": "根目录",
        "btn_custom": "自定义节点",
        "btn_input": "输入内容",
        "btn_output": "输出动作",
        "sec_python": "📦 Python 依赖",
        "sec_system": "⚙️ 系统依赖",
        "sec_required": "🧠 必需模型（启动前需就绪）",
        "sec_optional": "📚 官方其他模型（可选，手动下载）",
        "checking": "⏳ 检查中...",
        "ready": "就绪",
        "status_idle": "⚪ 未启动",
        "status_loading": "🟡 正在加载模型...",
        "status_running": "🟢 运行中",
        "status_failed": "🔴 启动失败",
        "status_stopped": "⚪ 已停止",
        "device_checking": "🖥️ 计算设备：检测中…",
        "sec_options": "⚙️ 启动选项",
        "label_lang": "界面语言：",
        "hint_lang_fallback": "启动器暂无{lang}界面，以英文显示；网页界面仍为{lang}。",
        "name_ja": "日文",
        "name_ru": "俄文",
        "btn_refresh": "🔄 刷新检测",
        "btn_checkupd": "🔍 检查模型更新",
        "btn_install": "📥 一键安装缺失项",
        "btn_stop": "⏹️ 停止服务",
        "btn_start": "▶️ 启动 Kimodo",
        "btn_starting": "⏳ 启动中...",
        "btn_running": "✅ 运行中",

        "dev_gpu": "🖥️ 计算设备：GPU (cuda:0) · {name} · 显存 {free:.1f}/{total:.1f} GB 可用",
        "dev_cpu_warn": "🖥️ 计算设备：CPU ⚠️ 未启用显卡（已检测到 {name}，检查 torch 是否为 CUDA 版）",
        "dev_gpu_free": "🖥️ 显卡：{name} · 显存 {free:.1f}/{total:.1f} GB 可用",
        "dev_gpu_tight": "🖥️ 显卡：{name} · 显存仅剩 {free:.1f}/{total:.1f} GB（偏紧，建议关掉占显存的程序）",
        "dev_gpu_nocard": "🖥️ 计算设备：GPU (cuda:0)",
        "dev_cpu_nocard": "🖥️ 计算设备：CPU（未检测到 NVIDIA 显卡）",
        "dev_none": "🖥️ 计算设备：未检测到 NVIDIA 显卡",

        "st_not_installed": "未安装",
        "st_installed": "已安装 ({v})",
        "st_installed_bare": "已安装",
        "st_not_downloaded": "未下载",
        "st_incomplete": "不完整 ({n} MB)",
        "st_ready": "已就绪 ({n} MB)",

        "dep_ok": "✅ {name}: {msg}",
        "dep_warn": "⚠️ {name}: {msg}",
        "dep_sys_warn": "⚠️ {name}: {msg}（不影响启动）",
        "dep_missing": "❌ {name}: {msg}",
        "all_ok_warn": "✅ 核心环境已就绪，可以启动！（有警告项）",
        "all_ok": "✅ 所有环境已就绪，可以启动！",
        "all_missing": "❌ 核心依赖缺失，请点击「一键安装缺失项」",

        "mdl_missing": "❌ {name}: 未下载",
        "mdl_incomplete": "⚠️ {name}: {msg}",
        "mdl_checking": "✅ {name}: {msg}（检查更新中…）",
        "mdl_offline": "✅ {name}: {msg}（离线，未核对版本）",
        "mdl_latest": "✅ {name}: {msg} · 已是最新",
        "mdl_update": "🔄 {name}: 有新版本可更新",
        "act_download": "📥 下载",
        "act_fill": "📥 补全",
        "act_update": "🔄 更新",
        "act_offline": "⚠ 离线",
        "act_latest": "✓ 最新",
        "act_ellipsis": "…",

        "upd_checking": "🔍 正在联网检查模型版本...",
        "upd_unreachable": "⚠ 无法连接 Hugging Face（请开启代理后点「检查模型更新」），已按本地状态显示",
        "upd_done": "✅ 模型版本检查完成，可更新的模型已标注「更新」按钮",

        "dlg_tip": "提示",
        "dlg_busy_download": "正在下载其他模型，请稍候...",
        "dlg_busy_install": "正在安装中，请稍候...",
        "dlg_busy_lang": "正在下载或安装中，暂时不能切换界面语言。",
        "dlg_ready": "所有环境都已就绪！",
        "dlg_confirm_dl_title": "确认下载",
        "dlg_confirm_dl_body": "即将下载模型：\n{repo}\n\n需要联网（建议开启代理），模型较大可能耗时较长。是否继续？",
        "dlg_confirm_fill_title": "确认补全",
        "dlg_confirm_fill_body": "即将补全模型：\n{repo}\n\n需要联网（建议开启代理），模型较大可能耗时较长。是否继续？",
        "dlg_confirm_upd_title": "确认更新",
        "dlg_confirm_upd_body": "即将更新模型：\n{repo}\n\n需要联网（建议开启代理），模型较大可能耗时较长。是否继续？",
        "prog_downloading": "⏳ 正在下载: {repo}...",
        "prog_filling": "⏳ 正在补全: {repo}...",
        "prog_updating": "⏳ 正在更新: {repo}...",
        "act_downloading": "⏳ 下载中",
        "dlg_done_title": "完成",
        "dlg_model_done": "模型 {repo} 处理完成！",
        "dlg_install_title": "确认安装",
        "dlg_install_body": "即将安装以下缺失项：\n\n{names}\n\n需要联网下载，可能需要较长时间。是否继续？",
        "prog_installing": "正在安装 ({i}/{n}): {name}",
        "dlg_install_done": "安装完成！",

        "dlg_already_running": "Kimodo 已经在运行中！",
        "dlg_start_failed_title": "启动失败",
        "dlg_start_failed_body": "启动失败：\n{err}",
        "prog_loading": "⏳ 正在加载模型，请等待 1-3 分钟...",
        "prog_started": "✅ Kimodo 已启动，访问地址: {url}",
        "prog_failed": "❌ Kimodo 启动失败，服务器未就绪",
        "dlg_started_title": "启动成功",
        "dlg_started_body": "Kimodo 已启动！\n\n访问地址: {url}\n\n是否现在打开浏览器？",
        "dlg_crash_err": "\n\n错误信息: {err}",
        "dlg_crash_body": "Kimodo 服务器未能正常启动！{detail}\n\n请检查后重试。",
        "dlg_stop_title": "确认停止",
        "dlg_stop_body": "确定要停止 Kimodo 服务器吗？\n（会关闭所有相关进程）",
        "prog_stopped": "✅ 已停止 Kimodo 服务器（所有相关进程）",
        "dlg_quit_title": "确认退出",
        "dlg_quit_body": "Kimodo 正在运行中，确定要退出并停止服务器吗？",
    },
    "en": {
        "app_title": "Kimodo Launcher",
        "hero_title": "🚀 Kimodo Launcher",
        "hero_sub": "NVIDIA Spatial Intelligence Lab · text-to-3D motion",
        "sec_folder": "📁 Quick Folders",
        "btn_root": "Root",
        "btn_custom": "Custom Nodes",
        "btn_input": "Input",
        "btn_output": "Output",
        "sec_python": "📦 Python Dependencies",
        "sec_system": "⚙️ System Dependencies",
        "sec_required": "🧠 Required Models (must be ready)",
        "sec_optional": "📚 Optional Official Models (manual download)",
        "checking": "⏳ Checking...",
        "ready": "Ready",
        "status_idle": "⚪ Not running",
        "status_loading": "🟡 Loading models...",
        "status_running": "🟢 Running",
        "status_failed": "🔴 Launch failed",
        "status_stopped": "⚪ Stopped",
        "device_checking": "🖥️ Compute device: detecting…",
        "sec_options": "⚙️ Launch Options",
        "label_lang": "Interface language: ",
        "hint_lang_fallback": "The launcher has no {lang} interface yet and will use English. The web interface will still use {lang}.",
        "name_ja": "Japanese",
        "name_ru": "Russian",
        "btn_refresh": "🔄 Re-check",
        "btn_checkupd": "🔍 Check Model Updates",
        "btn_install": "📥 Install Missing",
        "btn_stop": "⏹️ Stop Server",
        "btn_start": "▶️ Start Kimodo",
        "btn_starting": "⏳ Starting...",
        "btn_running": "✅ Running",

        "dev_gpu": "🖥️ Device: GPU (cuda:0) · {name} · VRAM {free:.1f}/{total:.1f} GB free",
        "dev_cpu_warn": "🖥️ Device: CPU ⚠️ GPU not used ({name} found — check that torch is a CUDA build)",
        "dev_gpu_free": "🖥️ GPU: {name} · VRAM {free:.1f}/{total:.1f} GB free",
        "dev_gpu_tight": "🖥️ GPU: {name} · only {free:.1f}/{total:.1f} GB free (tight — close VRAM-heavy apps)",
        "dev_gpu_nocard": "🖥️ Device: GPU (cuda:0)",
        "dev_cpu_nocard": "🖥️ Device: CPU (no NVIDIA GPU found)",
        "dev_none": "🖥️ Device: no NVIDIA GPU found",

        "st_not_installed": "not installed",
        "st_installed": "installed ({v})",
        "st_installed_bare": "installed",
        "st_not_downloaded": "not downloaded",
        "st_incomplete": "incomplete ({n} MB)",
        "st_ready": "ready ({n} MB)",

        "dep_ok": "✅ {name}: {msg}",
        "dep_warn": "⚠️ {name}: {msg}",
        "dep_sys_warn": "⚠️ {name}: {msg} (does not block launch)",
        "dep_missing": "❌ {name}: {msg}",
        "all_ok_warn": "✅ Core environment ready — you can launch (with warnings)",
        "all_ok": "✅ All checks passed — you can launch!",
        "all_missing": "❌ Core dependencies missing — click \"Install Missing\"",

        "mdl_missing": "❌ {name}: not downloaded",
        "mdl_incomplete": "⚠️ {name}: {msg}",
        "mdl_checking": "✅ {name}: {msg} (checking update…)",
        "mdl_offline": "✅ {name}: {msg} (offline, version unverified)",
        "mdl_latest": "✅ {name}: {msg} · latest",
        "mdl_update": "🔄 {name}: update available",
        "act_download": "📥 Download",
        "act_fill": "📥 Complete",
        "act_update": "🔄 Update",
        "act_offline": "⚠ Offline",
        "act_latest": "✓ Latest",
        "act_ellipsis": "…",

        "upd_checking": "🔍 Checking model versions online...",
        "upd_unreachable": "⚠ Cannot reach Hugging Face (enable your proxy, then click \"Check Model Updates\"). Showing local state.",
        "upd_done": "✅ Version check finished. Updatable models show an Update button.",

        "dlg_tip": "Notice",
        "dlg_busy_download": "Another model is downloading, please wait...",
        "dlg_busy_install": "Installation in progress, please wait...",
        "dlg_busy_lang": "Cannot switch language while downloading or installing.",
        "dlg_ready": "Everything is ready!",
        "dlg_confirm_dl_title": "Confirm download",
        "dlg_confirm_dl_body": "About to download:\n{repo}\n\nRequires internet (a proxy is recommended). Large models can take a long time. Continue?",
        "dlg_confirm_fill_title": "Confirm completion",
        "dlg_confirm_fill_body": "About to complete:\n{repo}\n\nRequires internet (a proxy is recommended). Large models can take a long time. Continue?",
        "dlg_confirm_upd_title": "Confirm update",
        "dlg_confirm_upd_body": "About to update:\n{repo}\n\nRequires internet (a proxy is recommended). Large models can take a long time. Continue?",
        "prog_downloading": "⏳ Downloading: {repo}...",
        "prog_filling": "⏳ Completing: {repo}...",
        "prog_updating": "⏳ Updating: {repo}...",
        "act_downloading": "⏳ Downloading",
        "dlg_done_title": "Done",
        "dlg_model_done": "Model {repo} is ready!",
        "dlg_install_title": "Confirm install",
        "dlg_install_body": "About to install the following:\n\n{names}\n\nThis needs internet and may take a while. Continue?",
        "prog_installing": "Installing ({i}/{n}): {name}",
        "dlg_install_done": "Installation complete!",

        "dlg_already_running": "Kimodo is already running!",
        "dlg_start_failed_title": "Launch failed",
        "dlg_start_failed_body": "Failed to launch:\n{err}",
        "prog_loading": "⏳ Loading models, please wait 1-3 minutes...",
        "prog_started": "✅ Kimodo started — {url}",
        "prog_failed": "❌ Kimodo failed to start — server not ready",
        "dlg_started_title": "Started",
        "dlg_started_body": "Kimodo is running!\n\nAddress: {url}\n\nOpen it in your browser now?",
        "dlg_crash_err": "\n\nError: {err}",
        "dlg_crash_body": "The Kimodo server did not start properly!{detail}\n\nPlease check and try again.",
        "dlg_stop_title": "Confirm stop",
        "dlg_stop_body": "Stop the Kimodo server?\n(All related processes will be closed)",
        "prog_stopped": "✅ Kimodo server stopped (all related processes)",
        "dlg_quit_title": "Confirm exit",
        "dlg_quit_body": "Kimodo is running. Exit and stop the server?",
    },
}


# ============ 环境检测项定义 ============
# Python 依赖包检测
PYTHON_DEPS = [
    {"name": "PyTorch (深度学习框架)", "name_en": "PyTorch (deep learning)", "package": "torch", "min_version": "2.0"},
    {"name": "Transformers (模型加载)", "name_en": "Transformers (model loading)", "package": "transformers", "min_version": "4.40"},
    {"name": "Hugging Face Hub (模型下载)", "name_en": "Hugging Face Hub (model download)", "package": "huggingface_hub", "min_version": "0.20"},
    {"name": "Viser (3D界面框架)", "name_en": "Viser (3D UI framework)", "package": "viser", "min_version": "1.0"},
    {"name": "NumPy (数值计算)", "name_en": "NumPy (numerics)", "package": "numpy", "min_version": "1.24"},
    {"name": "SciPy (科学计算)", "name_en": "SciPy (scientific computing)", "package": "scipy", "min_version": "1.10"},
]

# 系统依赖检测
SYSTEM_DEPS = [
    {
        "name": "Node.js (前端构建)",
        "name_en": "Node.js (frontend build)",
        "command": "node",
        "min_version": "20.0",
        # 常见的 Node.js 安装路径
        "common_paths": [
            r"C:\Program Files\nodejs\node.exe",
            r"C:\Program Files (x86)\nodejs\node.exe",
            str(PROJECT_DIR / "node" / "node.exe"),
        ],
        "download_url": "https://nodejs.org/zh-cn/download",
    },
]


def cache_dir_for(repo_id: str) -> Path:
    """由 HF repo_id 推导本地缓存目录（models--org--name）。"""
    org, name = repo_id.split("/", 1)
    return HF_CACHE_DIR / f"models--{org}--{name}"


# 必需模型（Demo 启动缺一不可）
REQUIRED_MODELS = [
    {
        "name": "Kimodo 主模型 (运动扩散模型)",
        "name_en": "Kimodo main (SOMA-RP v1.2)",
        "repo_id": "nvidia/Kimodo-SOMA-RP-v1.2",
        "min_size_mb": 1000,
    },
    {
        "name": "Llama-3-8B-Instruct (文本编码器基础)",
        "name_en": "Llama-3-8B-Instruct (encoder)",
        "repo_id": "meta-llama/Meta-Llama-3-8B-Instruct",
        "min_size_mb": 15000,
    },
    {
        "name": "LLM2Vec 文本编码器 (基座)",
        "name_en": "LLM2Vec encoder (base)",
        "repo_id": "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp",
        "min_size_mb": 50,
    },
    {
        "name": "LLM2Vec 文本编码器 (Supervised 微调)",
        "name_en": "LLM2Vec encoder (supervised)",
        "repo_id": "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised",
        "min_size_mb": 50,
    },
    {
        "name": "CLIP 视觉编码器",
        "name_en": "CLIP ViT-B/32 (vision)",
        "repo_id": "timm/vit_base_patch32_clip_224.openai",
        "min_size_mb": 500,
    },
]

# 官方其他可选模型（默认不下载，需要时手动点下载）
OPTIONAL_MODELS = [
    {
        "name": "Kimodo SMPLX-RP v1 (22关节人体)",
        "name_en": "SMPLX-RP v1 (22-joint)",
        "repo_id": "nvidia/Kimodo-SMPLX-RP-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo G1-RP v1 (34关节机器人)",
        "name_en": "G1-RP v1 (34-joint robot)",
        "repo_id": "nvidia/Kimodo-G1-RP-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo G1-SEED v1 (34关节机器人/SEED)",
        "name_en": "G1-SEED v1 (robot / SEED)",
        "repo_id": "nvidia/Kimodo-G1-SEED-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-SEED v1 (SEED 数据集)",
        "name_en": "SOMA-SEED v1 (dataset)",
        "repo_id": "nvidia/Kimodo-SOMA-SEED-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-RP v1 (旧版)",
        "name_en": "SOMA-RP v1 (legacy)",
        "repo_id": "nvidia/Kimodo-SOMA-RP-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo ArdyRep v1.2 (ARDY 兼容表示)",
        "name_en": "SOMA-RP ArdyRep v1.2",
        "repo_id": "nvidia/Kimodo-SOMA-RP-ArdyRep-v1.2",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-RP v1.1 (旧版)",
        "name_en": "SOMA-RP v1.1 (legacy)",
        "repo_id": "nvidia/Kimodo-SOMA-RP-v1.1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-SEED v1.1 (SEED 数据集)",
        "name_en": "SOMA-SEED v1.1 (dataset)",
        "repo_id": "nvidia/Kimodo-SOMA-SEED-v1.1",
        "min_size_mb": 1000,
    },
]


# ============ 工具函数 ============
def get_dir_size(path: Path) -> float:
    if not path.exists():
        return 0
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return total / (1024 * 1024)


def check_python_dep(dep: dict) -> dict:
    """检查 Python 依赖是否安装（检测虚拟环境的 site-packages 目录）"""
    package = dep["package"]
    site_packages = VENV_DIR / "Lib" / "site-packages"

    possible_dirs = [
        site_packages / package,
        site_packages / package.replace("-", "_"),
        site_packages / package.replace("_", "-"),
    ]

    found = False
    for d in possible_dirs:
        if d.exists():
            found = True
            break

    if not found:
        return {"status": "missing", "message": T("st_not_installed")}

    try:
        dist_info = list(site_packages.glob(f"{package}*.dist-info"))
        if dist_info:
            version_file = dist_info[0] / "METADATA"
            if version_file.exists():
                with open(version_file, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("Version:"):
                            version = line.split(":", 1)[1].strip()
                            return {"status": "ready", "message": T("st_installed", v=version)}
    except:
        pass

    return {"status": "ready", "message": T("st_installed_bare")}


def check_system_dep(dep: dict) -> dict:
    """检查系统依赖是否安装"""
    import shutil

    cmd_path = shutil.which(dep["command"])
    if cmd_path:
        try:
            result = subprocess.run(
                [cmd_path, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                version = result.stdout.strip()
                return {"status": "ready", "message": T("st_installed", v=version)}
        except:
            pass

    common_paths = dep.get("common_paths", [])
    for p in common_paths:
        p_path = Path(p)
        if p_path.exists():
            try:
                result = subprocess.run(
                    [str(p_path), "--version"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    version = result.stdout.strip()
                    return {"status": "ready", "message": T("st_installed", v=version)}
            except:
                pass

    return {"status": "missing", "message": T("st_not_installed")}


def get_local_commits(cache_dir: Path) -> list:
    """读取本地缓存中已有的 snapshot commit 列表。"""
    if not cache_dir.exists():
        return []
    snap = cache_dir / "snapshots"
    if snap.exists():
        return [d.name for d in snap.iterdir() if d.is_dir()]
    return []


def check_model_local(model: dict) -> dict:
    """仅按本地文件检查模型状态（不联网）。"""
    cache_dir = cache_dir_for(model["repo_id"])
    if not cache_dir.exists():
        return {"status": "missing", "message": T("st_not_downloaded"), "cache_dir": cache_dir}

    size_mb = get_dir_size(cache_dir)
    if size_mb < model["min_size_mb"] * 0.9:
        return {"status": "incomplete", "message": T("st_incomplete", n=f"{size_mb:.0f}"), "cache_dir": cache_dir}

    return {"status": "ready", "message": T("st_ready", n=f"{size_mb:.0f}"), "cache_dir": cache_dir}


def read_hf_token() -> str:
    try:
        if HF_TOKEN_FILE.exists():
            return HF_TOKEN_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


_PROXY_CACHE = {"checked": False, "value": None}


def detect_proxy():
    """按候选列表探测可用本地代理；返回 (host, port) 或 None（结果缓存一次）。"""
    if _PROXY_CACHE["checked"]:
        return _PROXY_CACHE["value"]
    found = None
    for host, port in PROXY_CANDIDATES:
        try:
            with socket.create_connection((host, port), timeout=1.5):
                found = (host, port)
                break
        except Exception:
            continue
    _PROXY_CACHE["checked"] = True
    _PROXY_CACHE["value"] = found
    return found


def _proxy_available() -> bool:
    return detect_proxy() is not None


def _build_opener():
    p = detect_proxy()
    if p:
        proxy = f"http://{p[0]}:{p[1]}"
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    else:
        handler = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(handler)


def _host_reachable() -> bool:
    """前置 TCP 判活：代理通则视为可达；否则直连 HF 443 探测一次。"""
    if _proxy_available():
        return True
    try:
        with socket.create_connection(("huggingface.co", 443), timeout=4):
            return True
    except Exception:
        return False


def fetch_remote_sha(repo_id: str, token: str = ""):
    """请求 HF API 获取远端最新 commit sha；失败返回 None。"""
    if not _host_reachable():
        return None
    url = f"{HF_API_BASE}/{repo_id}"
    headers = {"User-Agent": "kimodo-launcher/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with _build_opener().open(req, timeout=NET_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("sha")
    except Exception:
        return None


def network_reachable(token: str = "") -> bool:
    """先探测一次网络是否可达 HF；不可达则跳过逐个 API 请求。"""
    try:
        sha = fetch_remote_sha("nvidia/Kimodo-SOMA-RP-v1.2", token)
        return sha is not None
    except Exception:
        return False


def open_folder(path: Path):
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
    os.startfile(str(path))


# ---------- 计算设备探测 ----------
def query_gpu_info():
    """查询 NVIDIA 显卡名称与显存（走 nvidia-smi，约 0.1 秒）。无卡或查询失败返回 None。"""
    candidates = []
    which = shutil.which("nvidia-smi")
    if which:
        candidates.append(which)
    candidates.append(r"C:\Windows\System32\nvidia-smi.exe")

    flags = 0x08000000 if os.name == "nt" else 0
    for exe in candidates:
        if not exe or not os.path.exists(exe):
            continue
        try:
            out = subprocess.check_output(
                [exe, "--query-gpu=name,memory.total,memory.used",
                 "--format=csv,noheader,nounits"],
                timeout=5, stderr=subprocess.DEVNULL, creationflags=flags,
            )
        except Exception:
            continue
        lines = out.decode("utf-8", "ignore").strip().splitlines()
        if not lines:
            continue
        parts = [p.strip() for p in lines[0].split(",")]
        if len(parts) < 3:
            continue
        try:
            return {
                "name": parts[0],
                "total_mb": int(float(parts[1])),
                "used_mb": int(float(parts[2])),
            }
        except ValueError:
            continue
    return None


def read_device_from_log() -> str:
    """从 kimodo_log.txt 解析 'Using device: xxx'。返回 'cuda' / 'cpu' / ''（尚未写入）。"""
    log_path = PROJECT_DIR / "kimodo_log.txt"
    if not log_path.exists():
        return ""
    try:
        with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
            for idx, line in enumerate(f):
                if idx > 300:      # 该行在日志开头，读太多没意义
                    break
                if "Using device:" in line:
                    dev = line.split("Using device:", 1)[1].strip()
                    return "cuda" if dev.lower().startswith("cuda") else "cpu"
    except Exception:
        pass
    return ""


# ============ 启动器 GUI ============
class KimodoLauncher:
    def __init__(self, root):
        global _LANG
        _LANG = launcher_lang()

        self.root = root
        self.root.title(T("app_title"))
        self.root.geometry("720x780")
        self.root.resizable(False, False)

        self.server_process = None
        self.install_thread = None
        self.is_installing = False
        self.is_running = False

        self.dep_labels = []        # python / system 检测标签
        self.model_rows = {}        # repo_id -> {"model", "lbl", "btn"}
        self.remote_shas = {}       # repo_id -> 远端 sha / None
        self.online_checked = False
        self.net_reachable = None

        self._device_poll_job = None
        self._last_gpu_info = None

        self._build_ui()
        # 检测放到主循环起来之后：模型目录动辄几十 GB，同步扫描会让窗口先卡成白屏
        self.root.after(50, self._refresh_all_status)

        # 启动后后台联网检查模型版本（不阻塞界面）
        threading.Thread(target=self._check_updates_online, daemon=True).start()

        # 计算设备显示：先立即刷一次，之后每 15 秒轮询显存
        self.root.after(200, self._poll_device_once)

        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)

    # ---------- UI 构建 ----------
    def _build_ui(self):
        # 标题
        title_frame = ttk.Frame(self.root, padding=12)
        title_frame.pack(fill=tk.X)
        ttk.Label(title_frame, text=T("hero_title"), font=("Microsoft YaHei", 16, "bold")).pack()
        ttk.Label(title_frame, text=T("hero_sub"), font=("Microsoft YaHei", 9)).pack()

        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=15, pady=5)

        # ===== 文件夹导航区 =====
        folder_frame = ttk.LabelFrame(self.root, text=T("sec_folder"), padding=8)
        folder_frame.pack(fill=tk.X, padx=15, pady=3)

        folder_btn_frame = ttk.Frame(folder_frame)
        folder_btn_frame.pack(fill=tk.X)

        ttk.Button(folder_btn_frame, text=T("btn_root"), command=lambda: open_folder(PROJECT_DIR)).pack(side=tk.LEFT, padx=2)
        ttk.Button(folder_btn_frame, text=T("btn_custom"), command=lambda: open_folder(CUSTOM_NODES_DIR)).pack(side=tk.LEFT, padx=2)
        ttk.Button(folder_btn_frame, text=T("btn_input"), command=lambda: open_folder(INPUT_DIR)).pack(side=tk.LEFT, padx=2)
        ttk.Button(folder_btn_frame, text=T("btn_output"), command=lambda: open_folder(OUTPUT_DIR)).pack(side=tk.LEFT, padx=2)

        # ===== 滚动区域：所有依赖检测列表 =====
        canvas_frame = ttk.Frame(self.root, padding=5)
        canvas_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=3)

        canvas = tk.Canvas(canvas_frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)

        scroll_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Python 依赖区
        py_frame = ttk.LabelFrame(scroll_frame, text=T("sec_python"), padding=8)
        py_frame.pack(fill=tk.X, pady=3)

        for dep in PYTHON_DEPS:
            row = ttk.Frame(py_frame)
            row.pack(fill=tk.X, pady=1)
            lbl = ttk.Label(row, text=T("checking"), font=("Microsoft YaHei", 9), width=62)
            lbl.pack(side=tk.LEFT)
            self.dep_labels.append(("python", dep, lbl))

        # 系统依赖区
        sys_frame = ttk.LabelFrame(scroll_frame, text=T("sec_system"), padding=8)
        sys_frame.pack(fill=tk.X, pady=3)

        for dep in SYSTEM_DEPS:
            row = ttk.Frame(sys_frame)
            row.pack(fill=tk.X, pady=1)
            lbl = ttk.Label(row, text=T("checking"), font=("Microsoft YaHei", 9), width=62)
            lbl.pack(side=tk.LEFT)
            self.dep_labels.append(("system", dep, lbl))

        # 必需模型区
        model_frame = ttk.LabelFrame(scroll_frame, text=T("sec_required"), padding=8)
        model_frame.pack(fill=tk.X, pady=3)
        for model in REQUIRED_MODELS:
            self._build_model_row(model_frame, model)

        # 可选模型区
        opt_frame = ttk.LabelFrame(scroll_frame, text=T("sec_optional"), padding=8)
        opt_frame.pack(fill=tk.X, pady=3)
        for model in OPTIONAL_MODELS:
            self._build_model_row(opt_frame, model)

        # ===== 进度条区 =====
        progress_frame = ttk.Frame(self.root, padding=8)
        progress_frame.pack(fill=tk.X, padx=15)

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(progress_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.pack(fill=tk.X)

        self.progress_label = ttk.Label(progress_frame, text=T("ready"), font=("Microsoft YaHei", 9))
        self.progress_label.pack(pady=2)

        # ===== 状态显示 =====
        status_frame = ttk.Frame(self.root, padding=5)
        status_frame.pack(fill=tk.X, padx=15)

        self.status_label = ttk.Label(status_frame, text=T("status_idle"), font=("Microsoft YaHei", 11, "bold"), foreground="gray")
        self.status_label.pack()

        self.device_label = ttk.Label(
            status_frame, text=T("device_checking"),
            font=("Microsoft YaHei", 9), foreground="gray")
        self.device_label.pack(pady=(4, 0))

        # ===== 选项区：界面语言（与网页 lang.json 共用）=====
        options_frame = ttk.LabelFrame(self.root, text=T("sec_options"), padding=5)
        options_frame.pack(fill=tk.X, padx=15, pady=3)

        ttk.Label(options_frame, text=T("label_lang"),
                  font=("Microsoft YaHei", 9)).pack(side=tk.LEFT, padx=(5, 2))

        self.lang_var = tk.StringVar(value=LANG_DISPLAY[read_lang()])
        self.lang_combo = ttk.Combobox(
            options_frame, textvariable=self.lang_var,
            values=[LANG_DISPLAY[c] for c in SUPPORTED_LANGS],
            state="readonly", width=10, font=("Microsoft YaHei", 9))
        self.lang_combo.pack(side=tk.LEFT, padx=2)
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_lang_change)

        self.lang_hint = ttk.Label(options_frame, text="", font=("Microsoft YaHei", 8), foreground="orange")
        self.lang_hint.pack(side=tk.LEFT, padx=(8, 0))
        self._update_lang_hint()

        # ===== 按钮区 =====
        btn_frame = ttk.Frame(self.root, padding=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)

        self.refresh_btn = ttk.Button(btn_frame, text=T("btn_refresh"), command=self._refresh_all_status)
        self.refresh_btn.pack(side=tk.LEFT, padx=2)

        self.check_update_btn = ttk.Button(btn_frame, text=T("btn_checkupd"), command=self._check_updates_online)
        self.check_update_btn.pack(side=tk.LEFT, padx=2)

        self.install_btn = ttk.Button(btn_frame, text=T("btn_install"), command=self._install_missing)
        self.install_btn.pack(side=tk.LEFT, padx=2)

        self.stop_btn = ttk.Button(btn_frame, text=T("btn_stop"), command=self._stop_kimodo, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=2)

        self.start_btn = ttk.Button(btn_frame, text=T("btn_start"), command=self._start_kimodo, state=tk.DISABLED)
        self.start_btn.pack(side=tk.RIGHT, padx=2)

    def _build_model_row(self, parent, model: dict):
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=1)
        lbl = ttk.Label(row, text=T("checking"), font=("Microsoft YaHei", 9), width=62)
        lbl.pack(side=tk.LEFT)
        btn = ttk.Button(row, text=T("act_ellipsis"), width=10, state=tk.DISABLED,
                         command=lambda m=model: self._on_model_action(m))
        btn.pack(side=tk.RIGHT, padx=2)
        self.model_rows[model["repo_id"]] = {"model": model, "lbl": lbl, "btn": btn}

    # ---------- 语言切换 ----------
    def _update_lang_hint(self):
        """日/俄时提示启动器界面回落英文。"""
        code = read_lang()
        if code in ("ja", "ru"):
            lang = T("name_ja") if code == "ja" else T("name_ru")
            self.lang_hint.config(text=T("hint_lang_fallback", lang=lang))
        else:
            self.lang_hint.config(text="")

    def _on_lang_change(self, event=None):
        if self.is_installing:
            messagebox.showinfo(T("dlg_tip"), T("dlg_busy_lang"))
            self.lang_var.set(LANG_DISPLAY[read_lang()])
            return

        name_to_code = {v: k for k, v in LANG_DISPLAY.items()}
        code = name_to_code.get(self.lang_var.get(), "zh")
        if code == read_lang():
            return
        save_lang(code)
        self._rebuild_ui()

    def _rebuild_ui(self):
        """切语言后整屏重建：tkinter 控件文字不能批量改，只能重建。"""
        global _LANG
        was_running = self.is_running

        for w in self.root.winfo_children():
            w.destroy()
        self.dep_labels = []
        self.model_rows = {}

        _LANG = launcher_lang()
        self.root.title(T("app_title"))
        self._build_ui()
        self.root.after(10, self._refresh_all_status)

        if was_running:
            self.status_label.config(text=T("status_running"), foreground="green")
            self.start_btn.config(text=T("btn_running"), state=tk.DISABLED)
            self.stop_btn.config(state=tk.NORMAL)
            self.progress_label.config(text=T("prog_started", url=KIMODO_URL))

        self._poll_device_once()

    # ---------- 计算设备显示 ----------
    def _poll_device_once(self):
        """刷新一次计算设备显示，然后每 15 秒自动再刷。"""
        try:
            self._last_gpu_info = query_gpu_info()
            self._render_device(self._last_gpu_info)
        except Exception:
            pass

        if self._device_poll_job:
            try:
                self.root.after_cancel(self._device_poll_job)
            except Exception:
                pass
        try:
            self._device_poll_job = self.root.after(15000, self._poll_device_once)
        except Exception:
            self._device_poll_job = None

    def _render_device(self, info):
        """按「硬件信息 + 日志里的实际设备」渲染一行状态。"""
        if not hasattr(self, "device_label"):
            return

        dev = read_device_from_log() if self.is_running else ""

        if info:
            name = info["name"]
            total = info["total_mb"] / 1024.0
            free = max(info["total_mb"] - info["used_mb"], 0) / 1024.0
            if dev == "cuda":
                text = T("dev_gpu", name=name, free=free, total=total)
                color = "green"
            elif dev == "cpu":
                text = T("dev_cpu_warn", name=name)
                color = "red"
            else:
                if free >= 1.5:
                    text = T("dev_gpu_free", name=name, free=free, total=total)
                    color = "green"
                else:
                    text = T("dev_gpu_tight", name=name, free=free, total=total)
                    color = "orange"
        else:
            if dev == "cuda":
                text = T("dev_gpu_nocard")
                color = "green"
            elif dev == "cpu":
                text = T("dev_cpu_nocard")
                color = "orange"
            else:
                text = T("dev_none")
                color = "gray"

        self.device_label.config(text=text, foreground=color)

    # ---------- 状态刷新 ----------
    def _refresh_all_status(self):
        """刷新所有依赖状态（本地文件检测）。"""
        all_ready = True
        has_warning = False

        for dep_type, dep, lbl in self.dep_labels:
            if dep_type == "python":
                status = check_python_dep(dep)
            elif dep_type == "system":
                status = check_system_dep(dep)
            else:
                status = check_model_local(dep)

            if status["status"] == "ready":
                lbl.config(text=T("dep_ok", name=dep_name(dep), msg=status["message"]), foreground="green")
            elif status["status"] == "incomplete":
                lbl.config(text=T("dep_warn", name=dep_name(dep), msg=status["message"]), foreground="orange")
                has_warning = True
                if dep_type != "system":
                    all_ready = False
            else:
                if dep_type == "system":
                    lbl.config(text=T("dep_sys_warn", name=dep_name(dep), msg=status["message"]), foreground="orange")
                    has_warning = True
                else:
                    lbl.config(text=T("dep_missing", name=dep_name(dep), msg=status["message"]), foreground="red")
                    all_ready = False

        # 模型行按本地状态渲染（联网结果回来后再覆盖按钮）
        for repo_id, row in self.model_rows.items():
            self._render_model_row(row)

        # 只有 Python 依赖和必需模型齐全，就可以启动
        required_ok = self._required_models_ready()
        if all_ready and required_ok and not self.is_running:
            self.start_btn.config(state=tk.NORMAL)
            if has_warning:
                self.install_btn.config(state=tk.DISABLED)
                self.progress_label.config(text=T("all_ok_warn"))
            else:
                self.install_btn.config(state=tk.DISABLED)
                self.progress_label.config(text=T("all_ok"))
        elif not self.is_running:
            self.start_btn.config(state=tk.DISABLED)
            self.install_btn.config(state=tk.NORMAL)
            self.progress_label.config(text=T("all_missing"))

    def _required_models_ready(self) -> bool:
        for model in REQUIRED_MODELS:
            st = check_model_local(model)["status"]
            if st != "ready":
                return False
        return True

    def _safe_render_model_row(self, repo_id: str):
        """重建界面后 model_rows 会被清空，异步回调需容忍缺行。"""
        row = self.model_rows.get(repo_id)
        if row:
            self._render_model_row(row)

    def _render_model_row(self, row: dict):
        """结合本地状态 + 已缓存的远端 sha 渲染一行模型。"""
        model = row["model"]
        lbl, btn = row["lbl"], row["btn"]
        local = check_model_local(model)
        repo_id = model["repo_id"]
        remote_sha = self.remote_shas.get(repo_id, "__pending__")

        if local["status"] == "missing":
            lbl.config(text=T("mdl_missing", name=dep_name(model)), foreground="red")
            btn.config(text=T("act_download"), state=tk.NORMAL)
            return

        if local["status"] == "incomplete":
            lbl.config(text=T("mdl_incomplete", name=dep_name(model), msg=local["message"]), foreground="orange")
            btn.config(text=T("act_fill"), state=tk.NORMAL)
            return

        # 本地已就绪
        local_commits = get_local_commits(local["cache_dir"])
        if remote_sha == "__pending__":
            # 联网结果尚未回来
            lbl.config(text=T("mdl_checking", name=dep_name(model), msg=local["message"]), foreground="green")
            btn.config(text=T("act_ellipsis"), state=tk.DISABLED)
        elif remote_sha is None:
            # 联网失败 / 不可达
            lbl.config(text=T("mdl_offline", name=dep_name(model), msg=local["message"]), foreground="gray")
            btn.config(text=T("act_offline"), state=tk.DISABLED)
        elif remote_sha in local_commits:
            lbl.config(text=T("mdl_latest", name=dep_name(model), msg=local["message"]), foreground="green")
            btn.config(text=T("act_latest"), state=tk.DISABLED)
        else:
            lbl.config(text=T("mdl_update", name=dep_name(model)), foreground="orange")
            btn.config(text=T("act_update"), state=tk.NORMAL)

    # ---------- 联网检查更新 ----------
    def _check_updates_online(self):
        """后台线程：启动时/手动触发，逐个核对远端最新版本。"""
        if self.is_installing:
            return
        token = read_hf_token()

        self.root.after(0, lambda: self.progress_label.config(text=T("upd_checking")))

        all_models = REQUIRED_MODELS + OPTIONAL_MODELS
        probe_repo = "nvidia/Kimodo-SOMA-RP-v1.2"

        # 先探测一次整体可达性，并复用该结果，避免重复请求
        probe_sha = fetch_remote_sha(probe_repo, token)
        self.net_reachable = probe_sha is not None

        if not self.net_reachable:
            # 不可达：所有模型标记离线，保留本地状态
            for model in all_models:
                self.remote_shas[model["repo_id"]] = None
            self.root.after(0, self._refresh_all_status)
            self.root.after(0, lambda: self.progress_label.config(
                text=T("upd_unreachable")))
            return

        self.remote_shas[probe_repo] = probe_sha
        self.root.after(0, lambda: self._safe_render_model_row(probe_repo))

        # 逐个拉取其余模型的远端 sha
        for model in all_models:
            if model["repo_id"] == probe_repo:
                continue
            sha = fetch_remote_sha(model["repo_id"], token)
            self.remote_shas[model["repo_id"]] = sha
            self.root.after(0, lambda m=model: self._safe_render_model_row(m["repo_id"]))

        self.online_checked = True
        self.root.after(0, self._refresh_all_status)
        self.root.after(0, lambda: self.progress_label.config(text=T("upd_done")))

    # ---------- 模型下载 / 更新 ----------
    def _on_model_action(self, model: dict):
        """模型行按钮点击：下载 / 补全 / 更新。"""
        if self.is_installing:
            messagebox.showinfo(T("dlg_tip"), T("dlg_busy_download"))
            return

        local = check_model_local(model)
        if local["status"] == "missing":
            action = "download"
        elif local["status"] == "incomplete":
            action = "fill"
        else:
            action = "update"

        if not messagebox.askyesno(
            T(f"dlg_confirm_{action}_title"),
            T(f"dlg_confirm_{action}_body", repo=model["repo_id"])
        ):
            return

        self.is_installing = True
        self.install_btn.config(state=tk.DISABLED)
        self.refresh_btn.config(state=tk.DISABLED)
        self.check_update_btn.config(state=tk.DISABLED)
        row = self.model_rows[model["repo_id"]]
        row["btn"].config(state=tk.DISABLED, text=T("act_downloading"))

        threading.Thread(target=self._download_model_thread, args=(model, action), daemon=True).start()

    def _download_model_thread(self, model: dict, action: str):
        env = os.environ.copy()
        p = detect_proxy()
        if p:
            proxy = f"http://{p[0]}:{p[1]}"
            env["HTTP_PROXY"] = proxy
            env["HTTPS_PROXY"] = proxy
        else:
            env.pop("HTTP_PROXY", None)
            env.pop("HTTPS_PROXY", None)
        env.pop("HF_HUB_OFFLINE", None)

        self.root.after(0, lambda: self.progress_label.config(text=T(f"prog_{action}ing", repo=model['repo_id'])))

        # 输出重定向到日志文件，避免大模型下载填满管道缓冲区
        log_file = PROJECT_DIR / "kimodo_log.txt"
        try:
            log_handle = open(log_file, "a", encoding="utf-8", errors="ignore")
        except Exception:
            log_handle = None

        try:
            subprocess.run(
                [str(VENV_HF_CLI), "download", model["repo_id"]],
                env=env,
                check=False,
                stdout=log_handle if log_handle else subprocess.DEVNULL,
                stderr=subprocess.STDOUT if log_handle else subprocess.DEVNULL,
            )
        except Exception as e:
            print(f"下载模型失败: {e}")
        finally:
            if log_handle:
                log_handle.close()

        self.root.after(0, lambda: self._download_finished(model))

    def _download_finished(self, model: dict):
        self.is_installing = False
        self.install_btn.config(state=tk.NORMAL)
        self.refresh_btn.config(state=tk.NORMAL)
        self.check_update_btn.config(state=tk.NORMAL)

        # 重新核对该行本地状态；若联网已开，再刷新远端版本
        self._safe_render_model_row(model["repo_id"])
        if self.net_reachable:
            token = read_hf_token()
            sha = fetch_remote_sha(model["repo_id"], token)
            self.remote_shas[model["repo_id"]] = sha
            self._safe_render_model_row(model["repo_id"])

        self._refresh_all_status()
        messagebox.showinfo(T("dlg_done_title"), T("dlg_model_done", repo=model["repo_id"]))

    # ---------- 一键安装缺失项 ----------
    def _install_missing(self):
        if self.is_installing:
            messagebox.showinfo(T("dlg_tip"), T("dlg_busy_install"))
            return

        missing = []
        for dep_type, dep, lbl in self.dep_labels:
            if dep_type == "python":
                status = check_python_dep(dep)
            elif dep_type == "system":
                status = check_system_dep(dep)
            else:
                status = check_model_local(dep)
            if status["status"] != "ready":
                missing.append((dep_type, dep))

        # 加上缺失的必需模型
        for model in REQUIRED_MODELS:
            if check_model_local(model)["status"] != "ready":
                missing.append(("model", model))

        if not missing:
            messagebox.showinfo(T("dlg_tip"), T("dlg_ready"))
            return

        names = "\n".join([f"• {dep_name(d)}" for t, d in missing])
        if not messagebox.askyesno(T("dlg_install_title"), T("dlg_install_body", names=names)):
            return

        self.is_installing = True
        self.install_btn.config(state=tk.DISABLED)
        self.refresh_btn.config(state=tk.DISABLED)

        self.install_thread = threading.Thread(target=self._install_thread_func, args=(missing,), daemon=True)
        self.install_thread.start()

    def _install_thread_func(self, missing):
        total = len(missing)
        for i, (dep_type, dep) in enumerate(missing):
            self.root.after(0, lambda d=dep, idx=i: self.progress_label.config(
                text=T("prog_installing", i=idx + 1, n=total, name=dep_name(d))
            ))

            if dep_type == "python":
                self._install_python_dep(dep)
            elif dep_type == "model":
                self._install_model(dep)

            progress = ((i + 1) / total) * 100
            self.root.after(0, lambda p=progress: self.progress_var.set(p))

        self.root.after(0, self._install_finished)

    def _install_python_dep(self, dep):
        env = os.environ.copy()
        p = detect_proxy()
        if p:
            env["HTTP_PROXY"] = f"http://{p[0]}:{p[1]}"
            env["HTTPS_PROXY"] = f"http://{p[0]}:{p[1]}"
        else:
            env.pop("HTTP_PROXY", None)
            env.pop("HTTPS_PROXY", None)

        try:
            subprocess.run(
                [str(VENV_PIP), "install", dep["package"]],
                env=env,
                check=False,
                capture_output=True,
            )
        except:
            pass

    def _install_model(self, model):
        env = os.environ.copy()
        p = detect_proxy()
        if p:
            env["HTTP_PROXY"] = f"http://{p[0]}:{p[1]}"
            env["HTTPS_PROXY"] = f"http://{p[0]}:{p[1]}"
        else:
            env.pop("HTTP_PROXY", None)
            env.pop("HTTPS_PROXY", None)

        try:
            subprocess.run(
                [str(VENV_HF_CLI), "download", model["repo_id"]],
                env=env,
                check=False,
                capture_output=True,
            )
        except:
            pass

    def _install_finished(self):
        self.is_installing = False
        self.install_btn.config(state=tk.NORMAL)
        self.refresh_btn.config(state=tk.NORMAL)
        self.progress_var.set(0)
        self._refresh_all_status()
        messagebox.showinfo(T("dlg_done_title"), T("dlg_install_done"))

    # ---------- 启动 / 停止 Kimodo ----------
    def _start_kimodo(self):
        if self.is_running:
            messagebox.showinfo(T("dlg_tip"), T("dlg_already_running"))
            return

        # 界面语言由包根 lang.json 决定（启动器下拉框写入），demo 启动时自行加载
        # 相应 ui_zh/ui_en/ui_ja/ui_ru，这里不再覆盖 ui.py / config.py

        self.start_btn.config(state=tk.DISABLED)
        self.start_btn.config(text=T("btn_starting"))
        self.status_label.config(text=T("status_loading"), foreground="orange")

        env = os.environ.copy()
        env["TEXT_ENCODER_DEVICE"] = "cpu"
        env["HF_HUB_OFFLINE"] = "1"

        cmd = [str(VENV_KIMODO_DEMO)]

        # 输出重定向到日志文件，避免 PIPE 缓冲区填满导致子进程阻塞
        log_file = PROJECT_DIR / "kimodo_log.txt"
        try:
            log_handle = open(log_file, "w", encoding="utf-8", errors="ignore")
        except:
            log_handle = None

        try:
            self.server_process = subprocess.Popen(
                cmd,
                cwd=str(PROJECT_DIR),
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT if log_handle else subprocess.DEVNULL,
            )
        except Exception as e:
            messagebox.showerror(T("dlg_start_failed_title"), T("dlg_start_failed_body", err=e))
            self.start_btn.config(state=tk.NORMAL)
            self.start_btn.config(text=T("btn_start"))
            self.status_label.config(text=T("status_idle"), foreground="gray")
            if log_handle:
                log_handle.close()
            return

        self.is_running = True
        self.stop_btn.config(state=tk.NORMAL)
        self.progress_bar.config(value=0)
        self.progress_label.config(text=T("prog_loading"))

        threading.Thread(target=self._monitor_server, daemon=True).start()

    def _monitor_server(self):
        """监控服务器状态：轮询检查 7860 端口，真正就绪后才打开浏览器"""
        import time
        import socket

        max_wait = 300  # 秒
        waited = 0
        ready = False
        last_error = None

        while waited < max_wait:
            if self.server_process and self.server_process.poll() is not None:
                last_error = f"进程已退出，退出码: {self.server_process.returncode}"
                break

            try:
                with socket.create_connection(("127.0.0.1", 7860), timeout=2):
                    ready = True
                    break
            except Exception as e:
                last_error = str(e)

            waited += 3
            progress = min(int(waited / max_wait * 100), 95)
            self.root.after(0, lambda p=progress: self.progress_bar.config(value=p))
            time.sleep(3)

        if ready:
            self.root.after(0, self._server_started)
        else:
            self.root.after(0, lambda: self._server_crashed(last_error))

    def _server_started(self):
        self.status_label.config(text=T("status_running"), foreground="green")
        self.start_btn.config(text=T("btn_running"))
        self.progress_bar.config(value=100)
        self.progress_label.config(text=T("prog_started", url=KIMODO_URL))

        # 端口已通说明日志里已写入 Using device，此时确认实际计算设备
        self._poll_device_once()

        if messagebox.askyesno(T("dlg_started_title"), T("dlg_started_body", url=KIMODO_URL)):
            webbrowser.open(KIMODO_URL)

    def _server_crashed(self, error_msg=""):
        self.is_running = False
        self.start_btn.config(state=tk.NORMAL)
        self.start_btn.config(text=T("btn_start"))
        self.stop_btn.config(state=tk.DISABLED)
        self.status_label.config(text=T("status_failed"), foreground="red")
        self.progress_bar.config(value=0)
        detail = T("dlg_crash_err", err=error_msg) if error_msg else ""
        self.progress_label.config(text=T("prog_failed"))
        messagebox.showerror(T("dlg_start_failed_title"), T("dlg_crash_body", detail=detail))

    def _stop_kimodo(self):
        if not self.is_running:
            return

        if messagebox.askyesno(T("dlg_stop_title"), T("dlg_stop_body")):
            try:
                # 1) 入口 exe 名字唯一，按镜像名清理
                subprocess.run(["taskkill", "/F", "/IM", "kimodo_demo.exe"], capture_output=True)

                # 2) 再按本离线包目录清理残留进程（venv 里的 python、包内 node 等）。
                #    不按 /IM node.exe 全量杀，否则会误伤用户其他项目的 node 进程。
                prefix = str(PROJECT_DIR).replace("/", "\\")
                result = subprocess.run(
                    ["wmic", "process", "where",
                     f"ExecutablePath like '{prefix}\\%'", "get", "ProcessId"],
                    capture_output=True,
                    text=True,
                )
                for line in result.stdout.split('\n'):
                    line = line.strip()
                    if line.isdigit():
                        subprocess.run(["taskkill", "/F", "/PID", line], capture_output=True)
            except:
                pass

            self.is_running = False
            self.server_process = None
            self.start_btn.config(state=tk.NORMAL)
            self.start_btn.config(text=T("btn_start"))
            self.stop_btn.config(state=tk.DISABLED)
            self.status_label.config(text=T("status_stopped"), foreground="gray")
            self.progress_label.config(text=T("prog_stopped"))
            self._refresh_all_status()
            self._poll_device_once()

    def _on_closing(self):
        if self._device_poll_job:
            try:
                self.root.after_cancel(self._device_poll_job)
            except Exception:
                pass
            self._device_poll_job = None
        if self.is_running:
            if messagebox.askyesno(T("dlg_quit_title"), T("dlg_quit_body")):
                self._stop_kimodo()
                self.root.destroy()
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    app = KimodoLauncher(root)
    root.mainloop()


if __name__ == "__main__":
    main()
