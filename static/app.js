/* Cuniculus 前端逻辑（M1）：隧道 CRUD、向导、日志、frps 设置。
 * 约定：不使用原生 alert/confirm/select；提示一律内联文本。 */
"use strict";

const $ = (sel) => document.querySelector(sel);

async function api(path, opts = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    ...opts,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.detail || `HTTP ${resp.status}`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

/* 剪贴板：LAN 的 http 环境没有 navigator.clipboard，textarea 降级兜底 */
function copyText(text, msgEl, okMsg = "已复制") {
  const done = () => {
    if (msgEl) { msgEl.textContent = okMsg; msgEl.hidden = false;
      setTimeout(() => { msgEl.hidden = true; }, 2500); }
  };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(done).catch(() => legacyCopy(text, done));
  } else {
    legacyCopy(text, done);
  }
}
function legacyCopy(text, done) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.cssText = "position:fixed;opacity:0;top:0";
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand("copy"); done(); } catch (e) { /* 忽略 */ }
  ta.remove();
}

/* ---- 视图与登录 ---- */
function showLogin() {
  $("#view-login").hidden = false;
  $("#view-app").hidden = true;
  $("#login-password").value = "";
  appearanceState.loaded = false;  // 下次登录重新拉外观（改密/退出后状态作废）
}
function showApp() {
  $("#view-login").hidden = true;
  $("#view-app").hidden = false;
}

$("#login-card").addEventListener("submit", async () => {
  const btn = $("#login-btn");
  const errEl = $("#login-error");
  errEl.hidden = true;
  btn.disabled = true;
  try {
    await api("/api/login", {
      method: "POST",
      body: JSON.stringify({ password: $("#login-password").value }),
    });
    showApp();
    onEnterApp();
  } catch (e) {
    errEl.textContent = e.status === 429 ? e.message : "密码错误，请重试";
    errEl.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

$("#logout-btn").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST" }); } catch (e) { /* 忽略 */ }
  stopTimers();
  showLogin();
});

$("#app-nav").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".nav-btn");
  if (!btn) return;
  switchView(btn.dataset.view);
});

function switchView(name) {
  for (const b of document.querySelectorAll(".nav-btn")) {
    b.classList.toggle("active", b.dataset.view === name);
  }
  for (const sec of document.querySelectorAll(".panel-view")) {
    sec.hidden = sec.id !== "view-" + name;
  }
  if (name === "connections") { fillSettings(); fillAbout(); }
  if (name === "settings") { loadAppearance(); fillAbout(); }
  if (name === "frps-help") loadFrpsGuide();
  if (name === "logs") loadLogs();
  if (name === "tunnels") loadTunnels();
}

/* frps 部署教程（Specus 凭据教程同款：按需拉取一次注入帮助视图） */
async function loadFrpsGuide() {
  const box = $("#frps-help-content");
  try {
    const res = await fetch("/help/frps", { cache: "no-cache" });
    box.innerHTML = await res.text();
  } catch (e) {
    box.textContent = "教程加载失败，请刷新重试";
  }
}
$("#link-frps-guide").addEventListener("click", () => switchView("frps-help"));
$("#btn-frps-back").addEventListener("click", () => switchView("connections"));

/* 帮助页 QA 折叠（doc-collapse 定稿：恒橙 + 箭头转向） */
for (const tgl of document.querySelectorAll(".doc-toggle")) {
  const body = tgl.nextElementSibling;
  const flip = () => {
    const open = body.classList.toggle("open");
    tgl.classList.toggle("open", open);
    tgl.setAttribute("aria-expanded", String(open));
  };
  tgl.addEventListener("click", flip);
  tgl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); }
  });
}

/* ---- 隧道 ---- */
let tunnels = [];
let serverAddr = "";

const STATUS_TEXT = {
  running: "运行中", new: "已下发", start_err: "启动失败", wait_start: "等待连接",
  checking: "检查中", wait: "等待连接", closed: "已关闭",
};

function statusClass(t) {
  if (!t.enabled) return "off";
  const s = t.proxy_status || "";
  if (s === "running") return "running";
  if (s === "start_err" || t.proxy_err) return "error";
  return "";
}
function statusText(t) {
  if (!t.enabled) return "已停用";
  const s = t.proxy_status || "";
  if (STATUS_TEXT[s]) return STATUS_TEXT[s];
  return s || "—";
}

