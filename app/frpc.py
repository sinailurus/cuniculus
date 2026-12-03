# -*- coding: utf-8 -*-
"""frpc 子进程与 admin API 管理通道（任务书 B 分区）。

M0 骨架范围：
- frpc 二进制定位与版本探测；
- 子进程启动 / 停止 / 状态；
- admin API 只读探测（healthz / status），供面板展示与降级判断。

管理通道拓扑：frpc admin API 只听 127.0.0.1，面板与 frpc 同机部署，
管理面不出内网。隧道 CRUD 与 TOML 渲染在 M1 实现。
"""
import base64
import os
import subprocess
import urllib.error
import urllib.request

FRPC_BIN = os.environ.get("FRPC_BIN", "/usr/local/bin/frpc")
FRPC_CONFIG = os.environ.get("FRPC_CONFIG") or os.path.join(
    os.environ.get("DATA_DIR", "data"), "frpc.toml")
ADMIN_BASE = os.environ.get("FRPC_ADMIN_URL", "http://127.0.0.1:7400").rstrip("/")
ADMIN_USER = os.environ.get("FRPC_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("FRPC_ADMIN_PASS", "")

_proc: subprocess.Popen | None = None


def _auth_header() -> str:
    raw = f"{ADMIN_USER}:{ADMIN_PASS}".encode()
    return "Basic " + base64.b64encode(raw).decode()


def admin_get(path: str, timeout: float = 4.0) -> tuple[int, str]:
    """带 basic auth 的 admin API GET。返回 (HTTP 状态码, 响应文本)。"""
    req = urllib.request.Request(f"{ADMIN_BASE}{path}", headers={"Authorization": _auth_header()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return 0, ""


def binary_version() -> str:
    """探测 frpc 版本号（frpc -v），二进制缺失返回空串。"""
    if not os.path.exists(FRPC_BIN):
        return ""
    try:
        out = subprocess.run([FRPC_BIN, "-v"], capture_output=True, text=True,
                             timeout=10, check=True)
        return out.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def start(config_path: str | None = None) -> bool:
    """以给定配置启动 frpc 子进程。已在运行时返回 True 不重复拉起。"""
    global _proc
    cfg = config_path or FRPC_CONFIG
    if is_running():
        return True
    if not (os.path.exists(FRPC_BIN) and os.path.exists(cfg)):
        return False
    _proc = subprocess.Popen(
        [FRPC_BIN, "-c", cfg],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return True


def stop() -> None:
    """停止 frpc 子进程（优雅终止）。"""
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            _proc.kill()
    _proc = None


def is_running() -> bool:
    return bool(_proc and _proc.poll() is None)


def frpc_healthz() -> tuple[int, str]:
    """frpc admin /healthz（无鉴权）。返回 (状态码, 文本)；连接失败码为 0。"""
    try:
        with urllib.request.urlopen(f"{ADMIN_BASE}/healthz", timeout=3) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except (urllib.error.URLError, OSError):
        return 0, ""


def frpc_status() -> tuple[int, str]:
    """frpc admin /api/status：每条代理的运行状态。"""
    return admin_get("/api/status")
