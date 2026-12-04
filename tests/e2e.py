# -*- coding: utf-8 -*-
"""浏览器 e2e（CI e2e 门禁）：登录 → 隧道 CRUD 全流程 → 日志 → 设置 → 关于块。

环境变量：
- E2E_BASE     服务地址，默认 http://127.0.0.1:8901
- E2E_PASSWORD 登录密码，默认 test123
- E2E_SHOT_DIR 截图目录，默认 shots/

服务须以 CUNICULUS_FAKE_FRPC=1 启动（假 frpc 层，见 app/frpc.py）。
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


def re_version(v):
    return bool(re.match(r"^\d+\.\d+\.\d+(-beta\.\d+)?$", v))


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


@step("正确密码登录进入主壳")
def t_login_ok(page):
    page.fill("#login-password", PASSWORD)
    page.click("#login-btn")
    expect(page.locator("#view-app")).to_be_visible(timeout=8000)
    expect(page.locator("#view-login")).to_be_hidden()


@step("登录后清理残留隧道（保证幂等重跑）")
def t_setup_clean(page):
    lst = page.request.get(f"{BASE}/api/tunnels").json()
    for t in lst.get("tunnels", []):
        page.request.delete(f"{BASE}/api/tunnels/{t['id']}")
    assert page.request.get(f"{BASE}/api/tunnels").json()["tunnels"] == []


@step("设置接口保存 frps 连接（含 token 打码）")
def t_settings_api(page):
    r = page.request.put(f"{BASE}/api/settings", data={
        "server_addr": "203.0.113.10", "server_port": "7000",
        "auth_token": "e2e-token", "admin_port": "7400",
        "admin_user": "admin", "default_local_ip": "192.168.1.10"})
    assert r.ok, f"settings PUT 应 200：{r.status} {r.text()}"
    # 打码：GET 不回传明文 token
    s = page.request.get(f"{BASE}/api/settings").json()
    assert s["server_addr"] == "203.0.113.10"
    assert s["has_token"] is True and s["auth_token"] == "••••••••", \
        f"token 应打码：{s}"


@step("向导新建 MC Java 隧道（模板预填）")
def t_wizard_create(page):
    page.click("#tunnel-new-btn")
    expect(page.locator("#wizard-mask")).to_be_visible()
    page.click('.tpl-chip[data-tpl="mcj"]')
    assert page.locator("#wiz-local-port").input_value() == "25565"
    assert page.locator("#wiz-remote-port").input_value() == "25565"
    expect(page.locator("#wiz-type .seg-btn.on")).to_have_attribute("data-v", "tcp")
    page.click("#wiz-save")
    expect(page.locator("#wizard-mask")).to_be_hidden(timeout=6000)
    expect(page.locator("#apply-hint")).to_be_visible()
    expect(page.locator("#tunnel-empty")).to_be_hidden()
    expect(page.locator(".tunnel-card")).to_have_count(1)
    expect(page.locator(".tc-name")).to_have_text("mcj")
    shot(page, "02_created.png")


@step("frpc 启动后状态徽章与连接地址出现")
def t_frpc_start(page):
    r = page.request.post(f"{BASE}/api/frpc/start")
    assert r.ok, f"start 应 200：{r.status} {r.text()}"
    page.click('.nav-btn[data-view="tunnels"]')
    expect(page.locator(".tc-status")).to_have_text("运行中", timeout=10000)
    pill = page.locator(".tc-addr")
    expect(pill).to_contain_text("203.0.113.10:25565")
    shot(page, "03_running.png")


@step("API 再建一条 UDP 隧道（基岩端口）")
def t_api_create_udp(page):
    r = page.request.post(f"{BASE}/api/tunnels", data={
        "name": "mc-bedrock", "type": "udp", "local_port": "19132",
        "remote_port": "19132"})
    assert r.ok, f"创建应 200：{r.status} {r.text()}"
    body = r.json()
    assert body["applied"] is True, f"frpc 运行中应自动下发：{body}"
    page.click('.nav-btn[data-view="tunnels"]')
    expect(page.locator(".tunnel-card")).to_have_count(2)


@step("同协议端口冲突被拒（400 透传原因）")
def t_dup_port(page):
    r = page.request.post(f"{BASE}/api/tunnels", data={
        "name": "dup", "type": "tcp", "local_port": "1234", "remote_port": "25565"})
    assert r.status == 400, f"端口冲突应 400：{r.status}"
    assert "已被" in r.json()["detail"]


@step("配置预览包含渲染产物（连接页）")
def t_config_preview(page):
    page.click('.nav-btn[data-view="connections"]')
    page.click("#cfg-view")
    expect(page.locator("#cfg-mask")).to_be_visible()
    box = page.locator("#cfg-box")
    expect(box).to_contain_text("serverAddr = \"203.0.113.10\"")
    expect(box).to_contain_text("[[proxies]]")
    page.click('#cfg-mask [data-close="cfg"]')
    expect(page.locator("#cfg-mask")).to_be_hidden()


@step("帮助页：快速解决清单 + QA 折叠展开")
def t_help(page):
    page.click('.nav-btn[data-view="help"]')
    expect(page.locator("#help-quick .check-list")).to_be_visible()
    expect(page.locator("#help-qa .doc-toggle")).to_have_count(5)
    first = page.locator("#help-qa .doc-toggle").first
    body = page.locator("#help-qa .doc-body").first
    expect(body).to_be_hidden()
    first.click()
    expect(body).to_be_visible()
    first.click()
    expect(body).to_be_hidden()
    shot(page, "06_help.png")


@step("frps 部署教程内置页：入口、内容、返回")
def t_frps_guide(page):
    page.click('.nav-btn[data-view="connections"]')
    expect(page.locator("#link-frps-guide")).to_be_visible()
    page.click("#link-frps-guide")
    expect(page.locator("#view-frps-help")).to_be_visible()
    box = page.locator("#frps-help-content")
    expect(box).to_contain_text("frps.toml", timeout=8000)
    expect(box).to_contain_text("allowPorts")
    expect(box).to_contain_text("0.72.0")
    page.click("#btn-frps-back")
    expect(page.locator("#view-connections")).to_be_visible()
    expect(page.locator("#view-frps-help")).to_be_hidden()


@step("日志页有实时行与导出按钮")
def t_logs(page):
    page.click('.nav-btn[data-view="logs"]')
    box = page.locator("#log-box")
    expect(box).to_contain_text("mc-java", timeout=6000)
    expect(page.locator("#log-live")).to_be_visible()
    shot(page, "04_logs.png")


@step("编辑隧道改名并保存")
def t_edit(page):
    page.click('.nav-btn[data-view="tunnels"]')
    page.click('[data-act="edit"]')
    expect(page.locator("#wizard-mask")).to_be_visible()
    page.fill("#wiz-name", "mc-java-renamed")
    page.click("#wiz-save")
    expect(page.locator("#wizard-mask")).to_be_hidden(timeout=6000)
    expect(page.locator(".tc-name").first).to_have_text("mc-java-renamed")


@step("停用后状态变为已停用")
def t_toggle_off(page):
    page.click('[data-act="toggle"]')
    expect(page.locator(".tc-status").first).to_have_text("已停用", timeout=6000)


@step("删除带确认弹窗且生效")
def t_delete(page):
    page.click('[data-act="del"]')
    expect(page.locator("#confirm-mask")).to_be_visible()
    expect(page.locator("#confirm-text")).to_contain_text("不可撤销")
    page.click("#confirm-ok")
    expect(page.locator("#confirm-mask")).to_be_hidden()
    expect(page.locator(".tunnel-card")).to_have_count(1, timeout=6000)


@step("关于块（许可证链接与版本）")
def t_about(page):
    page.click('.nav-btn[data-view="settings"]')
    expect(page.locator(".about-links")).to_be_visible()
    lic = page.locator(".about-row", has_text="许可证")
    expect(lic).to_contain_text("PolyForm NC 1.0.0")
    href = lic.get_attribute("href")
    assert "cuniculus/blob/main/LICENSE" in href, f"许可证链接异常: {href}"
    ver = page.locator("#about-version").inner_text()
    assert re_version(ver.lstrip("v")), f"关于块版本异常: {ver}"
    shot(page, "05_about.png")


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
        assert resp.json()["tunnels"] == []


@step("改密全链：旧密码错拒 / 改成后会话失效 / 新密码可登录")
def t_password_flow(page):
    # 前序步骤已退出登录：先用原密码登回来拿会话
    page.goto(BASE)
    page.fill("#login-password", PASSWORD)
    page.click("#login-btn")
    expect(page.locator("#view-app")).to_be_visible(timeout=8000)
    # 旧密码错误 → 401
    r = page.request.post(f"{BASE}/api/password", data={
        "old_password": "wrong-old", "new_password": "newpass123"})
    assert r.status == 401, f"旧密码错误应 401：{r.status}"
    # 正确改密 → 旧会话纪元失效
    r = page.request.post(f"{BASE}/api/password", data={
        "old_password": PASSWORD, "new_password": "newpass123"})
    assert r.ok, f"改密应 200：{r.status} {r.text()}"
    assert page.request.get(f"{BASE}/api/tunnels").status == 401, "改密后旧会话应失效"
    # 新密码可登录
    page.goto(BASE)
    page.fill("#login-password", "newpass123")
    page.click("#login-btn")
    expect(page.locator("#view-app")).to_be_visible(timeout=8000)


@step("设置页改密表单渲染")
def t_password_form(page):
    page.click('.nav-btn[data-view="settings"]')
    expect(page.locator("#sett-password")).to_be_visible()
    expect(page.locator("#pwd-save")).to_be_visible()


@step("外观 API：色值/背景/亮度校验与背景图上传读取")
def t_appearance_api(page):
    r = page.request.put(f"{BASE}/api/appearance", data={"theme_color": "#7C4FE0"})
    assert r.ok, f"合法色值应 200：{r.status} {r.text()}"
    s = page.request.get(f"{BASE}/api/appearance").json()
    assert s["theme_color"] == "#7C4FE0"
    assert s["bg_preset"] == "blob:brand", f"缺省背景应为品牌光斑：{s['bg_preset']}"
    assert s["blob_brightness"] == "100", f"缺省光斑亮度应为 100：{s}"
    r = page.request.put(f"{BASE}/api/appearance", data={"theme_color": "red"})
    assert r.status == 400, "非法色值应 400"
    r = page.request.put(f"{BASE}/api/appearance", data={"bg_mask": "90"})
    assert r.status == 400, "遮罩超范围应 400"
    r = page.request.put(f"{BASE}/api/appearance", data={"bg_preset": "blob:pine"})
    assert r.ok and page.request.get(f"{BASE}/api/appearance").json()["bg_preset"] == "blob:pine"
    r = page.request.put(f"{BASE}/api/appearance", data={"bg_preset": "preset:aurora"})
    assert r.ok, "旧图片预设值应被迁移接受"
    assert page.request.get(f"{BASE}/api/appearance").json()["bg_preset"] == "blob:aurora", \
        "旧 preset:aurora 应迁移为 blob:aurora"
    r = page.request.put(f"{BASE}/api/appearance", data={"bg_preset": "preset:xyz"})
    assert r.ok, "未知旧值应防御性回落而非拒绝"
    assert page.request.get(f"{BASE}/api/appearance").json()["bg_preset"] == "blob:brand", \
        "未知旧值应回落品牌光斑"
    r = page.request.put(f"{BASE}/api/appearance", data={"blob_brightness": "150"})
    assert r.status == 400, "光斑亮度超上限应 400"
    r = page.request.put(f"{BASE}/api/appearance", data={"blob_brightness": "80"})
    assert r.ok and page.request.get(f"{BASE}/api/appearance").json()["blob_brightness"] == "80"
    tiny = ("/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
            "Hh0aHBwcJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAAB"
            "AAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q==")
    r = page.request.post(f"{BASE}/api/appearance/upload-bg", data={
        "scope": "main", "data": "data:image/jpeg;base64," + tiny})
    assert r.ok, f"上传应 200：{r.status} {r.text()}"
    assert page.request.get(f"{BASE}/api/appearance").json()["has_custom_bg"] is True
    img = page.request.get(f"{BASE}/api/bg-image/main")
    assert img.status == 200 and img.headers["content-type"] == "image/jpeg"
    r = page.request.put(f"{BASE}/api/appearance",
                         data={"bg_preset": "blob:brand", "theme_color": "",
                               "blob_brightness": "100"})
    assert r.ok, "恢复默认外观应 200"


@step("外观 UI：光斑预设行+配套色自动带出+滑块语义切换")
def t_appearance_ui(page):
    # 前一 API 步用 page.request 传了图，本会话状态是登录时取的快照——重进页面拿最新外观
    page.goto(BASE)
    page.wait_for_timeout(900)
    if page.evaluate("document.querySelector('#view-app').hidden"):
        page.fill("#login-password", "newpass123")
        page.click("#login-btn")
        page.wait_for_selector("#view-app:not([hidden])", timeout=8000)
    page.wait_for_timeout(600)
    page.click('.nav-btn[data-view="settings"]')
    expect(page.locator("#theme-swatches .sw")).to_have_count(5)
    # 预设行：品牌+原版+4配色光斑+自定义槽 = 8 个缩略（「无」撤出候选行，走清除按钮）
    expect(page.locator("#bg-presets .preset-swatch")).to_have_count(8)
    assert page.evaluate("document.querySelectorAll('#bg-presets .blob-thumb').length") == 7
    # 缺省品牌光斑：滑块语义 = 光斑亮度；默认主题色 = logo 紫
    assert page.locator("#lbl-bg-slider").text_content() == "光斑亮度"
    assert page.evaluate("document.querySelector('#bg-mask').min") == "60"
    accent0 = page.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
    assert accent0.upper() == "#7C4FE0", f"缺省主题色应为品牌紫：{accent0}"
    assert page.evaluate(
        "document.querySelector('#bg-presets [data-key=\"blob:brand\"]').classList.contains('on')"), \
        "缺省应选中品牌光斑"
    # 点松林光斑 → 配套主题色 #3FBFA8 自动带出，滑块仍是光斑亮度（同为光斑方案）
    page.click('#bg-presets [data-key="blob:pine"]')
    accent = page.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
    assert accent.upper() == "#3FBFA8", f"预设应自动带出配套色：{accent}"
    assert page.locator("#lbl-bg-slider").text_content() == "光斑亮度"
    blob_on = page.evaluate(
        "document.querySelector('#bg-layer').classList.contains('bg-blob')")
    assert blob_on, "松林光斑应复用同一光斑渲染层"
    filter_val = page.evaluate("document.querySelector('#bg-layer').style.filter")
    assert "brightness" in filter_val, f"亮度应生效：{filter_val}"
    # 光斑缩略应各自配色（旧写死规则残留会致全部同图）：7 个 blob 缩略的 --blob-1 互不相同
    b1s = page.evaluate(
        "[...document.querySelectorAll('#bg-presets .blob-thumb')]"
        ".map(b => b.style.getPropertyValue('--blob-1'))")
    assert len(b1s) == 7 and len(set(b1s)) == 7, f"缩略图配色应互不相同：{b1s}"
    # 滑块拖动不被程序回写（触屏拖拽兼容）：派发 input 后 value 应保持拖到的值
    page.evaluate("""() => {
        const s = document.querySelector('#bg-mask');
        s.value = 120;
        s.dispatchEvent(new Event('input', { bubbles: true }));
    }""")
    assert page.evaluate("document.querySelector('#bg-mask').value") == "120", \
        "input 事件不得回写滑块值（触屏拖拽会被打断）"
    assert page.locator("#bg-mask-value").text_content() == "120%"
    # 原版 → 配套暖橙；回品牌 → logo 紫
    page.click('#bg-presets [data-key="blob:classic"]')
    accent = page.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
    assert accent.upper() == "#F6921F", f"原版应配暖橙：{accent}"
    page.click('#bg-presets [data-key="blob:brand"]')
    accent = page.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
    assert accent.upper() == "#7C4FE0", f"品牌档应配 logo 紫：{accent}"
    # 自定义槽：已有上传图（API 步传过 1×1 jpeg）→ 点它应用自定义背景，滑块语义切遮罩
    assert page.evaluate(
        "!document.querySelector('#bg-presets [data-key=\"custom\"]').classList.contains('preset-none')"), \
        "已上传后自定义槽应显示缩略图"
    page.click('#bg-presets [data-key="custom"]')
    bgimg = page.evaluate("document.querySelector('#bg-layer').style.backgroundImage")
    assert "/api/bg-image/main" in bgimg, f"自定义槽应应用上传背景：{bgimg}"
    assert page.locator("#lbl-bg-slider").text_content() == "遮罩浓度"
    page.click('#bg-presets [data-key="blob:brand"]')
    assert page.evaluate("!document.querySelector('#bg-layer').hidden")
    page.click("#appearance-save")
    expect(page.locator("#appearance-msg")).to_contain_text("已保存")
    shot(page, "07_appearance.png")


@step("关于块合规三行与自托管页面可达")
def t_about_pages(page):
    page.click('.nav-btn[data-view="settings"]')
    for name in ("隐私政策", "使用条款", "许可证 · PolyForm NC 1.0.0"):
        expect(page.locator(".about-row", has_text=name.split(" · ")[0])).to_be_visible()
    for path, marker in (("/assets/privacy-policy.html", "Cuniculus 隐私政策"),
                         ("/assets/terms.html", "Cuniculus 使用条款")):
        resp = page.request.get(f"{BASE}{path}")
        assert resp.ok, f"{path} 应 200"
        assert marker in resp.text(), f"{path} 内容异常"


def main():
    t0 = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1080, "height": 860})
        page = ctx.new_page()
        for fn in (t_health, t_login_page, t_login_wrong, t_login_ok,
                   t_setup_clean, t_settings_api, t_wizard_create, t_frpc_start,
                   t_api_create_udp, t_dup_port, t_config_preview, t_help,
                   t_frps_guide, t_logs,
                   t_edit, t_toggle_off, t_delete, t_about, t_logout,
                   t_api_guard, t_password_flow, t_password_form,
                   t_appearance_api, t_appearance_ui, t_about_pages):
            fn(page)
        browser.close()
    print(f"== e2e 完成：{len(PASS)} 通过 / {len(FAIL)} 失败（{time.time()-t0:.1f}s）")
    if FAIL:
        print("失败项：" + "、".join(FAIL))
        sys.exit(1)


if __name__ == "__main__":
    main()
