# -*- coding: utf-8 -*-
"""Cuniculus — 自建 frp 穿透管理面板。

单用户自部署：跑在 NAS，管同机 frpc（admin API），穿透走自备 VPS 上的 frps。
M1 范围：tcp/udp 隧道 CRUD + TOML 渲染管线（PUT config → reload）+ 日志 +
frps 连接设置。http/https vhost 隧道与 DNS 指引在 M2。

环境变量 CUNICULUS_FAKE_FRPC=1 时注入假 frpc 传输层（测试与演示用）。
"""
import contextlib
import os
import re
import sqlite3
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, frpc, render
from .db import db, init_db

APP_VERSION = "0.1.0-beta.11"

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
    """经反代时优先取可信头，直连取对端地址。"""
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "unknown")


def _register_fail(ip: str, now: float) -> None:
    fails, deadline = _LOGIN_FAILS.get(ip, (0, 0.0))
    if now < deadline:
        fails += 1
    else:
        fails = 1
    _LOGIN_FAILS[ip] = (fails, now + LOGIN_LOCK_SECONDS)
    _LOGIN_GLOBAL[0] += 1
    if _LOGIN_GLOBAL[0] >= LOGIN_GLOBAL_MAX:
        _LOGIN_GLOBAL[1] = now + LOGIN_LOCK_SECONDS


def _login_locked(ip: str, now: float) -> int:
    remain = 0
    fails, deadline = _LOGIN_FAILS.get(ip, (0, 0.0))
    if now < deadline and fails >= LOGIN_MAX_FAILS:
        remain = max(remain, int(deadline - now))
    if now < _LOGIN_GLOBAL[1]:
        remain = max(remain, int(_LOGIN_GLOBAL[1] - now))
    return remain


@app.post("/api/login")
def login(request: Request, body: dict):
    """登录。限速语义：锁只拦错误尝试，正确密码始终放行并清除锁定。"""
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
    _LOGIN_FAILS.pop(ip, None)
    _LOGIN_GLOBAL[0] = 0
    _LOGIN_GLOBAL[1] = 0.0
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
        "logged_in": True if not enabled else _logged_in(request),
        "auth_enabled": enabled,
        "password_source": auth.password_source(),
        "version": APP_VERSION,
        "frpc_binary": frpc.binary_version(),
        "frpc_running": frpc.is_running(),
    }


# ---- frps 连接设置 ----------------------------------------------------------

def _read_settings() -> dict:
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    data = dict(render.SETTINGS_DEFAULTS)
    data.update({r["key"]: r["value"] for r in rows
                 if r["key"] in render.SETTINGS_DEFAULTS})
    return data


def _write_settings(values: dict) -> None:
    with db() as conn:
        for k, v in values.items():
            if k in render.VALID_SETTINGS_KEYS:
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v)))


@app.get("/api/settings")
def settings_get(request: Request):
    """frps 连接设置（token 打码，不回传明文）。"""
    require_auth(request)
    s = _read_settings()
    has_token = bool(s.get("auth_token"))
    return {
        "server_addr": s.get("server_addr", ""),
        "server_port": s.get("server_port", "7000"),
        "admin_port": s.get("admin_port", "7400"),
        "admin_user": s.get("admin_user", "admin"),
        "default_local_ip": s.get("default_local_ip", "127.0.0.1"),
        "auth_token": render.TOKEN_MASK if has_token else "",
        "has_token": has_token,
        "admin_pass_set": bool(s.get("admin_pass")),
    }


@app.put("/api/settings")
def settings_put(request: Request, body: dict):
    require_auth(request)
    old = _read_settings()
    values = {}
    for k in ("server_addr", "server_port", "admin_port", "admin_user",
              "default_local_ip"):
        if k in body:
            values[k] = str(body.get(k) or "").strip()
    if "auth_token" in body:
        token = str(body.get("auth_token") or "").strip()
        # 打码占位或空 = 保留旧 token
        values["auth_token"] = old.get("auth_token", "") if (
            not token or token == render.TOKEN_MASK) else token
    # admin_pass 只在显式传入新值时更新；传空且已设置 = 保留
    if body.get("admin_pass_new"):
        values["admin_pass"] = str(body.get("admin_pass_new"))
    frpc.set_admin_creds(values.get("admin_user", old.get("admin_user", "admin")),
                         values.get("admin_pass", old.get("admin_pass", "")))
    _write_settings(values)
    return {"ok": True}


