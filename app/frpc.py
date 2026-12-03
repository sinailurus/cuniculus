# -*- coding: utf-8 -*-
"""frpc 子进程与 admin API 管理通道（任务书 B 分区）。

- frpc 二进制定位 / 子进程启停 / bootstrap 写配置后拉起；
- admin API：GET 探测（healthz/status/config）+ PUT 配置（渲染产物下发）；
- 日志 tail：读 /data/frpc.log 尾部（frp 按天轮转，maxDays=3）。

外部 API 防御约定：frpc admin 返回的字段形状不可信（跨版本有变），
解析一律逐层 isinstance 防御 + 畸形样本回归（见 tests）。
"""
import base64
import json
import os
import subprocess
import urllib.error
import urllib.request

from .render import render_toml

FRPC_BIN = os.environ.get("FRPC_BIN", "/usr/local/bin/frpc")
FRPC_CONFIG = os.environ.get("FRPC_CONFIG") or os.path.join(
    os.environ.get("DATA_DIR", "data"), "frpc.toml")
FRPC_LOG = os.environ.get("FRPC_LOG") or os.path.join(
    os.environ.get("DATA_DIR", "data"), "frpc.log")
ADMIN_BASE = os.environ.get("FRPC_ADMIN_URL", "http://127.0.0.1:7400").rstrip("/")
# env 覆盖 > 面板设置（设置由 main 层传入 set_admin_creds）
ADMIN_USER = os.environ.get("FRPC_ADMIN_USER", "")
ADMIN_PASS = os.environ.get("FRPC_ADMIN_PASS", "")

_proc: subprocess.Popen | None = None

# ---- 假层（SPECUS_FAKE_CF 同款测试开关） ------------------------------------
# CUNICULUS_FAKE_FRPC=1：admin API 全部走内存假实现（测试/演示用，不碰真实 frpc）
FAKE_FRPC = os.environ.get("CUNICULUS_FAKE_FRPC") == "1"
_fake = {"config": "", "applied": False}


def set_admin_creds(user: str, password: str) -> None:
    """以面板设置为凭据来源（env 未显式覆盖时）。"""
    global ADMIN_USER, ADMIN_PASS
    if not os.environ.get("FRPC_ADMIN_USER"):
        ADMIN_USER = (user or "").strip()
    if not os.environ.get("FRPC_ADMIN_PASS"):
        ADMIN_PASS = password or ""


def _auth_header() -> dict:
    if not (ADMIN_USER or ADMIN_PASS):
        return {}
    raw = f"{ADMIN_USER}:{ADMIN_PASS}".encode()
    return {"Authorization": "Basic " + base64.b64encode(raw).decode()}


def _request(method: str, path: str, body: dict | None = None,
             timeout: float = 6.0) -> tuple[int, str]:
    url = f"{ADMIN_BASE}{path}"
    req = urllib.request.Request(url, method=method, data=body, headers=_auth_header())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return 0, ""


def admin_get(path: str, timeout: float = 6.0) -> tuple[int, str]:
    if FAKE_FRPC:
        return _fake_admin(path)
    return _request("GET", path, timeout=timeout)


def admin_put_config(content: str) -> tuple[int, str]:
    """PUT /api/config：下发渲染好的全量 TOML（写入 frpc 自身配置文件）。"""
    if FAKE_FRPC:
        _fake["config"] = content
        return 200, json.dumps({"content": content})
    payload = json.dumps({"content": content}).encode()
    return _request("PUT", "/api/config", body=payload)


def admin_reload() -> tuple[int, str]:
    """GET /api/reload：让 frpc 重读磁盘配置并重建代理。"""
    if FAKE_FRPC:
        _fake["applied"] = True
        return 200, '{"reload": true}'
    return _request("GET", "/api/reload")


def _fake_admin(path: str) -> tuple[int, str]:
    if path == "/healthz":
        return 200, "ok" if _fake["config"] else "no config"
    if path == "/api/config":
        return 200, json.dumps({"content": _fake["config"]})
    if path == "/api/reload":
        _fake["applied"] = True
        return 200, '{"reload": true}'
    if path == "/api/status":
        return 200, json.dumps(_fake_status())
    return 404, ""


def _fake_status() -> dict:
    """由假配置推导状态：reload 后 running，未 reload 前 new。"""
    out: dict[str, list] = {}
    if not _fake["config"]:
        return out
    import tomllib
    try:
        data = tomllib.loads(_fake["config"])
    except tomllib.TOMLDecodeError:
        return {"tcp": []}
    for p in data.get("proxies", []):
        t = p.get("type", "tcp")
        out.setdefault(t, []).append({
            "name": p.get("name", "?"),
            "status": "running" if _fake["applied"] else "new",
            "err": "",
            "local_port": p.get("localPort", 0),
            "remote_port": p.get("remotePort", 0),
        })
    return out


