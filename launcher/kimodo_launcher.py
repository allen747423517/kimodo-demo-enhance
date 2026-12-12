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


# ============ 环境检测项定义 ============
# Python 依赖包检测
PYTHON_DEPS = [
    {"name": "PyTorch (深度学习框架)", "package": "torch", "min_version": "2.0"},
    {"name": "Transformers (模型加载)", "package": "transformers", "min_version": "4.40"},
    {"name": "Hugging Face Hub (模型下载)", "package": "huggingface_hub", "min_version": "0.20"},
    {"name": "Viser (3D界面框架)", "package": "viser", "min_version": "1.0"},
    {"name": "NumPy (数值计算)", "package": "numpy", "min_version": "1.24"},
    {"name": "SciPy (科学计算)", "package": "scipy", "min_version": "1.10"},
]

# 系统依赖检测
SYSTEM_DEPS = [
    {
        "name": "Node.js (前端构建)",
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
        "repo_id": "nvidia/Kimodo-SOMA-RP-v1.2",
        "min_size_mb": 1000,
    },
    {
        "name": "Llama-3-8B-Instruct (文本编码器基础)",
        "repo_id": "meta-llama/Meta-Llama-3-8B-Instruct",
        "min_size_mb": 15000,
    },
    {
        "name": "LLM2Vec 文本编码器 (基座)",
        "repo_id": "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp",
        "min_size_mb": 50,
    },
    {
        "name": "LLM2Vec 文本编码器 (Supervised 微调)",
        "repo_id": "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised",
        "min_size_mb": 50,
    },
    {
        "name": "CLIP 视觉编码器",
        "repo_id": "timm/vit_base_patch32_clip_224.openai",
        "min_size_mb": 500,
    },
]

