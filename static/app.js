/* Cuniculus 前端逻辑（M0 骨架）：登录流、视图切换、关于块信息填充。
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

function showLogin() {
  $("#view-login").hidden = false;
  $("#view-app").hidden = true;
  $("#login-password").value = "";
}

function showApp() {
  $("#view-login").hidden = true;
  $("#view-app").hidden = false;
}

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

/* ---- 登录 ---- */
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
    fillAbout();
  } catch (e) {
    errEl.textContent = e.status === 429 ? e.message : "密码错误，请重试";
    errEl.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

/* ---- 退出登录 ---- */
$("#logout-btn").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST" }); } catch (e) { /* 忽略 */ }
  showLogin();
});

/* ---- 视图切换 ---- */
$("#topnav").addEventListener("click", (ev) => {
  const btn = ev.target.closest(".nav-btn");
  if (!btn) return;
  for (const b of document.querySelectorAll(".nav-btn")) {
    b.classList.toggle("on", b === btn);
  }
  for (const sec of document.querySelectorAll(".panel-view")) {
    sec.hidden = sec.id !== "view-" + btn.dataset.view;
  }
  if (btn.dataset.view === "settings") fillAbout();
});

/* ---- 启动检查 ---- */
(async () => {
  try {
    const me = await api("/api/me");
    if (me.logged_in) {
      showApp();
      fillAbout();
    } else {
      showLogin();
    }
  } catch (e) {
    showLogin();
  }
})();