function renderTunnels() {
  const list = $("#tunnel-list");
  $("#tunnel-empty").hidden = tunnels.length > 0;
  list.innerHTML = tunnels.map((t) => {
    const addr = serverAddr && t.enabled
      ? `${esc(serverAddr)}:${t.remote_port}` : "";
    return `<div class="panel tunnel-card">
      <div class="tc-head">
        <span class="tc-name">${esc(t.name)}</span>
        <span class="tc-type">${esc((t.type || "").toUpperCase())}</span>
        <span class="tc-status ${statusClass(t)}">${esc(statusText(t))}</span>
      </div>
      <div class="tc-ports">本地 <span class="mono">${esc(t.local_ip)}:${t.local_port}</span>
        → 远程 <span class="mono">${t.remote_port}</span></div>
      ${addr ? `<button type="button" class="tc-addr" data-addr="${addr}">
        <span>${addr}</span><span class="copy-tail">复制地址</span></button>` : ""}
      ${t.proxy_err ? `<div class="tc-err">frpc：${esc(t.proxy_err)}</div>` : ""}
      ${t.note ? `<div class="tc-note">${esc(t.note)}</div>` : ""}
      <div class="tc-actions">
        <button type="button" class="btn small ghost" data-act="edit" data-id="${t.id}">编辑</button>
        <button type="button" class="btn small ghost" data-act="toggle" data-id="${t.id}">${t.enabled ? "停用" : "启用"}</button>
        <button type="button" class="btn small ghost" data-act="del" data-id="${t.id}">删除</button>
      </div>
    </div>`;
  }).join("");
}

let applyTimer = null;
function showApply(msg, bad) {
  const el = $("#apply-hint");
  el.textContent = msg;
  el.classList.toggle("bad", !!bad);
  el.hidden = false;
  clearTimeout(applyTimer);
  applyTimer = setTimeout(() => { el.hidden = true; }, 6000);
}

async function loadTunnels() {
  try {
    const data = await api("/api/tunnels");
    tunnels = data.tunnels || [];
    serverAddr = data.server_addr || "";
    renderTunnels();
  } catch (e) { /* 静默，下一轮轮询再试 */ }
}

$("#tunnel-list").addEventListener("click", (ev) => {
  const addrBtn = ev.target.closest(".tc-addr");
  if (addrBtn) { copyText(addrBtn.dataset.addr, addrBtn.querySelector(".copy-tail"), "已复制"); return; }
  const btn = ev.target.closest("[data-act]");
  if (!btn) return;
  const t = tunnels.find((x) => x.id === +btn.dataset.id);
  if (!t) return;
  if (btn.dataset.act === "edit") openWizard(t);
  if (btn.dataset.act === "toggle") toggleTunnel(t);
  if (btn.dataset.act === "del") {
    showConfirm("删除隧道", `删除「${t.name}」？朋友的连接地址将立即失效，此操作不可撤销。`, () => delTunnel(t));
  }
});

async function toggleTunnel(t) {
  try {
    const r = await api(`/api/tunnels/${t.id}/toggle`, { method: "POST" });
    showApply(r.apply_msg || "已切换", !r.applied);
    await loadTunnels();
  } catch (e) { showApply(e.message, true); }
}

function delTunnel(t) {
  return api(`/api/tunnels/${t.id}`, { method: "DELETE" })
    .then((r) => { showApply(r.apply_msg || "已删除", !r.applied); return loadTunnels(); })
    .catch((e) => showApply(e.message, true));
}

/* ---- 新建/编辑向导 ---- */
const TEMPLATES = {
  mcj: { label: "MC Java", hint: "Minecraft Java 版联机：朋友在多人游戏里输 VPS_IP:远程端口", type: "tcp", local: 25565, remote: 25565 },
  mcb: { label: "MC 基岩", hint: "Minecraft 基岩版联机（UDP）：注意主机添加服务器地址处填 VPS_IP:远程端口", type: "udp", local: 19132, remote: 19132 },
  ssh: { label: "SSH", hint: "远程 SSH：远程端口默认 2222，避开 VPS 自身的 22", type: "tcp", local: 22, remote: 2222 },
  rdp: { label: "RDP", hint: "Windows 远程桌面：远程工具里填 VPS_IP:远程端口", type: "tcp", local: 3389, remote: 3389 },
  ttr: { label: "泰拉瑞亚", hint: "泰拉瑞亚联机（TCP 7777）", type: "tcp", local: 7777, remote: 7777 },
  custom: { label: "自定义", hint: "自由填写协议与端口", type: "tcp", local: "", remote: "" },
};
let wizardId = null; // null=新建
let wizardType = "tcp";

