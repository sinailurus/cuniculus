# -*- coding: utf-8 -*-
r"""frpc.toml 渲染器（任务书 D 分区）。

面板 SQLite 为唯一事实源 → 渲染全量 TOML → PUT /api/config → reload。
写法：字符串模板 + json.dumps 产 TOML basic string（\uXXXX 转义在 TOML 合法），
每次渲染后以 tomllib 做 round-trip 校验，渲染失败绝不写盘。
"""
import json

# M1 范围：tcp / udp（http/https vhost 在 M2）
TUNNEL_TYPES = ("tcp", "udp")

VALID_SETTINGS_KEYS = (
    "server_addr", "server_port", "auth_token",
    "admin_port", "admin_user", "admin_pass",
    "default_local_ip",
)

SETTINGS_DEFAULTS = {
    "server_addr": "",
    "server_port": "7000",
    "auth_token": "",
    "admin_port": "7400",
    "admin_user": "admin",
    "admin_pass": "",
    "default_local_ip": "127.0.0.1",
}

TOKEN_MASK = "••••••••"


def _s(v: str) -> str:
    """值转 TOML basic string（json.dumps 的转义集是 TOML 的子集）。"""
    return json.dumps(str(v), ensure_ascii=False)


def render_toml(settings: dict, tunnels: list) -> str:
    """渲染全量 frpc.toml。settings 含 server_addr 等；tunnels 为 DB 行 dict 列表。

   Raises:
        ValueError: 必填项缺失 / 隧道行非法（绝不产出半残配置）。
    """
    addr = (settings.get("server_addr") or "").strip()
    if not addr:
        raise ValueError("尚未配置 frps 服务器地址（server_addr）")
    server_port = _int(settings.get("server_port"), "server_port", 7000)
    admin_port = _int(settings.get("admin_port"), "admin_port", 7400)

    lines = [
        "# 本文件由 Cuniculus 面板渲染生成，手工修改会在下次应用时被覆盖。",
        f"serverAddr = {_s(addr)}",
        f"serverPort = {server_port}",
        'auth.method = "token"',
    ]
    token = (settings.get("auth_token") or "").strip()
    if token:
        lines.append(f"auth.token = {_s(token)}")
    lines += [
        "",
        "log.to = \"/data/frpc.log\"",
        'log.level = "info"',
        "log.maxDays = 3",
        "",
        f"webServer.addr = \"127.0.0.1\"",
        f"webServer.port = {admin_port}",
    ]
    admin_user = (settings.get("admin_user") or "").strip()
    admin_pass = (settings.get("admin_pass") or "").strip()
    if admin_user:
        lines.append(f"webServer.user = {_s(admin_user)}")
    if admin_pass:
        lines.append(f"webServer.password = {_s(admin_pass)}")

    enabled = [t for t in tunnels if t.get("enabled")]
    if enabled:
        lines.append("")
    for t in enabled:
        lines += _render_proxy(t)
    text = "\n".join(lines) + "\n"
    _validate(text)
    return text


def _render_proxy(t: dict) -> list:
    name = (t.get("name") or "").strip()
    ttype = (t.get("type") or "").strip()
    if not name:
        raise ValueError("存在未命名的隧道")
    if ttype not in TUNNEL_TYPES:
        raise ValueError(f"隧道「{name}」类型非法：{ttype}（M1 支持 tcp/udp）")
    local_ip = (t.get("local_ip") or "127.0.0.1").strip()
    local_port = _int(t.get("local_port"), f"「{name}」local_port")
    remote_port = _int(t.get("remote_port"), f"「{name}」remote_port")
    if not 1 <= local_port <= 65535:
        raise ValueError(f"隧道「{name}」本地端口超范围：{local_port}")
    if not 1 <= remote_port <= 65535:
        raise ValueError(f"隧道「{name}」远程端口超范围：{remote_port}")
    return [
        "[[proxies]]",
        f"name = {_s(name)}",
        f"type = {_s(ttype)}",
        f"localIP = {_s(local_ip)}",
        f"localPort = {local_port}",
        f"remotePort = {remote_port}",
        "",
    ]


def _int(v, label: str, default=None) -> int:
    if v in (None, "") and default is not None:
        return default
    try:
        return int(str(v).strip())
    except (ValueError, TypeError):
        raise ValueError(f"{label} 不是合法端口号：{v!r}")


def _validate(text: str) -> None:
    """tomllib round-trip：渲染产物必须是合法 TOML 且结构完整。"""
    import tomllib
    data = tomllib.loads(text)
    assert data.get("serverAddr"), "渲染结果缺 serverAddr"
    for p in data.get("proxies", []):
        assert p.get("name") and p.get("type"), "渲染结果存在残缺代理"


def validate_tunnel_row(t: dict, others: list) -> str | None:
    """写库前的业务校验。返回错误文案或 None。"""
    name = (t.get("name") or "").strip()
    if not name:
        return "隧道名称不能为空"
    if len(name) > 64:
        return "隧道名称过长（64 字以内）"
    if t.get("type") not in TUNNEL_TYPES:
        return "类型只能是 tcp / udp"
    try:
        local_port = int(t.get("local_port"))
        remote_port = int(t.get("remote_port"))
    except (ValueError, TypeError):
        return "端口必须是数字"
    if not 1 <= local_port <= 65535 or not 1 <= remote_port <= 65535:
        return "端口范围 1-65535"
    tid = t.get("id")
    for o in others:
        if o.get("id") == tid or not o.get("enabled"):
            continue
        if o.get("type") == t["type"] and int(o.get("remote_port") or 0) == remote_port:
            return f"远程端口 {remote_port}/{t['type']} 已被「{o['name']}」占用"
    return None