# 官方其他可选模型（默认不下载，需要时手动点下载）
OPTIONAL_MODELS = [
    {
        "name": "Kimodo SMPLX-RP v1 (22关节人体)",
        "repo_id": "nvidia/Kimodo-SMPLX-RP-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo G1-RP v1 (34关节机器人)",
        "repo_id": "nvidia/Kimodo-G1-RP-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo G1-SEED v1 (34关节机器人/SEED)",
        "repo_id": "nvidia/Kimodo-G1-SEED-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-SEED v1 (SEED 数据集)",
        "repo_id": "nvidia/Kimodo-SOMA-SEED-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-RP v1 (旧版)",
        "repo_id": "nvidia/Kimodo-SOMA-RP-v1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo ArdyRep v1.2 (ARDY 兼容表示)",
        "repo_id": "nvidia/Kimodo-SOMA-RP-ArdyRep-v1.2",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-RP v1.1 (旧版)",
        "repo_id": "nvidia/Kimodo-SOMA-RP-v1.1",
        "min_size_mb": 1000,
    },
    {
        "name": "Kimodo SOMA-SEED v1.1 (SEED 数据集)",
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
        return {"status": "missing", "message": "未安装"}

    try:
        dist_info = list(site_packages.glob(f"{package}*.dist-info"))
        if dist_info:
            version_file = dist_info[0] / "METADATA"
            if version_file.exists():
                with open(version_file, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("Version:"):
                            version = line.split(":", 1)[1].strip()
                            return {"status": "ready", "message": f"已安装 ({version})"}
    except:
        pass

    return {"status": "ready", "message": "已安装"}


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
                return {"status": "ready", "message": f"已安装 ({version})"}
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
                    return {"status": "ready", "message": f"已安装 ({version})"}
            except:
                pass

    return {"status": "missing", "message": "未安装"}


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
        return {"status": "missing", "message": "未下载", "cache_dir": cache_dir}

    size_mb = get_dir_size(cache_dir)
    if size_mb < model["min_size_mb"] * 0.9:
        return {"status": "incomplete", "message": f"不完整 ({size_mb:.0f} MB)", "cache_dir": cache_dir}

    return {"status": "ready", "message": f"已就绪 ({size_mb:.0f} MB)", "cache_dir": cache_dir}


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
        self.root = root
        self.root.title("Kimodo 一键启动器")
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
        self._refresh_all_status()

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
        ttk.Label(title_frame, text="🚀 Kimodo 一键启动器", font=("Microsoft YaHei", 16, "bold")).pack()
        ttk.Label(title_frame, text="NVIDIA Spatial Intelligence Lab · 文本生成3D动作", font=("Microsoft YaHei", 9)).pack()

        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=15, pady=5)

        # ===== 文件夹导航区 =====
        folder_frame = ttk.LabelFrame(self.root, text="📁 文件夹快捷入口", padding=8)
        folder_frame.pack(fill=tk.X, padx=15, pady=3)

        folder_btn_frame = ttk.Frame(folder_frame)
        folder_btn_frame.pack(fill=tk.X)

        ttk.Button(folder_btn_frame, text="根目录", command=lambda: open_folder(PROJECT_DIR)).pack(side=tk.LEFT, padx=2)
        ttk.Button(folder_btn_frame, text="自定义节点", command=lambda: open_folder(CUSTOM_NODES_DIR)).pack(side=tk.LEFT, padx=2)
        ttk.Button(folder_btn_frame, text="输入内容", command=lambda: open_folder(INPUT_DIR)).pack(side=tk.LEFT, padx=2)
        ttk.Button(folder_btn_frame, text="输出动作", command=lambda: open_folder(OUTPUT_DIR)).pack(side=tk.LEFT, padx=2)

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
        py_frame = ttk.LabelFrame(scroll_frame, text="📦 Python 依赖", padding=8)
        py_frame.pack(fill=tk.X, pady=3)

        for dep in PYTHON_DEPS:
            row = ttk.Frame(py_frame)
            row.pack(fill=tk.X, pady=1)
            lbl = ttk.Label(row, text="⏳ 检查中...", font=("Microsoft YaHei", 9), width=55)
            lbl.pack(side=tk.LEFT)
            self.dep_labels.append(("python", dep, lbl))

        # 系统依赖区
        sys_frame = ttk.LabelFrame(scroll_frame, text="⚙️ 系统依赖", padding=8)
        sys_frame.pack(fill=tk.X, pady=3)

        for dep in SYSTEM_DEPS:
            row = ttk.Frame(sys_frame)
            row.pack(fill=tk.X, pady=1)
            lbl = ttk.Label(row, text="⏳ 检查中...", font=("Microsoft YaHei", 9), width=55)
            lbl.pack(side=tk.LEFT)
            self.dep_labels.append(("system", dep, lbl))

        # 必需模型区
        model_frame = ttk.LabelFrame(scroll_frame, text="🧠 必需模型（启动前需就绪）", padding=8)
        model_frame.pack(fill=tk.X, pady=3)
        for model in REQUIRED_MODELS:
            self._build_model_row(model_frame, model)

        # 可选模型区
        opt_frame = ttk.LabelFrame(scroll_frame, text="📚 官方其他模型（可选，手动下载）", padding=8)
        opt_frame.pack(fill=tk.X, pady=3)
        for model in OPTIONAL_MODELS:
            self._build_model_row(opt_frame, model)

        # ===== 进度条区 =====
        progress_frame = ttk.Frame(self.root, padding=8)
        progress_frame.pack(fill=tk.X, padx=15)

        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(progress_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.pack(fill=tk.X)

        self.progress_label = ttk.Label(progress_frame, text="就绪", font=("Microsoft YaHei", 9))
        self.progress_label.pack(pady=2)

        # ===== 状态显示 =====
        status_frame = ttk.Frame(self.root, padding=5)
        status_frame.pack(fill=tk.X, padx=15)

        self.status_label = ttk.Label(status_frame, text="⚪ 未启动", font=("Microsoft YaHei", 11, "bold"), foreground="gray")
        self.status_label.pack()

        self.device_label = ttk.Label(
            status_frame, text="🖥️ 计算设备：检测中…",
            font=("Microsoft YaHei", 9), foreground="gray")
        self.device_label.pack(pady=(4, 0))

        # ===== 选项区 =====
        options_frame = ttk.LabelFrame(self.root, text="⚙️ 启动选项", padding=5)
        options_frame.pack(fill=tk.X, padx=15, pady=3)

        self.chinese_var = tk.BooleanVar(value=True)
        chinese_check = ttk.Checkbutton(options_frame, text="🌐 启用汉化界面（中文）", variable=self.chinese_var)
        chinese_check.pack(side=tk.LEFT, padx=5)

        # ===== 按钮区 =====
        btn_frame = ttk.Frame(self.root, padding=10)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)

        self.refresh_btn = ttk.Button(btn_frame, text="🔄 刷新检测", command=self._refresh_all_status)
        self.refresh_btn.pack(side=tk.LEFT, padx=2)

        self.check_update_btn = ttk.Button(btn_frame, text="🔍 检查模型更新", command=self._check_updates_online)
        self.check_update_btn.pack(side=tk.LEFT, padx=2)

        self.install_btn = ttk.Button(btn_frame, text="📥 一键安装缺失项", command=self._install_missing)
        self.install_btn.pack(side=tk.LEFT, padx=2)

        self.stop_btn = ttk.Button(btn_frame, text="⏹️ 停止服务", command=self._stop_kimodo, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=2)

        self.start_btn = ttk.Button(btn_frame, text="▶️ 启动 Kimodo", command=self._start_kimodo, state=tk.DISABLED)
        self.start_btn.pack(side=tk.RIGHT, padx=2)

    def _build_model_row(self, parent, model: dict):
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=1)
        lbl = ttk.Label(row, text="⏳ 检查中...", font=("Microsoft YaHei", 9), width=52)
        lbl.pack(side=tk.LEFT)
        btn = ttk.Button(row, text="…", width=10, state=tk.DISABLED,
                         command=lambda m=model: self._on_model_action(m))
        btn.pack(side=tk.RIGHT, padx=2)
        self.model_rows[model["repo_id"]] = {"model": model, "lbl": lbl, "btn": btn}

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
                text = f"🖥️ 计算设备：GPU (cuda:0) · {name} · 显存 {free:.1f}/{total:.1f} GB 可用"
                color = "green"
            elif dev == "cpu":
                text = f"🖥️ 计算设备：CPU ⚠️ 未启用显卡（已检测到 {name}，检查 torch 是否为 CUDA 版）"
                color = "red"
            else:
                if free >= 1.5:
                    text = f"🖥️ 显卡：{name} · 显存 {free:.1f}/{total:.1f} GB 可用"
                    color = "green"
                else:
                    text = f"🖥️ 显卡：{name} · 显存仅剩 {free:.1f}/{total:.1f} GB（偏紧，建议关掉占显存的程序）"
                    color = "orange"
        else:
            if dev == "cuda":
                text = "🖥️ 计算设备：GPU (cuda:0)"
                color = "green"
            elif dev == "cpu":
                text = "🖥️ 计算设备：CPU（未检测到 NVIDIA 显卡）"
                color = "orange"
            else:
                text = "🖥️ 计算设备：未检测到 NVIDIA 显卡"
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
                lbl.config(text=f"✅ {dep['name']}: {status['message']}", foreground="green")
            elif status["status"] == "incomplete":
                lbl.config(text=f"⚠️ {dep['name']}: {status['message']}", foreground="orange")
                has_warning = True
                if dep_type != "system":
                    all_ready = False
            else:
                if dep_type == "system":
                    lbl.config(text=f"⚠️ {dep['name']}: {status['message']}（不影响启动）", foreground="orange")
                    has_warning = True
                else:
                    lbl.config(text=f"❌ {dep['name']}: {status['message']}", foreground="red")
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
                self.progress_label.config(text="✅ 核心环境已就绪，可以启动！（有警告项）")
            else:
                self.install_btn.config(state=tk.DISABLED)
                self.progress_label.config(text="✅ 所有环境已就绪，可以启动！")
        elif not self.is_running:
            self.start_btn.config(state=tk.DISABLED)
            self.install_btn.config(state=tk.NORMAL)
            self.progress_label.config(text="❌ 核心依赖缺失，请点击「一键安装缺失项」")

    def _required_models_ready(self) -> bool:
        for model in REQUIRED_MODELS:
            st = check_model_local(model)["status"]
            if st != "ready":
                return False
        return True

    def _render_model_row(self, row: dict):
        """结合本地状态 + 已缓存的远端 sha 渲染一行模型。"""
        model = row["model"]
        lbl, btn = row["lbl"], row["btn"]
        local = check_model_local(model)
        repo_id = model["repo_id"]
        remote_sha = self.remote_shas.get(repo_id, "__pending__")

        if local["status"] == "missing":
            lbl.config(text=f"❌ {model['name']}: 未下载", foreground="red")
            btn.config(text="📥 下载", state=tk.NORMAL)
            return

        if local["status"] == "incomplete":
            lbl.config(text=f"⚠️ {model['name']}: {local['message']}", foreground="orange")
            btn.config(text="📥 补全", state=tk.NORMAL)
            return

        # 本地已就绪
        local_commits = get_local_commits(local["cache_dir"])
        if remote_sha == "__pending__":
            # 联网结果尚未回来
            lbl.config(text=f"✅ {model['name']}: {local['message']}（检查更新中…）", foreground="green")
            btn.config(text="…", state=tk.DISABLED)
        elif remote_sha is None:
            # 联网失败 / 不可达
            lbl.config(text=f"✅ {model['name']}: {local['message']}（离线，未核对版本）", foreground="gray")
            btn.config(text="⚠ 离线", state=tk.DISABLED)
        elif remote_sha in local_commits:
            lbl.config(text=f"✅ {model['name']}: {local['message']} · 已是最新", foreground="green")
            btn.config(text="✓ 最新", state=tk.DISABLED)
        else:
            lbl.config(text=f"🔄 {model['name']}: 有新版本可更新", foreground="orange")
            btn.config(text="🔄 更新", state=tk.NORMAL)

    # ---------- 联网检查更新 ----------
    def _check_updates_online(self):
        """后台线程：启动时/手动触发，逐个核对远端最新版本。"""
        if self.is_installing:
            return
        token = read_hf_token()

        self.root.after(0, lambda: self.progress_label.config(text="🔍 正在联网检查模型版本..."))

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
                text="⚠ 无法连接 Hugging Face（请开启代理后点「检查模型更新」），已按本地状态显示"))
            return

        self.remote_shas[probe_repo] = probe_sha
        self.root.after(0, lambda: self._render_model_row(self.model_rows[probe_repo]))

        # 逐个拉取其余模型的远端 sha
        for model in all_models:
            if model["repo_id"] == probe_repo:
                continue
            sha = fetch_remote_sha(model["repo_id"], token)
            self.remote_shas[model["repo_id"]] = sha
            self.root.after(0, lambda m=model: self._render_model_row(self.model_rows[m["repo_id"]]))

        self.online_checked = True
        self.root.after(0, self._refresh_all_status)
        self.root.after(0, lambda: self.progress_label.config(text="✅ 模型版本检查完成，可更新的模型已标注「更新」按钮"))

    # ---------- 模型下载 / 更新 ----------
    def _on_model_action(self, model: dict):
        """模型行按钮点击：下载 / 补全 / 更新。"""
        if self.is_installing:
            messagebox.showinfo("提示", "正在下载其他模型，请稍候...")
            return

        local = check_model_local(model)
        if local["status"] == "missing":
            action = "下载"
        elif local["status"] == "incomplete":
            action = "补全"
        else:
            action = "更新"

        if not messagebox.askyesno(
            f"确认{action}",
            f"即将{action}模型：\n{model['repo_id']}\n\n需要联网（建议开启代理），模型较大可能耗时较长。是否继续？"
        ):
            return

        self.is_installing = True
        self.install_btn.config(state=tk.DISABLED)
        self.refresh_btn.config(state=tk.DISABLED)
        self.check_update_btn.config(state=tk.DISABLED)
        row = self.model_rows[model["repo_id"]]
        row["btn"].config(state=tk.DISABLED, text="⏳ 下载中")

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

        self.root.after(0, lambda: self.progress_label.config(text=f"⏳ 正在{action}: {model['repo_id']}..."))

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
        self._render_model_row(self.model_rows[model["repo_id"]])
        if self.net_reachable:
            token = read_hf_token()
            sha = fetch_remote_sha(model["repo_id"], token)
            self.remote_shas[model["repo_id"]] = sha
            self._render_model_row(self.model_rows[model["repo_id"]])

        self._refresh_all_status()
        messagebox.showinfo("完成", f"模型 {model['repo_id']} 处理完成！")

    # ---------- 一键安装缺失项 ----------
    def _install_missing(self):
        if self.is_installing:
            messagebox.showinfo("提示", "正在安装中，请稍候...")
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
            messagebox.showinfo("提示", "所有环境都已就绪！")
            return

        names = "\n".join([f"• {d['name']}" for t, d in missing])
        if not messagebox.askyesno("确认安装", f"即将安装以下缺失项：\n\n{names}\n\n需要联网下载，可能需要较长时间。是否继续？"):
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
                text=f"正在安装 ({idx+1}/{total}): {d['name']}"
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
        messagebox.showinfo("完成", "安装完成！")

    # ---------- 启动 / 停止 Kimodo ----------
    def _start_kimodo(self):
        if self.is_running:
            messagebox.showinfo("提示", "Kimodo 已经在运行中！")
            return

        # 切换界面语言（ui.py 和 config.py 一起切换）
        demo_dir = PROJECT_DIR / "kimodo" / "kimodo" / "demo"
        ui_py = demo_dir / "ui.py"
        ui_en = demo_dir / "ui_en.py.bak"
        ui_zh = demo_dir / "ui_zh.py.bak"
        config_py = demo_dir / "config.py"
        config_en = demo_dir / "config_en.py.bak"
        config_zh = demo_dir / "config_zh.py.bak"

        try:
            import shutil
            if self.chinese_var.get():
                if ui_zh.exists():
                    shutil.copy(ui_zh, ui_py)
                if config_zh.exists():
                    shutil.copy(config_zh, config_py)
                self.progress_label.config(text="🌐 已切换为中文界面...")
            else:
                if ui_en.exists():
                    shutil.copy(ui_en, ui_py)
                if config_en.exists():
                    shutil.copy(config_en, config_py)
                self.progress_label.config(text="🌐 已切换为英文界面...")
        except Exception as e:
            print(f"切换界面语言失败: {e}")

        self.start_btn.config(state=tk.DISABLED)
        self.start_btn.config(text="⏳ 启动中...")
        self.status_label.config(text="🟡 正在加载模型...", foreground="orange")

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
            messagebox.showerror("启动失败", f"启动失败：\n{e}")
            self.start_btn.config(state=tk.NORMAL)
            self.start_btn.config(text="▶️ 启动 Kimodo")
            self.status_label.config(text="⚪ 未启动", foreground="gray")
            if log_handle:
                log_handle.close()
            return

        self.is_running = True
        self.stop_btn.config(state=tk.NORMAL)
        self.progress_bar.config(value=0)
        self.progress_label.config(text="⏳ 正在加载模型，请等待 1-3 分钟...")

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
        self.status_label.config(text="🟢 运行中", foreground="green")
        self.start_btn.config(text="✅ 运行中")
        self.progress_bar.config(value=100)
        self.progress_label.config(text=f"✅ Kimodo 已启动，访问地址: {KIMODO_URL}")

        # 端口已通说明日志里已写入 Using device，此时确认实际计算设备
        self._poll_device_once()

        if messagebox.askyesno("启动成功", f"Kimodo 已启动！\n\n访问地址: {KIMODO_URL}\n\n是否现在打开浏览器？"):
            webbrowser.open(KIMODO_URL)

    def _server_crashed(self, error_msg=""):
        self.is_running = False
        self.start_btn.config(state=tk.NORMAL)
        self.start_btn.config(text="▶️ 启动 Kimodo")
        self.stop_btn.config(state=tk.DISABLED)
        self.status_label.config(text="🔴 启动失败", foreground="red")
        self.progress_bar.config(value=0)
        detail = f"\n\n错误信息: {error_msg}" if error_msg else ""
        self.progress_label.config(text="❌ Kimodo 启动失败，服务器未就绪")
        messagebox.showerror("启动失败", f"Kimodo 服务器未能正常启动！{detail}\n\n请检查后重试。")

    def _stop_kimodo(self):
        if not self.is_running:
            return

        if messagebox.askyesno("确认停止", "确定要停止 Kimodo 服务器吗？\n（会关闭所有相关进程）"):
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
            self.start_btn.config(text="▶️ 启动 Kimodo")
            self.stop_btn.config(state=tk.DISABLED)
            self.status_label.config(text="⚪ 已停止", foreground="gray")
            self.progress_label.config(text="✅ 已停止 Kimodo 服务器（所有相关进程）")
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
            if messagebox.askyesno("确认退出", "Kimodo 正在运行中，确定要退出并停止服务器吗？"):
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