function wizType(v) {
  wizardType = v;
  for (const b of document.querySelectorAll("#wiz-type .seg-btn")) {
    b.classList.toggle("on", b.dataset.v === v);
  }
}

function openWizard(t) {
  wizardId = t ? t.id : null;
  $("#wizard-title").textContent = t ? "编辑隧道" : "新建隧道";
  $("#wiz-name").value = t ? t.name : "";
  wizType(t ? t.type : "tcp");
  $("#wiz-local-ip").value = t ? t.local_ip : "";
  $("#wiz-local-port").value = t ? t.local_port : "";
  $("#wiz-remote-port").value = t ? t.remote_port : "";
  $("#wiz-note").value = t ? (t.note || "") : "";
  $("#wiz-err").hidden = true;
  $("#tpl-hint").textContent = t ? "编辑中：模板仅用于快速预填，改动保存后生效。" : "选一个场景模板，端口会自动预填。";
  for (const c of document.querySelectorAll(".tpl-chip")) c.classList.remove("on");
  $("#wizard-mask").hidden = false;
}

$("#tunnel-new-btn").addEventListener("click", () => openWizard(null));

$("#tpl-row").addEventListener("click", (ev) => {
  const chip = ev.target.closest(".tpl-chip");
  if (!chip) return;
  const tpl = TEMPLATES[chip.dataset.tpl];
  for (const c of document.querySelectorAll(".tpl-chip")) c.classList.toggle("on", c === chip);
  wizType(tpl.type);
  $("#wiz-local-port").value = tpl.local;
  $("#wiz-remote-port").value = tpl.remote;
  $("#tpl-hint").textContent = tpl.hint;
  if (chip.dataset.tpl !== "custom" && !$("#wiz-name").value) {
    $("#wiz-name").value = chip.dataset.tpl;
  }
});

$("#wiz-type").addEventListener("click", (ev) => {
  const b = ev.target.closest(".seg-btn");
  if (b) wizType(b.dataset.v);
});

$("#wiz-save").addEventListener("click", async () => {
  const errEl = $("#wiz-err");
  errEl.hidden = true;
  const body = {
    name: $("#wiz-name").value.trim(),
    type: wizardType,
    local_ip: $("#wiz-local-ip").value.trim(),
    local_port: $("#wiz-local-port").value.trim(),
    remote_port: $("#wiz-remote-port").value.trim(),
    note: $("#wiz-note").value.trim(),
  };
  if (!/^[A-Za-z0-9_-]+$/.test(body.name)) {
    errEl.textContent = "名称只能用字母、数字、横线和下划线";
    errEl.hidden = false;
    return;
  }
  if (!/^\d+$/.test(body.local_port) || !/^\d+$/.test(body.remote_port)) {
    errEl.textContent = "端口必须是数字";
    errEl.hidden = false;
    return;
  }
  const btn = $("#wiz-save");
  btn.disabled = true;
  try {
    const r = wizardId === null
      ? await api("/api/tunnels", { method: "POST", body: JSON.stringify(body) })
      : await api(`/api/tunnels/${wizardId}`, { method: "PUT", body: JSON.stringify(body) });
    $("#wizard-mask").hidden = true;
    showApply(r.apply_msg || "已保存", !r.applied);
    await loadTunnels();
  } catch (e) {
    errEl.textContent = e.message;
    errEl.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

/* ---- 确认弹窗（应用内，替代原生 confirm） ---- */
let confirmCb = null;
function showConfirm(title, text, cb) {
  $("#confirm-title").textContent = title;
  $("#confirm-text").textContent = text;
  confirmCb = cb;
  $("#confirm-mask").hidden = false;
}
$("#confirm-ok").addEventListener("click", () => {
  $("#confirm-mask").hidden = true;
  if (confirmCb) confirmCb();
  confirmCb = null;
});

/* 弹窗关闭（✕ / 取消 / Esc） */
for (const maskId of ["wizard", "confirm", "cfg"]) {
  document.querySelectorAll(`[data-close="${maskId}"]`).forEach((b) => {
    b.addEventListener("click", () => { $(`#${maskId}-mask`).hidden = true; });
  });
}
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") {
    for (const id of ["wizard", "confirm", "cfg"]) $(`#${id}-mask`).hidden = true;
  }
});

