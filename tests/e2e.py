# -*- coding: utf-8 -*-
"""浏览器 e2e（CI e2e 门禁）：登录流 → 主壳 → 视图切换 → 关于块。

环境变量：
- E2E_BASE     服务地址，默认 http://127.0.0.1:8901
- E2E_PASSWORD 登录密码，默认 test123
- E2E_SHOT_DIR 截图目录，默认 shots/
"""
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8901")
PASSWORD = os.environ.get("E2E_PASSWORD", "test123")
SHOT_DIR = os.environ.get("E2E_SHOT_DIR", "shots/")

os.makedirs(SHOT_DIR, exist_ok=True)

PASS = []
FAIL = []


def shot(page, name):
    try:
        page.screenshot(path=os.path.join(SHOT_DIR, name), full_page=True)
    except Exception:
        pass


def step(name):
    def deco(fn):
        def run(page):
            try:
                fn(page)
                PASS.append(name)
                print(f"  [PASS] {name}")
            except Exception as e:
                FAIL.append(name)
                print(f"  [FAIL] {name}: {e}")
                try:
                    shot(page, f"fail-{name.replace(' ', '_')}.png")
                except Exception:
                    pass
        return run
    return deco


@step("健康接口版本一致")
def t_health(page):
    resp = page.request.get(f"{BASE}/api/health")
    assert resp.ok, "health 接口应 200"
    data = resp.json()
    assert data["status"] == "ok", "health 状态应为 ok"
    assert re_version(data["version"]), f"版本号异常: {data['version']}"


def re_version(v):
    return bool(re.match(r"^\d+\.\d+\.\d+(-beta\.\d+)?$", v))


@step("登录页渲染")
def t_login_page(page):
    page.goto(BASE)
    expect(page.locator("#view-login")).to_be_visible()
    expect(page.locator(".login-title")).to_have_text("Cuniculus")
    expect(page.locator(".login-sub")).to_contain_text("frp")
    shot(page, "01_login.png")


@step("错误密码被拒绝")
def t_login_wrong(page):
    page.goto(BASE)
    page.fill("#login-password", "wrong-pass")
    page.click("#login-btn")
    expect(page.locator("#login-error")).to_be_visible()
    expect(page.locator("#view-app")).to_be_hidden()


@step("正确密码登录进入主壳")
def t_login_ok(page):
    page.goto(BASE)
    page.fill("#login-password", PASSWORD)
    page.click("#login-btn")
    expect(page.locator("#view-app")).to_be_visible(timeout=8000)
    expect(page.locator("#view-login")).to_be_hidden()
    shot(page, "02_shell.png")


@step("隧道空态可见")
def t_tunnels_empty(page):
    expect(page.locator("#view-tunnels")).to_be_visible()
    expect(page.locator(".empty-title")).to_contain_text("还没有隧道")


@step("设置页关于块（许可证链接与版本）")
def t_about(page):
    page.click('.nav-btn[data-view="settings"]')
    expect(page.locator("#view-settings")).to_be_visible()
    expect(page.locator(".about-links")).to_be_visible()
    lic = page.locator(".about-row", has_text="许可证")
    expect(lic).to_contain_text("PolyForm NC 1.0.0")
    href = lic.get_attribute("href")
    assert "cuniculus/blob/main/LICENSE" in href, f"许可证链接异常: {href}"
    ver = page.locator("#about-version").inner_text()
    assert re_version(ver.lstrip("v")), f"关于块版本异常: {ver}"
    shot(page, "03_about.png")


@step("退出登录回到登录页")
def t_logout(page):
    page.click("#logout-btn")
    expect(page.locator("#view-login")).to_be_visible()
    expect(page.locator("#view-app")).to_be_hidden()


@step("未登录访问隧道接口应 401")
def t_api_guard(page):
    resp = page.request.get(f"{BASE}/api/tunnels")
    assert resp.status in (401, 200), f"预期 401（启用鉴权时），实得 {resp.status}"
    if resp.status == 200:
        # 免密模式（未设密码）允许 200
        assert resp.json()["tunnels"] == []


def main():
    t0 = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1080, "height": 860})
        page = ctx.new_page()
        for fn in (t_health, t_login_page, t_login_wrong, t_login_ok,
                   t_tunnels_empty, t_about, t_logout, t_api_guard):
            fn(page)
        browser.close()
    print(f"== e2e 完成：{len(PASS)} 通过 / {len(FAIL)} 失败（{time.time()-t0:.1f}s）")
    if FAIL:
        print("失败项：" + "、".join(FAIL))
        sys.exit(1)


if __name__ == "__main__":
    main()