# ---- 隧道 CRUD --------------------------------------------------------------

_TUNNEL_COLS = ("id, name, type, local_ip, local_port, remote_port, "
                "custom_domain, enabled, note, created_at, updated_at")


def _list_tunnels(conn: sqlite3.Connection) -> list:
    rows = conn.execute(f"SELECT {_TUNNEL_COLS} FROM tunnels ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def _apply_after_change() -> dict:
    """改库后的生效管线（失败不回滚库，状态透传给前端）。"""
    ok, msg = frpc.apply_config(_read_settings(), _list_tunnels_with_conn())
    return {"applied": ok, "apply_msg": msg}


def _list_tunnels_with_conn() -> list:
    with db() as conn:
        return _list_tunnels(conn)


@app.get("/api/tunnels")
def tunnels_list(request: Request):
    require_auth(request)
    tunnels = _list_tunnels_with_conn()
    # 代理运行状态并入（defensive parse，frpc 不在也照常返回清单）
    _, raw = frpc.frpc_status()
    status_map = frpc.parse_proxy_status(raw)
    for t in tunnels:
        st = status_map.get(t["name"]) if t.get("enabled") else None
        t["proxy_status"] = st["status"] if st else ""
        t["proxy_err"] = st["err"] if st else ""
    return {"tunnels": tunnels,
            "server_addr": _read_settings().get("server_addr", "")}


@app.post("/api/tunnels")
def tunnels_create(request: Request, body: dict):
    require_auth(request)
    t = {k: body.get(k) for k in ("name", "type", "local_ip", "local_port",
                                  "remote_port", "note")}
    t["local_ip"] = (t.get("local_ip") or "").strip() or \
        _read_settings().get("default_local_ip", "127.0.0.1")
    if not t.get("note"):
        t["note"] = ""
    err = render.validate_tunnel_row(t, _list_tunnels_with_conn())
    if err:
        raise HTTPException(status_code=400, detail=err)
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO tunnels(name, type, local_ip, local_port, remote_port,"
            " custom_domain, enabled, note, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, '', 1, ?, ?, ?)",
            (t["name"], t["type"], t["local_ip"], int(t["local_port"]),
             int(t["remote_port"]), t["note"], now, now))
        tid = cur.lastrowid
    result = _apply_after_change()
    result["id"] = tid
    return result


@app.put("/api/tunnels/{tid}")
def tunnels_update(tid: int, request: Request, body: dict):
    require_auth(request)
    with db() as conn:
        row = conn.execute(f"SELECT {_TUNNEL_COLS} FROM tunnels WHERE id=?", (tid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="隧道不存在")
    t = {k: (body.get(k) if k in body else row[k])
         for k in ("name", "type", "local_ip", "local_port", "remote_port", "note")}
    t["id"] = tid  # 校验时排除自身，否则编辑保存会被自己的旧端口占用拒绝
    t["local_ip"] = (t.get("local_ip") or "").strip() or \
        _read_settings().get("default_local_ip", "127.0.0.1")
    if not t.get("note"):
        t["note"] = ""
    err = render.validate_tunnel_row(t, _list_tunnels_with_conn())
    if err:
        raise HTTPException(status_code=400, detail=err)
    with db() as conn:
        conn.execute(
            "UPDATE tunnels SET name=?, type=?, local_ip=?, local_port=?,"
            " remote_port=?, note=?, updated_at=? WHERE id=?",
            (str(t["name"]).strip(), t["type"], t["local_ip"],
             int(t["local_port"]), int(t["remote_port"]), t["note"],
             time.strftime("%Y-%m-%dT%H:%M:%S"), tid))
    return _apply_after_change()


@app.post("/api/tunnels/{tid}/toggle")
def tunnels_toggle(tid: int, request: Request):
    require_auth(request)
    with db() as conn:
        row = conn.execute("SELECT id, enabled, name FROM tunnels WHERE id=?", (tid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="隧道不存在")
        new_enabled = 0 if row["enabled"] else 1
        conn.execute("UPDATE tunnels SET enabled=?, updated_at=? WHERE id=?",
                     (new_enabled, time.strftime("%Y-%m-%dT%H:%M:%S"), tid))
    result = _apply_after_change()
    result["enabled"] = bool(new_enabled)
    return result


@app.delete("/api/tunnels/{tid}")
def tunnels_delete(tid: int, request: Request):
    require_auth(request)
    with db() as conn:
        row = conn.execute("SELECT id, name FROM tunnels WHERE id=?", (tid,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="隧道不存在")
        conn.execute("DELETE FROM tunnels WHERE id=?", (tid,))
    return _apply_after_change()


# ---- frpc 生命周期与观测 ----------------------------------------------------

@app.get("/api/frpc")
def frpc_overview(request: Request):
    """frpc 运行概览：健康 + 代理状态透传（admin API 不可达时降级返回）。"""
    require_auth(request)
    code, _ = frpc.frpc_healthz()
    status_code, status_text = frpc.frpc_status()
    return {
        "binary": frpc.binary_version(),
        "process_running": frpc.is_running(),
        "admin_reachable": code == 200,
        "status_http": status_code,
        "proxies": frpc.parse_proxy_status(status_text) if status_code == 200 else {},
    }


@app.post("/api/frpc/start")
def frpc_start(request: Request):
    require_auth(request)
    ok, err = frpc.start(_read_settings(), _list_tunnels_with_conn())
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    # 启动后把全量配置经 admin API 再下发一遍（幂等，保证与库一致）
    ok2, msg = frpc.apply_config(_read_settings(), _list_tunnels_with_conn())
    return {"ok": True, "applied": ok2, "apply_msg": msg}


@app.post("/api/frpc/stop")
def frpc_stop(request: Request):
    require_auth(request)
    frpc.stop()
    return {"ok": True}


@app.get("/api/logs")
def logs_tail(request: Request, tail: int = 200):
    """frpc 日志尾部。tail 为最大行数（截到 500）。"""
    require_auth(request)
    tail = max(1, min(tail, 500))
    text = frpc.read_log_tail()
    lines = text.splitlines()[-tail:] if text else []
    return {"lines": lines, "exists": bool(text)}


@app.get("/api/config-preview")
def config_preview(request: Request):
    """生成配置胶囊：渲染当前全量 TOML（兜底可查 / 手动迁移）。"""
    require_auth(request)
    try:
        return {"ok": True, "toml": render.render_toml(
            _read_settings(), _list_tunnels_with_conn())}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/password")
def change_password(request: Request, body: dict):
    """修改面板密码：校验旧密码 → 落自定义哈希 → bump 会话纪元（全会话失效）。"""
    require_auth(request)
    if not auth.auth_enabled():
        raise HTTPException(status_code=400, detail="当前未启用密码保护")
    old_p = body.get("old_password") or ""
    new_p = body.get("new_password") or ""
    if not auth.check_password(old_p):
        raise HTTPException(status_code=401, detail="当前密码不正确")
    if not isinstance(new_p, str) or not 8 <= len(new_p) <= 64:
        raise HTTPException(status_code=400, detail="新密码长度需为 8-64 位")
    auth.set_password_hash(new_p)
    auth.bump_session_epoch()
    return {"ok": True}


# ---------------------------------------------------------------- 外观

BG_DIR_NAME = "bg"
_BG_FILES = {"main": "bg-main.jpg"}
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
# bg_preset 取值：blob:*=光斑预设（同一 CSS 渲染换配色）；custom=自定义上传；空串=无背景。
# 旧版取值（blob / preset:图片壁纸）在读取时自动迁移到对应光斑档。
_BG_PRESETS = {"", "custom", "blob:brand", "blob:classic", "blob:aurora", "blob:candy",
               "blob:sunset", "blob:pine", "blob:deepsea"}
_LEGACY_BG_MAP = {
    "blob": "blob:classic",
    "preset:aurora": "blob:aurora",
    "preset:candy": "blob:candy",
    "preset:sunset": "blob:sunset",
    "preset:pine": "blob:pine",
    "preset:deepsea": "blob:deepsea",
}


def _migrate_bg(value: str | None) -> str:
    """旧取值 → 光斑预设键。None（未设置）→ 品牌光斑；空串=用户选了无背景，保留；
    已知旧键映射到对应光斑档；未知值回落品牌光斑（防御老客户端乱值）。"""
    if value is None:
        return "blob:brand"
    if value == "":
        return ""
    if value in _BG_PRESETS:
        return value
    return _LEGACY_BG_MAP.get(value, "blob:brand")


def _bg_path() -> str:
    from .db import DATA_DIR
    return os.path.join(DATA_DIR, BG_DIR_NAME, _BG_FILES["main"])


@app.get("/api/appearance")
def appearance_get(request: Request):
    """外观设置。theme_color 空串 = 默认主题橙；bg_preset 缺省 = blob（出厂光斑背景）。"""
    require_auth(request)
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        data = {r["key"]: r["value"] for r in rows
                if r["key"] in ("theme_color", "bg_preset", "bg_mask", "blob_brightness")}
    return {
        "theme_color": data.get("theme_color", ""),
        "bg_preset": _migrate_bg(data.get("bg_preset")),
        "bg_mask": data.get("bg_mask", "35"),
        "blob_brightness": data.get("blob_brightness", "100"),
        "has_custom_bg": os.path.exists(_bg_path()),
    }


@app.put("/api/appearance")
def appearance_put(request: Request, body: dict):
    require_auth(request)
    if "theme_color" in body and body["theme_color"] and not _HEX_RE.match(body["theme_color"]):
        raise HTTPException(status_code=400, detail="主题色格式应为 #RRGGBB")
    if "bg_preset" in body:
        # 旧客户端的 blob / preset:* 取值在写入时迁移为光斑键；迁移后仍不在白名单才拒
        body["bg_preset"] = _migrate_bg(body["bg_preset"])
        if body["bg_preset"] not in _BG_PRESETS:
            raise HTTPException(status_code=400, detail="未知的背景取值")
    if "bg_mask" in body:
        try:
            if not 0 <= int(body["bg_mask"]) <= 85:
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="遮罩浓度应为 0-85 的整数")
    if "blob_brightness" in body:
        try:
            if not 60 <= int(body["blob_brightness"]) <= 140:
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="光斑亮度应为 60-140 的整数")
    with db() as conn:
        for key in ("theme_color", "bg_preset", "bg_mask", "blob_brightness"):
            if key in body:
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, str(body[key])))
    return {"ok": True}