/* ---- 日志 ---- */
let logLive = true;
let logTimer = null;

async function loadLogs() {
  try {
    const r = await api("/api/logs?tail=300");
    const box = $("#log-box");
    box.textContent = r.lines?.length ? r.lines.join("\n") : "暂无日志（frpc 未运行或日志文件尚未生成）";
    $("#log-status").textContent = r.lines?.length ? `${r.lines.length} 行` : "";
    box.scrollTop = box.scrollHeight;
  } catch (e) { /* 静默 */ }
}

$("#log-live").addEventListener("click", (ev) => {
  logLive = !logLive;
  const btn = ev.currentTarget;
  btn.classList.toggle("on", logLive);
  btn.textContent = logLive ? "实时刷新 · 开" : "实时刷新 · 关";
  btn.setAttribute("aria-pressed", String(logLive));
  setLogTimer();
});
function setLogTimer() {
  clearInterval(logTimer);
  if (logLive && !$("#view-logs").hidden) logTimer = setInterval(loadLogs, 3000);
}
$("#log-copy").addEventListener("click", () => {
  copyText($("#log-box").textContent, $("#log-msg"), "日志已复制");
});
$("#log-export").addEventListener("click", () => {
  const blob = new Blob([$("#log-box").textContent], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "frpc-log.txt";
  a.click();
  URL.revokeObjectURL(a.href);
  $("#log-msg").textContent = "已导出 frpc-log.txt";
});

/* ---- 外观（主题色 / 背景图）----
 * 主题色写入 :root 的 --accent 系列变量全 app 生效；背景走独立层 + 遮罩/亮度。
 * 预设全部为光斑方案：同一 CSS 渲染换配色变量（图片壁纸仅作档案留存于素材库）；
 * 每个光斑预设配套主题色：选中自动带出（缩略图右上角色点标识，可再单独改）。
 * 自定义图前端压缩为 JPEG（长边 ≤1920）后上传，服务端只收 JPEG。 */
/* 品牌色家族标准：logo 色 = 默认主题色 = 默认光斑主色（Cuniculus logo 紫渐变 #7c4fe0→#4c1d95） */
const DEFAULT_ACCENT = "#7C4FE0";
const THEME_PRESETS = ["#F6921F", "#7C4FE0", "#4F8EF7", "#3FA66B", "#E5484D"];

/* 光斑预设：同一渲染换配色（--blob-* 变量），配套主题色 color（品牌档默认置顶） */
const BLOB_THEMES = {
  "blob:brand": {
    name: "光斑·品牌", color: "#7C4FE0",
    vars: "--blob-1:rgba(139,92,246,.34);--blob-2:rgba(96,165,250,.22);--blob-3:rgba(167,139,250,.20);--blob-4:rgba(232,137,74,.15);--blob-base-1:#17142c;--blob-base-2:#0f0d1c;--blob-base-3:#0b0b12",
  },
  "blob:classic": {
    name: "光斑·原版", color: "#F6921F",
    vars: "--blob-1:rgba(232,137,74,.32);--blob-2:rgba(96,165,250,.26);--blob-3:rgba(52,211,153,.20);--blob-4:rgba(167,139,250,.14);--blob-base-1:#1B1730;--blob-base-2:#100E18;--blob-base-3:#0C0C12",
  },
  "blob:aurora": {
    name: "光斑·极光", color: "#22A2AD",
    vars: "--blob-1:rgba(34,162,173,.30);--blob-2:rgba(96,165,250,.26);--blob-3:rgba(52,211,153,.24);--blob-4:rgba(129,201,149,.15);--blob-base-1:#0d1b3a;--blob-base-2:#0a1228;--blob-base-3:#070b18",
  },
  "blob:sunset": {
    name: "光斑·日落", color: "#E06A12",
    vars: "--blob-1:rgba(232,106,18,.34);--blob-2:rgba(226,90,90,.26);--blob-3:rgba(250,180,90,.20);--blob-4:rgba(224,106,90,.14);--blob-base-1:#2a1626;--blob-base-2:#1a0f1a;--blob-base-3:#120b12",
  },
  "blob:candy": {
    name: "光斑·糖果", color: "#C084FC",
    vars: "--blob-1:rgba(192,132,252,.32);--blob-2:rgba(244,114,182,.26);--blob-3:rgba(103,232,249,.18);--blob-4:rgba(167,139,250,.16);--blob-base-1:#241532;--blob-base-2:#160f22;--blob-base-3:#0f0c16",
  },
  "blob:pine": {
    name: "光斑·松林", color: "#3FBFA8",
    vars: "--blob-1:rgba(47,158,143,.30);--blob-2:rgba(82,194,173,.24);--blob-3:rgba(20,101,90,.28);--blob-4:rgba(102,212,180,.14);--blob-base-1:#0a1c20;--blob-base-2:#0b2019;--blob-base-3:#071310",
  },
  "blob:deepsea": {
    name: "光斑·深海", color: "#2B9FC7",
    vars: "--blob-1:rgba(30,143,176,.32);--blob-2:rgba(43,159,199,.26);--blob-3:rgba(25,192,200,.20);--blob-4:rgba(59,130,246,.16);--blob-base-1:#061a2e;--blob-base-2:#0a1226;--blob-base-3:#060a14",
  },
};

function _hexRgb(hex) {
  const m = hex.replace("#", "");
  return [parseInt(m.slice(0, 2), 16), parseInt(m.slice(2, 4), 16), parseInt(m.slice(4, 6), 16)];
}
function _mixHex(hex, ratio) {
  const [r, g, b] = _hexRgb(hex);
  const f = v => Math.round(v + (255 - v) * ratio);
  return `#${[f(r), f(g), f(b)].map(v => v.toString(16).padStart(2, "0")).join("")}`;
}
function applyTheme(color) {
  const c = color || DEFAULT_ACCENT;
  const [r, g, b] = _hexRgb(c);
  const root = document.documentElement;
  root.style.setProperty("--accent", c);
  root.style.setProperty("--accent-strong", _mixHex(c, .35));
  root.style.setProperty("--accent-weak", `rgba(${r}, ${g}, ${b}, .12)`);
}
function applyBgLayer(preset, maskPct, brightnessPct, resyncSlider = true) {
  const el = $("#bg-layer");
  el.classList.remove("bg-blob");
  el.style.backgroundImage = "";
  el.style.filter = "";
  if (preset && preset.startsWith("blob:")) {
    const theme = BLOB_THEMES[preset] || BLOB_THEMES["blob:brand"];
    el.hidden = false;
    el.classList.add("bg-blob");          // 出厂光斑背景（同一渲染换配色变量）
    for (const decl of theme.vars.split(";")) {
      const i = decl.indexOf(":");
      el.style.setProperty(decl.slice(0, i).trim(), decl.slice(i + 1).trim());
    }
    el.style.filter = `brightness(${(brightnessPct || 100) / 100})`;
  } else if (preset === "custom") {
    const dark = (maskPct / 100).toFixed(2);
    el.hidden = false;
    el.style.backgroundImage =
      `linear-gradient(rgba(5, 8, 14, ${dark}), rgba(5, 8, 14, ${dark})), url('/api/bg-image/main')`;
  } else {
    el.hidden = true;                      // 空串 = 无背景
  }
  // 拖动中的 input 事件不回设滑块自身（触屏拖拽中被程序改 value 会打断手势）
  if (resyncSlider) syncBgSlider(preset);
}

/* 同一根滑块，语义随背景类型切换（方案 A 定稿）：
 * 自定义图片背景 = 遮罩浓度 0-85%；光斑预设 = 光斑亮度 60-140%；无背景 = 禁用 */
function syncBgSlider(preset) {
  const slider = $("#bg-mask");
  const label = $("#lbl-bg-slider");
  const val = $("#bg-mask-value");
  const isBlob = !!(preset && preset.startsWith("blob:"));
  const isImage = preset === "custom";
  slider.disabled = !(isBlob || isImage);
  if (isBlob) {
    label.textContent = "光斑亮度";
    slider.min = 60; slider.max = 140; slider.step = 5;
    slider.value = appearanceState.brightness;
    val.textContent = appearanceState.brightness + "%";
  } else if (isImage) {
    label.textContent = "遮罩浓度";
    slider.min = 0; slider.max = 85; slider.step = 1;
    slider.value = appearanceState.mask;
    val.textContent = appearanceState.mask + "%";
  }
}
/* 前端压缩：长边 ≤1920，输出 JPEG dataURL（服务端只收 JPEG，见 upload-bg 校验） */
function compressImage(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      URL.revokeObjectURL(url);
      const long = Math.max(img.width, img.height);
      const scale = long > 1920 ? 1920 / long : 1;
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      resolve(canvas.toDataURL("image/jpeg", .85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("图片读取失败")); };
    img.src = url;
  });
}

