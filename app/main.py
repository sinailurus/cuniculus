# -*- coding: utf-8 -*-
"""Cuniculus — 自建 frp 穿透管理面板。

单用户自部署：跑在 NAS，管同机 frpc（admin API），穿透走自备 VPS 上的 frps。
M0 骨架范围：登录鉴权、健康检查、隧道清单只读接口、关于块；隧道 CRUD 与
TOML 渲染管线在 M1 实现。

环境变量 SPECUS_FAKE_CF 同款测试开关为 CUNICULUS_FAKE_FRPC=1
（注入假 frpc 状态，测试用，不启动真实子进程）。
"""
import contextlib
import os
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, frpc
from .db import db, init_db

APP_VERSION = "0.1.0-beta.1"

LOGIN_MAX_FAILS = 5            # 单 IP 连续失败上限
LOGIN_GLOBAL_MAX = 20          # 全局失败上限（跨 IP 汇总，防分布式撞库换 IP 绕单点限速）
LOGIN_LOCK_SECONDS = 15 * 60
_LOGIN_FAILS: dict[str, tuple[int, float]] = {}
_LOGIN_GLOBAL: list = [0, 0.0]  # [全局失败数, 全局锁定截止时间]

FAKE_FRPC = os.environ.get("CUNICULUS_FAKE_FRPC") == "1"

init_db()
auth.clear_custom_password_if_reset()

app = FastAPI(title="Cuniculus", version=APP_VERSION, docs_url=None, redoc_url=None)

# 静态资源统一走 /assets 前缀（icon / css / js）
app.mount("/assets", StaticFiles(directory="static"), name="assets")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _logged_in(request: Request) -> bool:
    return auth.verify_token(request.cookies.get(auth.COOKIE_NAME))


def require_auth(request: Request) -> None:
    if not auth.auth_enabled():
        return  # 免密模式：未设置密码视为公开面板，直接放行
    if not _logged_in(request):
        raise HTTPException(status_code=401, detail="未登录")


def _session_cookie(response: Response) -> None:
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.make_token(),
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        path="/",
    )


def _client_ip(request: Request) -> str:
    """经反代时优先取可信头（frps 场景常见 Nginx/Caddy），直连取对端地址。"""
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "unknown")


def _register_fail(ip: str, now: float) -> None:
    """记录一次失败尝试并计算锁定（单 IP 与全局两级）。"""
    fails, deadline = _LOGIN_FAILS.get(ip, (0, 0.0))
    if now < deadline:
        fails += 1
        deadline = now + LOGIN_LOCK_SECONDS
    else:
        fails = 1
        deadline = now + LOGIN_LOCK_SECONDS
    _LOGIN_FAILS[ip] = (fails, deadline)
    _LOGIN_GLOBAL[0] += 1
    if _LOGIN_GLOBAL[0] >= LOGIN_GLOBAL_MAX:
        _LOGIN_GLOBAL[1] = now + LOGIN_LOCK_SECONDS


def _login_locked(ip: str, now: float) -> int:
    """返回剩余锁定秒数（0 = 未锁定）。"""
    remain = 0
    _, deadline = _LOGIN_FAILS.get(ip, (0, 0.0))
    if now < deadline and _LOGIN_FAILS.get(ip, (0, 0.0))[0] >= LOGIN_MAX_FAILS:
        remain = max(remain, int(deadline - now))
    if now < _LOGIN_GLOBAL[1]:
        remain = max(remain, int(_LOGIN_GLOBAL[1] - now))
    return remain


@app.post("/api/login")
def login(request: Request, body: dict):
    """登录。限速语义：锁只拦错误尝试，正确密码始终放行并清除锁定，
    避免攻击者故意触发全局锁把合法用户锁在门外。"""
    if not auth.auth_enabled():
        resp = JSONResponse({"ok": True, "msg": "未启用密码保护"})
        _session_cookie(resp)
        return resp
    ip = _client_ip(request)
    now = time.time()
    locked = _login_locked(ip, now)
    pwd_ok = isinstance(body.get("password"), str) and auth.check_password(body["password"])
    if locked and not pwd_ok:
        raise HTTPException(status_code=429, detail=f"尝试过于频繁，{locked} 秒后可重试")
    if not pwd_ok:
        _register_fail(ip, now)
        raise HTTPException(status_code=401, detail="密码错误")

    def _ok():
        _LOGIN_FAILS.pop(ip, None)
        _LOGIN_GLOBAL[0] = 0
        _LOGIN_GLOBAL[1] = 0.0

    _ok()
    resp = JSONResponse({"ok": True})
    _session_cookie(resp)
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


@app.get("/api/health")
def health():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/api/me")
def me(request: Request):
    enabled = auth.auth_enabled()
    return {
        # 免密模式视为已登录：前端启动检查据此直接进入面板，不留死锁
        "logged_in": True if not enabled else _logged_in(request),
        "auth_enabled": enabled,
        "password_source": auth.password_source(),
        "version": APP_VERSION,
        "frpc_binary": frpc.binary_version() if not FAKE_FRPC else "0.72.0-fake",
        "frpc_running": True if FAKE_FRPC else frpc.is_running(),
    }


@app.get("/api/tunnels")
def tunnels_list(request: Request):
    """隧道清单（M0 只读；CRUD 与 TOML 渲染在 M1）。"""
    require_auth(request)
    with db() as conn:
        rows = conn.execute(
            "SELECT id, name, type, local_ip, local_port, remote_port, "
            "custom_domain, enabled, note, updated_at FROM tunnels ORDER BY id"
        ).fetchall()
    return {"tunnels": [dict(r) for r in rows]}


@app.get("/api/frpc")
def frpc_overview(request: Request):
    """frpc 运行概览（健康 + 代理状态透传；frpc admin API 不可达时降级返回）。"""
    require_auth(request)
    code, _ = frpc.frpc_healthz()
    status_code, status_text = frpc.frpc_status()
    return {
        "binary": frpc.binary_version(),
        "process_running": frpc.is_running(),
        "admin_reachable": code == 200,
        "status_http": status_code,
        "status_text": status_text if status_code == 200 else "",
    }


@app.get("/", response_class=HTMLResponse)
def index():
    with open("static/index.html", "rb") as f:
        return HTMLResponse(f.read().decode("utf-8"))


@app.on_event("startup")
def _startup():
    """启动时尝试拉起 frpc（数据目录已有配置时）；失败降级为只读面板，不硬崩。"""
    if FAKE_FRPC:
        return
    with contextlib.suppress(Exception):
        if os.path.exists(frpc.FRPC_CONFIG):
            frpc.start()