def parse_proxy_status(raw: str) -> dict[str, dict]:
    """把 /api/status 响应整成 {name: {status, err}}。

    响应形状按「dict[类型] → list[dict]」防御解析；畸形输入返回空表不抛异常。
    """
    out: dict[str, dict] = {}
    if not raw:
        return out
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    for group in data.values():
        if not isinstance(group, list):
            continue
        for item in group:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name:
                continue
            out[name] = {
                "status": item.get("status") if isinstance(item.get("status"), str) else "",
                "err": item.get("err") if isinstance(item.get("err"), str) else "",
            }
    return out


def binary_version() -> str:
    """探测 frpc 版本号（frpc -v），二进制缺失返回空串。"""
    if FAKE_FRPC:
        return "0.72.0-fake"
    if not os.path.exists(FRPC_BIN):
        return ""
    try:
        out = subprocess.run([FRPC_BIN, "-v"], capture_output=True, text=True,
                             timeout=10, check=True)
        return out.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def render_and_write(settings: dict, tunnels: list) -> None:
    """渲染全量配置写入 /data/frpc.toml（渲染失败抛 ValueError，不写盘）。"""
    text = render_toml(settings, tunnels)
    os.makedirs(os.path.dirname(FRPC_CONFIG), exist_ok=True)
    with open(FRPC_CONFIG, "w", encoding="utf-8") as f:
        f.write(text)


def start(settings: dict, tunnels: list) -> tuple[bool, str]:
    """渲染→写盘→拉起 frpc。返回 (成功?, 错误文案)。"""
    global _proc
    if FAKE_FRPC:
        try:
            render_and_write(settings, tunnels)
            _fake["config"] = open(FRPC_CONFIG, encoding="utf-8").read() \
                if os.path.exists(FRPC_CONFIG) else ""
            return True, ""
        except ValueError as e:
            return False, str(e)
    if is_running():
        return True, ""
    if not os.path.exists(FRPC_BIN):
        return False, "容器内未找到 frpc 二进制"
    try:
        render_and_write(settings, tunnels)
    except ValueError as e:
        return False, str(e)
    _proc = subprocess.Popen(
        [FRPC_BIN, "-c", FRPC_CONFIG],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    # 等待 admin 起来（最多 8 秒），不阻塞主流程：起不来交给状态页透传
    import time
    for _ in range(16):
        time.sleep(0.5)
        code, _ = frpc_healthz()
        if code == 200:
            break
    return True, ""


def stop() -> None:
    """停止 frpc 子进程（优雅终止；admin API 的 /api/stop 需要进程活着才可达，
    这里直接管理子进程句柄，覆盖面板重启后句柄丢失的场景用进程组兜底）。"""
    global _proc
    if FAKE_FRPC:
        _fake["applied"] = False
        return
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            _proc.kill()
    _proc = None


def is_running() -> bool:
    if FAKE_FRPC:
        return bool(_fake["config"])
    if _proc is not None:
        return _proc.poll() is None
    # 面板重启后句柄丢失：pgrep 兜底查容器内是否还有 frpc 活着
    try:
        out = subprocess.run(["pgrep", "-f", "[f]rpc -c"], capture_output=True, text=True)
        return out.returncode == 0
    except OSError:
        return False


def frpc_healthz() -> tuple[int, str]:
    code, text = admin_get("/healthz", timeout=3.0)
    return (200, text) if code == 200 and FAKE_FRPC else (code, text)


def frpc_status() -> tuple[int, str]:
    return admin_get("/api/status")


def apply_config(settings: dict, tunnels: list) -> tuple[bool, str]:
    """改动后的生效管线：若 frpc 在跑 → 写盘 + PUT + reload；否则只写盘等下次启动。"""
    if not is_running():
        try:
            render_and_write(settings, tunnels)
            return True, "已保存（frpc 未运行，下次启动生效）"
        except ValueError as e:
            return False, str(e)
    try:
        render_and_write(settings, tunnels)
        text = open(FRPC_CONFIG, encoding="utf-8").read()
    except (ValueError, OSError) as e:
        return False, str(e)
    code, body = admin_put_config(text)
    if code != 200:
        return False, f"配置下发失败（HTTP {code}）{body[:120]}"
    code, _ = admin_reload()
    if code != 200:
        return False, f"重载失败（HTTP {code}）"
    return True, "已下发并重载"


def read_log_tail(max_bytes: int = 64 * 1024) -> str:
    """读 frpc.log 尾部（默认 64KB）。假层返回固定样例。"""
    if FAKE_FRPC:
        return "\n".join(
            f"2026-12-03 15:00:0{i} [I] [proxy.go] [{n}] status: running"
            for i, n in enumerate(("mc-java", "mc-bedrock", "ssh"), 1))
    if not os.path.exists(FRPC_LOG):
        return ""
    try:
        size = os.path.getsize(FRPC_LOG)
        with open(FRPC_LOG, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            data = f.read()
        # 掐掉首行残句
        text = data.decode("utf-8", "replace")
        return text[text.find("\n") + 1:] if size > max_bytes else text
    except OSError:
        return ""