/* 外观面板状态：预览先行，点「保存外观」才落服务端 */
const appearanceState = { color: "", bg: "blob:brand", mask: 35, brightness: 100, hasCustom: false, wired: false, loaded: false };

function renderThemeSwatches() {
  const box = $("#theme-swatches");
  box.innerHTML = THEME_PRESETS.map(c =>
    `<button type="button" class="sw${appearanceState.color === c || (!appearanceState.color && c === DEFAULT_ACCENT) ? " on" : ""}" data-color="${c}" style="background:${c}" aria-label="主题色 ${c}"></button>`
  ).join("") + `<button type="button" class="sw-custom${THEME_PRESETS.includes(appearanceState.color) || !appearanceState.color ? "" : " on"}" title="自定义主题色（在下方输入色值）" aria-label="自定义主题色">+</button>`;
  for (const b of box.querySelectorAll(".sw")) {
    b.onclick = () => {
      appearanceState.color = b.dataset.color;
      applyTheme(b.dataset.color);
      renderThemeSwatches();
    };
  }
  for (const b of box.querySelectorAll(".sw-custom")) {
    b.onclick = () => $("#theme-color-input").focus();
  }
}

/* 预设背景行：光斑变体缩略 + 配套主题色色点；末位自定义槽（有图显缩略图，无图显「自定义」字样，
 * 点击应用自定义背景，没传过则弹选图；「无背景」走「清除背景」按钮） */