@app.post("/api/appearance/upload-bg")
def appearance_upload_bg(request: Request, body: dict):
    """上传自定义背景图（前端已压缩为 JPEG dataURL）。"""
    require_auth(request)
    data_url = body.get("data") or ""
    if not data_url.startswith("data:image/jpeg;base64,"):
        raise HTTPException(status_code=400, detail="背景图应为 JPEG dataURL（前端压缩后上传）")
    import base64
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1])
    except Exception:
        raise HTTPException(status_code=400, detail="背景图数据解码失败")
    if not raw.startswith(b"\xff\xd8"):
        raise HTTPException(status_code=400, detail="背景图数据不是合法 JPEG")
    if len(raw) > 6 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="背景图过大（压缩后应 ≤6MB）")
    path = _bg_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    return {"ok": True}


@app.get("/api/bg-image/main")
def bg_image_main(request: Request):
    """自定义背景图（需登录）。"""
    require_auth(request)
    path = _bg_path()
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="未设置自定义背景")
    with open(path, "rb") as f:
        content = f.read()
    return Response(content=content, media_type="image/jpeg",
                    headers={"Cache-Control": "no-cache"})


@app.get("/help/frps", response_class=HTMLResponse)
def help_frps():
    """frps 部署教程帮助片段（源 static/docs/frps-guide.zh.html）。
    结构照 Specus 凭据教程：前端按需拉取一次，注入帮助视图。"""
    with open("static/docs/frps-guide.zh.html", encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"Cache-Control": "no-cache"})


@app.get("/", response_class=HTMLResponse)
def index():
    with open("static/index.html", "rb") as f:
        return HTMLResponse(f.read().decode("utf-8"))


@app.on_event("startup")
def _startup():
    """启动：应用设置里的 admin 凭据；数据目录已有配置且 frpc 未跑则自动拉起。"""
    s = _read_settings()
    frpc.set_admin_creds(s.get("admin_user", "admin"), s.get("admin_pass", ""))
    if FAKE_FRPC:
        return
    with contextlib.suppress(Exception):
        if os.path.exists(frpc.FRPC_CONFIG) and not frpc.is_running():
            frpc.start(s, _list_tunnels_with_conn())
