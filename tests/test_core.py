# -*- coding: utf-8 -*-
"""核心单测：版本一致性、鉴权令牌、数据层、TOML 渲染、状态解析防御。
脚本式运行：python tests/test_core.py（CI unit-tests 门禁）。
"""
import os
import re
import sys
import tempfile
import time

# 数据目录指向临时路径（app.db 在 import 时读取 DATA_DIR）
_TMP = tempfile.mkdtemp(prefix="cuniculus-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["AUTH_PASSWORD"] = "unit-test-pass"
os.environ["CUNICULUS_FAKE_FRPC"] = "0"

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)


def test_version_consistency():
    """APP_VERSION 格式合法且与 CHANGELOG 当前条目一致。"""
    from app.main import APP_VERSION
    assert re.match(r"^\d+\.\d+\.\d+(-beta\.\d+)?$", APP_VERSION), f"版本格式异常: {APP_VERSION}"
    changelog = open(os.path.join(_ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    assert f"[{APP_VERSION}]" in changelog, f"CHANGELOG 缺少 [{APP_VERSION}] 条目"
    print(f"  版本一致性 OK（{APP_VERSION}）")


def test_auth_token_roundtrip():
    """会话令牌：签发→校验通过；篡改 / 过期 / 旧纪元令牌一律拒绝。"""
    from app import auth
    token = auth.make_token()
    assert auth.verify_token(token), "新令牌应通过校验"
    assert not auth.verify_token(token[:-2] + "xx"), "篡改签名的令牌应被拒绝"
    expired = f"{int(time.time()) - 10}.0.{auth._sign(f'{int(time.time()) - 10}.0')}"
    assert not auth.verify_token(expired), "过期令牌应被拒绝"
    assert not auth.verify_token(None), "空令牌应被拒绝"
    assert not auth.verify_token("garbage.token"), "畸形令牌应被拒绝"
    print("  鉴权令牌 OK")


def test_auth_password():
    """密码校验：env 初始值命中 / 非命中；面板哈希优先级。"""
    from app import auth
    assert auth.check_password("unit-test-pass"), "正确密码应通过"
    assert not auth.check_password("wrong"), "错误密码应拒绝"
    assert auth.auth_enabled(), "设置 env 密码后应视为启用鉴权"
    assert auth.password_source() == "env", "密码来源应为 env"
    auth.set_password_hash("panel-pass")
    assert auth.check_password("panel-pass"), "面板密码应优先并生效"
    assert not auth.check_password("unit-test-pass"), "旧 env 密码应失效"
    assert auth.password_source() == "custom", "密码来源应为 custom"
    print("  密码来源与优先级 OK")


def test_db_settings_and_tunnels():
    """数据层：设置读写 + 隧道表 CRUD（幂等初始化）。"""
    from app import db as dbmod
    dbmod.init_db()
    dbmod.init_db()  # 幂等
    with dbmod.db() as conn:
        dbmod.set_setting(conn, "k", "v")
        assert dbmod.get_setting(conn, "k") == "v"
        assert dbmod.get_setting(conn, "missing", "dft") == "dft"
        now = "2026-12-03T00:00:00"
        conn.execute(
            "INSERT INTO tunnels(name, type, local_ip, local_port, remote_port,"
            " custom_domain, enabled, note, created_at, updated_at)"
            " VALUES ('mc', 'tcp', '127.0.0.1', 25565, 25565, '', 1, '', ?, ?)",
            (now, now))
        row = conn.execute("SELECT * FROM tunnels WHERE name='mc'").fetchone()
        assert row["local_port"] == 25565 and row["enabled"] == 1
    print("  数据层 OK")


# ---- TOML 渲染管线 ----------------------------------------------------------

BASE_SETTINGS = {
    "server_addr": "203.0.113.10", "server_port": "7000",
    "auth_token": "s3cret!tok#en", "admin_port": "7400",
    "admin_user": "admin", "admin_pass": "pw", "default_local_ip": "192.168.1.10",
}
T1 = {"id": 1, "name": "mc-java", "type": "tcp", "local_ip": "192.168.1.10",
      "local_port": 25565, "remote_port": 25565, "enabled": 1, "note": ""}
T2 = {"id": 2, "name": "mc-bedrock", "type": "udp", "local_ip": "127.0.0.1",
      "local_port": 19132, "remote_port": 19132, "enabled": 1, "note": ""}
T_OFF = {"id": 3, "name": "off", "type": "tcp", "local_ip": "127.0.0.1",
         "local_port": 22, "remote_port": 2222, "enabled": 0, "note": ""}


def test_render_roundtrip():
    """渲染产物必须经 tomllib round-trip 且字段语义正确。"""
    import tomllib
    from app.render import render_toml
    text = render_toml(BASE_SETTINGS, [T1, T2, T_OFF])
    data = tomllib.loads(text)
    assert data["serverAddr"] == "203.0.113.10"
    assert data["serverPort"] == 7000
    assert data["auth"]["method"] == "token" and data["auth"]["token"] == "s3cret!tok#en"
    names = [p["name"] for p in data["proxies"]]
    assert names == ["mc-java", "mc-bedrock"], f"停用隧道不应渲染：{names}"
    p = data["proxies"][0]
    assert p["type"] == "tcp" and p["localIP"] == "192.168.1.10"
    assert p["localPort"] == 25565 and p["remotePort"] == 25565
    assert data["webServer"]["port"] == 7400
    print("  TOML 渲染 round-trip OK")


def test_render_escaping_and_errors():
    """特殊字符 token 转义合法；缺 server_addr / 非法行必须报错不产出半残配置。"""
    import tomllib
    from app.render import render_toml
    tricky = dict(BASE_SETTINGS, auth_token='quo"te\\back\nline')
    data = tomllib.loads(render_toml(tricky, [T1]))
    assert data["auth"]["token"] == 'quo"te\\back\nline', "特殊字符应无损转义"
    try:
        render_toml(dict(BASE_SETTINGS, server_addr=""), [T1])
        raise AssertionError("缺 server_addr 应报错")
    except ValueError:
        pass
    for bad in (dict(T1, local_port="abc"), dict(T1, remote_port=70000),
                dict(T1, name=""), dict(T1, type="http")):
        try:
            render_toml(BASE_SETTINGS, [bad])
            raise AssertionError(f"非法行应报错：{bad}")
        except ValueError:
            pass
    print("  渲染转义与报错路径 OK")


def test_tunnel_validation():
    """写库前校验：重名远程端口 / 非法类型 / 端口范围。"""
    from app.render import validate_tunnel_row
    assert validate_tunnel_row(dict(T1), []) is None
    assert validate_tunnel_row(dict(T1, remote_port=25565, type="udp"), [T1]) is None, \
        "不同协议同端口不冲突"
    assert validate_tunnel_row(dict(T1, id=None), [T1]) == "远程端口 25565/tcp 已被「mc-java」占用"
    assert validate_tunnel_row(dict(T1, type="http"), []) is not None
    assert validate_tunnel_row(dict(T1, local_port=0), []) is not None
    assert validate_tunnel_row(dict(T1, name=""), []) is not None
    print("  隧道校验规则 OK")


def test_status_parse_defensive():
    """/api/status 畸形样本防御（真实第三方 API 字段形状不可信）。"""
    from app.frpc import parse_proxy_status
    assert parse_proxy_status("") == {}
    assert parse_proxy_status("not json at all") == {}
    assert parse_proxy_status('["flat list"]') == {}
    assert parse_proxy_status('{"tcp": "should be list"}') == {}
    assert parse_proxy_status('{"tcp": [123, "str", {"no_name": 1}]}') == {}
    assert parse_proxy_status('{"tcp": [{"name": "a", "status": 123, "err": null}]}') == \
        {"a": {"status": "", "err": ""}}
    good = parse_proxy_status(
        '{"tcp": [{"name": "mc", "status": "running", "err": "", "extra": {"x": 1}}],'
        ' "udp": [{"name": "br", "status": "start error", "err": "port already used"}]}')
    assert good["mc"]["status"] == "running"
    assert good["br"]["err"] == "port already used"
    print("  状态解析畸形防御 OK")


def test_frpc_module_contract():
    """frpc 管理通道：二进制缺失探测返回空串，admin 探测不抛异常（降级语义）。"""
    from app import frpc
    assert isinstance(frpc.binary_version(), str), "版本探测应返回字符串"
    code, _ = frpc.frpc_healthz()  # 无 frpc 时连接失败，码为 0
    assert code in (0, 200), f"healthz 探测应返回 0 或 200，实得 {code}"
    assert not frpc.is_running(), "未启动时不应报告运行中"
    print("  frpc 管理通道降级语义 OK")


def main():
    print("== Cuniculus 核心单测")
    test_version_consistency()
    test_auth_token_roundtrip()
    test_auth_password()
    test_db_settings_and_tunnels()
    test_render_roundtrip()
    test_render_escaping_and_errors()
    test_tunnel_validation()
    test_status_parse_defensive()
    test_frpc_module_contract()
    print("全部通过")


if __name__ == "__main__":
    main()