function renderBgPresets() {
  const row = $("#bg-presets");
  const items = [
    ...Object.entries(BLOB_THEMES).map(([key, t]) => ({
      key, name: t.name, color: t.color, cls: "blob-thumb", dot: t.color || DEFAULT_ACCENT,
      style: t.vars,
    })),
    appearanceState.hasCustom
      ? { key: "custom", name: "自定义", color: "", cls: "custom-thumb", dot: "",
          style: `background-image:url('/api/bg-image/main')` }
      : { key: "custom", name: "自定义", color: "", cls: "preset-none", dot: "", style: "", text: "自定义" },
  ];
  row.innerHTML = items.map(it =>
    `<button type="button" class="preset-swatch${it.cls ? " " + it.cls : ""}${appearanceState.bg === it.key ? " on" : ""}" data-key="${it.key}" data-color="${it.color}" ${it.style ? `style="${it.style}"` : ""} title="${it.name}" aria-label="${it.name}">` +
    (it.dot ? `<span class="preset-dot" style="background:${it.dot}"></span>` : (it.text || "")) +
    `</button>`).join("");
  for (const b of row.querySelectorAll(".preset-swatch")) {
    b.onclick = () => {
      const key = b.dataset.key;
      if (key === "custom") {
        if (appearanceState.hasCustom) {
          appearanceState.bg = "custom";
          applyBgLayer(appearanceState.bg, appearanceState.mask, appearanceState.brightness);
          renderBgPresets();
        } else {
          $("#set-bg-file").click();   // 没传过图：直接弹选图
        }
        return;
      }
      appearanceState.bg = key;
      if (key.startsWith("blob:")) {
        // 光斑预设自动带配套主题色（原版=暖橙，即固定色值）
        appearanceState.color = b.dataset.color || "";
        applyTheme(appearanceState.color);
        $("#theme-color-input").value = appearanceState.color;
        renderThemeSwatches();
      }
      applyBgLayer(appearanceState.bg, appearanceState.mask, appearanceState.brightness);
      renderBgPresets();
    };
  }
}

function initAppearanceUI() {
  if (appearanceState.wired) return;
  appearanceState.wired = true;
  renderThemeSwatches();
  renderBgPresets();
  $("#theme-color-input").addEventListener("input", e => {
    const v = e.target.value.trim();
    if (/^#[0-9a-fA-F]{6}$/.test(v)) {
      appearanceState.color = v.toUpperCase();
      applyTheme(appearanceState.color);
      renderThemeSwatches();
    }
  });
  $("#btn-theme-reset").addEventListener("click", () => {
    appearanceState.color = "";
    applyTheme("");
    renderThemeSwatches();
    $("#theme-color-input").value = "";
  });
  $("#bg-mask").addEventListener("input", e => {
    if (appearanceState.bg.startsWith("blob:")) {
      appearanceState.brightness = +e.target.value;
    } else {
      appearanceState.mask = +e.target.value;
    }
    $("#bg-mask-value").textContent = e.target.value + "%";
    applyBgLayer(appearanceState.bg, appearanceState.mask, appearanceState.brightness, false);
  });
  $("#set-bg-file-btn").addEventListener("click", () => $("#set-bg-file").click());
  $("#set-bg-file").addEventListener("change", async e => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const data = await compressImage(f);
      await api("/api/appearance/upload-bg", { method: "POST",
        body: JSON.stringify({ scope: "main", data }) });
      appearanceState.bg = "custom";
      appearanceState.hasCustom = true;
      applyBgLayer(appearanceState.bg, appearanceState.mask, appearanceState.brightness);
      renderBgPresets();
    } catch (err) { showApply(err.message, true); }
    e.target.value = "";
  });
  $("#btn-bg-clear").addEventListener("click", () => {
    appearanceState.bg = "";
    applyBgLayer(appearanceState.bg, appearanceState.mask, appearanceState.brightness);
    renderBgPresets();
  });
  $("#appearance-save").addEventListener("click", async () => {
    const msg = $("#appearance-msg");
    try {
      await api("/api/appearance", { method: "PUT", body: JSON.stringify({
        theme_color: appearanceState.color,
        bg_preset: appearanceState.bg,
        bg_mask: appearanceState.mask,
        blob_brightness: appearanceState.brightness,
      })});
      msg.textContent = "已保存";
      msg.hidden = false;
      setTimeout(() => { msg.hidden = true; }, 2000);
    } catch (e) {
      msg.textContent = e.message;
      msg.hidden = false;
    }
  });
}

async function loadAppearance() {
  if (appearanceState.loaded) return;  // 会话内只拉一次，避免重进设置页冲掉未保存的预览
  try {
    const d = await api("/api/appearance");
    appearanceState.color = d.theme_color || "";
    appearanceState.bg = d.bg_preset || "blob";
    appearanceState.mask = Number.isNaN(parseInt(d.bg_mask, 10)) ? 35 : parseInt(d.bg_mask, 10);
    appearanceState.brightness = Number.isNaN(parseInt(d.blob_brightness, 10)) ? 100 : parseInt(d.blob_brightness, 10);
    appearanceState.hasCustom = !!d.has_custom_bg;
    appearanceState.loaded = true;
    applyTheme(appearanceState.color);
    applyBgLayer(appearanceState.bg, appearanceState.mask, appearanceState.brightness);
    initAppearanceUI();
    renderThemeSwatches();
  } catch (e) { /* 未登录时静默 */ }
}

/* ---- 面板密码 ---- */
$("#pwd-save").addEventListener("click", async () => {
  const msg = $("#pwd-msg");
  const oldP = $("#pwd-old").value;
  const newP = $("#pwd-new").value;
  if (newP.length < 8 || newP.length > 64) {
    msg.textContent = "新密码长度 8-64 位";
    msg.hidden = false;
    return;
  }
  if (newP !== $("#pwd-new2").value) {
    msg.textContent = "两次输入的新密码不一致";
    msg.hidden = false;
    return;
  }
  try {
    await api("/api/password", {
      method: "POST",
      body: JSON.stringify({ old_password: oldP, new_password: newP }),
    });
    msg.textContent = "已修改，请用新密码重新登录";
    msg.hidden = false;
    stopTimers();
    setTimeout(() => {
      msg.hidden = true;
      $("#pwd-old").value = $("#pwd-new").value = $("#pwd-new2").value = "";
      showLogin();
    }, 1200);
  } catch (e) {
    msg.textContent = e.message;
    msg.hidden = false;
  }
});

/* ---- 设置（frps 连接 / frpc 进程 / 生成配置） ---- */
async function fillSettings() {
  try {
    const s = await api("/api/settings");
    $("#set-server-addr").value = s.server_addr || "";
    $("#set-server-port").value = s.server_port || "";
    $("#set-local-ip").value = s.default_local_ip || "";
    $("#set-admin-port").value = s.admin_port || "";
    $("#set-admin-user").value = s.admin_user || "";
    const tok = $("#set-auth-token");
    tok.value = "";
    tok.placeholder = s.has_token ? "••••••••（已保存，留空保持）" : "frps auth.token";
    $("#set-admin-pass").value = "";
    $("#set-admin-pass").placeholder = s.admin_pass_set ? "（已保存，留空保持）" : "";
  } catch (e) { /* 静默 */ }
}

$("#set-save").addEventListener("click", async () => {
  const msg = $("#set-msg");
  try {
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({
        server_addr: $("#set-server-addr").value.trim(),
        server_port: $("#set-server-port").value.trim(),
        default_local_ip: $("#set-local-ip").value.trim(),
        admin_port: $("#set-admin-port").value.trim(),
        admin_user: $("#set-admin-user").value.trim(),
        auth_token: $("#set-auth-token").value.trim(),
        admin_pass_new: $("#set-admin-pass").value,
      }),
    });
    msg.textContent = "已保存";
    msg.hidden = false;
    setTimeout(() => { msg.hidden = true; }, 2500);
    await loadTunnels();
  } catch (e) {
    msg.textContent = e.message;
    msg.hidden = false;
  }
});

$("#frpc-start").addEventListener("click", async () => {
  const btn = $("#frpc-start");
  btn.disabled = true;
  try {
    const r = await api("/api/frpc/start", { method: "POST" });
    showApply(r.apply_msg || "frpc 已启动", false);
    await loadTunnels();
    fillAbout();
  } catch (e) {
    showApply(`启动失败：${e.message}`, true);
  } finally {
    btn.disabled = false;
  }
});

$("#frpc-stop").addEventListener("click", async () => {
  try {
    await api("/api/frpc/stop", { method: "POST" });
    showApply("frpc 已停止", false);
    await loadTunnels();
    fillAbout();
  } catch (e) {
    showApply(e.message, true);
  }
});

$("#cfg-view").addEventListener("click", async () => {
  try {
    const r = await api("/api/config-preview");
    $("#cfg-box").textContent = r.toml;
    $("#cfg-mask").hidden = false;
  } catch (e) {
    showApply(e.message, true);
  }
});
$("#cfg-copy").addEventListener("click", () => {
  copyText($("#cfg-box").textContent, null);
  $("#cfg-copy").textContent = "已复制";
  setTimeout(() => { $("#cfg-copy").textContent = "一键复制"; }, 2000);
});

/* ---- 关于块 ---- */
async function fillAbout() {
  try {
    const me = await api("/api/me");
    $("#app-version").textContent = "v" + me.version;
    $("#about-version").textContent = "v" + me.version;
    $("#frpc-binary").textContent = me.frpc_binary || "未就绪";
    const st = $("#frpc-state");
    st.hidden = false;
    st.textContent = me.frpc_running ? "运行中" : "未运行";
  } catch (e) { /* 关于块信息获取失败不阻塞界面 */ }
}

/* ---- 轮询与启动 ---- */
let pollTimer = null;
function stopTimers() {
  clearInterval(pollTimer);
  clearInterval(logTimer);
}
function onEnterApp() {
  stopTimers();
  loadTunnels();
  fillAbout();
  loadAppearance();
  pollTimer = setInterval(() => {
    if (document.visibilityState === "visible") {
      if (!$("#view-tunnels").hidden) loadTunnels();
      if (!$("#view-connections").hidden || !$("#view-settings").hidden) fillAbout();
    }
  }, 10000);
  setLogTimer();
}

(async () => {
  try {
    const me = await api("/api/me");
    if (me.logged_in) {
      showApp();
      onEnterApp();
    } else {
      showLogin();
    }
  } catch (e) {
    showLogin();
  }
})();
