// Shared helpers: DOM building, API calls, header, notifications.
"use strict";

// Theme: "auto" (follows the system), "light" or "dark". Remembered in this browser.
const THEMES = { auto: "monitor", light: "sun", dark: "moon" };

function currentTheme() {
  let t = null;
  try { t = localStorage.getItem("ms_theme"); } catch (e) { /* storage unavailable */ }
  return THEMES[t] ? t : "auto";
}

function applyTheme(theme) {
  if (theme === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", theme);
}

function setTheme(theme) {
  try { localStorage.setItem("ms_theme", theme); } catch (e) { /* ignore */ }
  applyTheme(theme);
}

applyTheme(currentTheme());

function h(tag, attrs, ...children) {
  const el = document.createElementNS(tag.startsWith("svg:") ? "http://www.w3.org/2000/svg" : "http://www.w3.org/1999/xhtml",
    tag.replace(/^svg:/, ""));
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "class") el.setAttribute("class", v);
    else if (k === "css") for (const [p, val] of Object.entries(v)) el.style.setProperty(p, val);
    else if (k === "value" && "value" in el) el.value = v;
    else if (k === "checked") el.checked = !!v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-Requested-With": "mother-station" },
  };
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  if (res.status === 401) { location.href = "/login"; throw new Error("authentication required"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function command(name, args) {
  try {
    const result = await api("/api/command", { name, args: args || {} });
    if (result.applied === false) toast(tr("mother.offline_action"), "warning");
    return result;
  } catch (e) {
    toast(tr("common.error", { message: e.message }), "error");
    throw e;
  }
}

// Notifications, stacked at the top right: "success" (green, default), "warning" (amber), "error" (red).
function toast(text, kind) {
  kind = kind === true ? "error" : (kind || "success");
  let box = document.getElementById("toasts");
  if (!box) box = h("div", { id: "toasts", role: "status", "aria-live": "polite" });
  // An open modal (dialog, drawer) is drawn above everything else in the page: the notices go inside it,
  // otherwise they would stay hidden behind it.
  const modal = [...document.querySelectorAll("dialog[open]")].pop();
  const parent = modal || document.body;
  if (box.parentNode !== parent) parent.append(box);
  const symbol = { success: "check", warning: "triangle-alert", error: "circle-x" }[kind];
  const item = h("div", { class: `toast ${kind}`, role: kind === "error" ? "alert" : null },
    icon(symbol, 18), h("span", {}, text),
    h("button", { type: "button", class: "toast-close", "aria-label": "OK", onclick: () => item.remove() }, icon("x", 16)));
  box.append(item);
  setTimeout(() => item.classList.add("leaving"), kind === "error" ? 8000 : 4500);
  setTimeout(() => item.remove(), kind === "error" ? 8400 : 4900);
}

// A button that opens a small menu below it. Closes on outside click or Escape.
function dropdown(id, label, buttonContent, items, extraClass) {
  const menu = h("div", { class: "menu" + (extraClass ? " " + extraClass : ""), role: "menu", id, hidden: true }, items);
  const toggle = h("button", { type: "button", class: "icon-button", "aria-haspopup": "menu", "aria-expanded": "false",
    "aria-controls": id, title: label, "aria-label": label }, buttonContent, icon("chevron-down", 14));
  const setOpen = (open) => {
    menu.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) {
      for (const other of document.querySelectorAll(".menu")) if (other !== menu) other.hidden = true;
      const first = menu.querySelector("[aria-checked=true], a, button");
      if (first) first.focus();
    }
  };
  toggle.addEventListener("click", (e) => { e.stopPropagation(); setOpen(menu.hidden); });
  document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target)) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.hidden) { setOpen(false); toggle.focus(); } });
  return { element: h("div", { class: "dropdown" }, toggle, menu), toggle, close: () => setOpen(false) };
}

// What the header needs to know about the station: is a Mother installed? (one Mother per station)
let stationMeta = null;
let headerActive = null;
async function loadStationMeta() {
  try { stationMeta = await api("/api/meta"); } catch (e) { return; }
  if (headerActive !== null) renderHeader(headerActive);
}

function renderHeader(active) {
  const header = document.querySelector("header.top");
  if (!header) return;
  const first = headerActive === null;
  headerActive = active;
  if (first) loadStationMeta();
  const links = [["/", "nav.dashboard"], ["/objects", "nav.objects"], ["/applications", "nav.applications"]];
  // "Set up a Mother" only while the station has none (or on that page)
  const setup = active === "/setup" || (stationMeta && !stationMeta.mother);
  const tools = [["/alerts", "nav.alerts"], ["/backup", "nav.backup"], ...(setup ? [["/setup", "nav.setup"]] : []),
                 ["/console", "nav.console"]];

  const theme = currentTheme();
  const themeMenu = dropdown("theme-menu", tr("theme.title"), icon(THEMES[theme]),
    Object.entries(THEMES).map(([name, symbol]) => h("button", { type: "button", role: "menuitemradio",
      "aria-checked": String(name === theme), onclick: () => { setTheme(name); renderHeader(active); } },
      icon(symbol, 18), tr("theme." + name))), "narrow");

  const adminMenu = dropdown("tools-menu", tr("nav.tools"), icon("settings"),
    tools.map(([href, key]) => h("a", { href, role: "menuitem", class: href === active ? "active" : null,
      "aria-current": href === active ? "page" : null }, tr(key))));
  if (tools.some(([href]) => href === active)) adminMenu.toggle.classList.add("active");

  // Notifications: a bell with the number of alerts not yet seen, and their list
  const notifList = h("div", { id: "notif-list" });
  const notifMenu = dropdown("notif-menu", tr("notif.title"), [icon("bell"), h("span", { class: "badge", id: "notif-badge", hidden: true })],
    [h("div", { class: "menu-title" }, tr("notif.title")), notifList,
     h("div", { class: "menu-foot" },
       h("button", { type: "button", id: "notif-ack-all", hidden: true, onclick: async () => {
         await command("ack_alert", { all: true }); refreshNotifications();
       } }, tr("alerts.ack_all")),
       h("a", { href: "/alerts" }, tr("notif.all") + " →"))], "notif-menu");
  notifMenu.toggle.id = "notif-toggle";
  notifMenu.toggle.querySelector(".icon-chevron-down").remove();

  header.replaceChildren(
    h("a", { class: "brand", href: "/" }, h("span", { class: "brand-dot", "aria-hidden": "true" }), "Mother station"),
    h("nav", {}, links.map(([href, key]) =>
      h("a", { href, class: href === active ? "active" : null, "aria-current": href === active ? "page" : null }, tr(key)))),
    h("div", { class: "tools" },
      h("button", { class: "ghost", type: "button", onclick: () => { setLanguage(LANG === "fr" ? "en" : "fr"); location.reload(); } },
        tr("nav.language")),
      notifMenu.element,
      themeMenu.element,
      adminMenu.element,
      h("button", { type: "button", class: "icon-button", title: tr("nav.logout"), "aria-label": tr("nav.logout"),
        onclick: async () => { await api("/api/logout", {}); location.href = "/login"; } }, icon("log-out"))));
}

function translateStatic() {
  document.documentElement.lang = LANG;
  for (const el of document.querySelectorAll("[data-i18n]")) el.textContent = tr(el.dataset.i18n);
}

function colorToHex(rgb) {
  const parts = String(rgb || "0,0,0").split(",").map(Number);
  return "#" + parts.map(x => Math.max(0, Math.min(255, x || 0)).toString(16).padStart(2, "0")).join("");
}

function hexToColor(hex) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  return m ? [m[1], m[2], m[3]].map(x => parseInt(x, 16)).join(",") : null;
}

// The Mother, with her configured eye and smile colours.
// look = {eyes: "R,G,B", mouth: null (original red smile) | "0,0,0" (off) | "R,G,B", night: bool}
// In night mode the colours stay visible but dimmed, with a moon.
function motherSvg(look, size) {
  look = look || {};
  const height = size || 170;
  const eyes = look.eyes && look.eyes !== "0,0,0" ? `rgb(${look.eyes})` : null;
  const mouthOff = look.mouth === "0,0,0";
  const smile = look.mouth && !mouthOff ? `rgb(${look.mouth})` : "rgb(230,40,40)";
  const face = h("svg:g", { class: "mother-face", opacity: look.night ? 0.45 : 1 },
    // eyes: a soft halo, then the eye with a thin outline so light colours stay visible
    eyes ? [56, 84].map(cx => h("svg:circle", { cx, cy: 50, r: 9, fill: eyes, opacity: 0.22 })) : null,
    [56, 84].map(cx => h("svg:circle", { cx, cy: 50, r: 5, fill: eyes || "#3a3833", stroke: "rgba(0,0,0,.25)", "stroke-width": 0.8 })),
    mouthOff
      ? h("svg:path", { d: "M62 64 Q70 71 78 64", fill: "none", stroke: "#cfc8ba", "stroke-width": 2, "stroke-dasharray": "2 3",
          "stroke-linecap": "round" })
      : [h("svg:path", { d: "M62 64 Q70 71 78 64", fill: "none", stroke: smile, "stroke-width": 8, "stroke-linecap": "round", opacity: 0.2 }),
         h("svg:path", { d: "M62 64 Q70 71 78 64", fill: "none", stroke: smile, "stroke-width": 3.2, "stroke-linecap": "round" })]);
  return h("svg:svg", { viewBox: "0 0 140 180", height, width: Math.round(height * 140 / 180),
      class: "mother-figure" + (look.night ? " night" : ""), role: "img", "aria-label": "Mother" },
    h("svg:ellipse", { cx: 70, cy: 172, rx: 46, ry: 6, fill: "rgba(0,0,0,.08)" }),
    h("svg:path", { class: "mother-body", d: "M70 6 C40 6 30 30 32 56 C34 76 24 90 22 118 C20 150 40 168 70 168 " +
      "C100 168 120 150 118 118 C116 90 106 76 108 56 C110 30 100 6 70 6 Z" }),
    h("svg:path", { class: "mother-belt", d: "M24 112 C50 120 90 120 116 112", fill: "none", "stroke-width": 2 }),
    face,
    look.night ? h("svg:path", { class: "mother-moon", d: "M118 14a11 11 0 1 0 11 15 8.5 8.5 0 0 1-11-15Z" }) : null);
}

// A Motion Cookie: a tall white capsule with a cap in the colour of its shell.
function cookieSvg(hex, label, size) {
  const height = size || 170;
  const id = "cookie-shine-" + String(hex).replace(/[^0-9a-z]/gi, "");
  return h("svg:svg", { viewBox: "0 0 100 180", height, width: Math.round(height * 100 / 180), class: "cookie-figure",
      role: "img", "aria-label": label || "Cookie" },
    h("svg:defs", {}, h("svg:linearGradient", { id, x1: 0, x2: 1 },
      h("svg:stop", { offset: 0, "stop-color": "#ffffff" }), h("svg:stop", { offset: 1, "stop-color": "#e9e5dc" }))),
    h("svg:ellipse", { cx: 50, cy: 172, rx: 30, ry: 5, fill: "rgba(0,0,0,.08)" }),
    h("svg:rect", { x: 18, y: 8, width: 64, height: 160, rx: 32, fill: `url(#${id})`, stroke: "#d8d2c5" }),
    h("svg:path", { d: "M18 46 V40 A32 32 0 0 1 82 40 V46 Z", fill: hex }),
    h("svg:rect", { x: 30, y: 58, width: 6, height: 90, rx: 3, fill: "rgba(255,255,255,.8)" }));
}

// A radio sensor (thermometer, weather station, energy meter heard by an RFXCOM receiver): a generic
// drawing, a box with a small screen and the object's colour on top.
function probeSvg(hex, label, size) {
  const height = size || 170;
  return h("svg:svg", { viewBox: "0 0 100 140", height, width: Math.round(height * 100 / 140), class: "cookie-figure",
      role: "img", "aria-label": label || "Sonde" },
    h("svg:ellipse", { cx: 50, cy: 133, rx: 36, ry: 5, fill: "rgba(0,0,0,.08)" }),
    h("svg:rect", { x: 12, y: 10, width: 76, height: 118, rx: 14, fill: "#f6f3ec", stroke: "#d8d2c5" }),
    h("svg:path", { d: "M12 30 V24 A14 14 0 0 1 26 10 H74 A14 14 0 0 1 88 24 V30 Z", fill: hex }),
    h("svg:rect", { x: 22, y: 42, width: 56, height: 40, rx: 5, fill: "#cfd8cf", stroke: "#b9c2b9" }),
    h("svg:path", { d: "M30 70 h10 M44 70 h10 M58 70 h10 M30 56 h22", stroke: "#56635a", "stroke-width": 4, "stroke-linecap": "round" }),
    h("svg:circle", { cx: 50, cy: 106, r: 6, fill: "#e4ded2" }));
}

function thingSvg(c, hex, size) {
  return c.probe ? probeSvg(hex, c.name, size) : cookieSvg(hex, c.name, size);
}

// What a radio sensor measured, in one line: "18,7 °C · 64 % · 994 hPa"
function measuresLine(v) {
  return [v.temperature != null ? `${formatNumber(v.temperature)} °C` : null, v.humidity != null ? `${v.humidity} %` : null,
    v.pressure != null ? `${v.pressure} hPa` : null, v.power != null ? `${v.power} W` : null].filter(Boolean).join(" · ");
}

// Which Apps suit an object: movement Apps need a Cookie, the measure-only Apps need a radio sensor
const PROBE_APPS = ["temperature", "fridge", "humidity", "barometer", "electricity"];
const PROBE_ONLY = ["humidity", "barometer", "electricity"];
// What a radio sensor measures, from its packet type ("RF54…": temperature, humidity and pressure)
const PROBE_MEASURES = { "50": ["temperature"], "51": ["humidity"], "52": ["temperature", "humidity"],
  "54": ["temperature", "humidity", "pressure"], "5A": ["power"], "5B": ["power"] };
const APP_NEEDS = { temperature: "temperature", fridge: "temperature", humidity: "humidity", barometer: "pressure", electricity: "power" };
function appFits(app, node) {
  node = String(node);
  if (!node.startsWith("RF")) return !PROBE_ONLY.includes(app);
  return PROBE_APPS.includes(app) && (PROBE_MEASURES[node.slice(2, 4)] || []).includes(APP_NEEDS[app]);
}

// --- Search for a Cookie ----------------------------------------------------------------------
// The station keeps only the Cookies added on purpose: the others (a neighbour's) are heard but
// ignored. Shaking a Cookie near the Mother brings it to the top of the list, then "Add".
function openCookieSearch(onAdded) {
  const dialog = h("dialog", { class: "wide", "aria-labelledby": "search-title" });
  const list = h("div", { class: "nearby-list", "aria-live": "polite" });
  let timer = null;
  const render = data => {
    const radio = data.rfxcom && data.rfxcom.connected;
    if (!data.mother_connected && !radio) { list.replaceChildren(h("p", { class: "help" }, tr("search.no_mother"))); return; }
    if (!data.cookies.length) { list.replaceChildren(h("p", { class: "help" }, tr("search.none"))); return; }
    list.replaceChildren(...data.cookies.map(c => h("div", { class: "nearby" + (c.just_moved ? " moved" : "") },
      h("span", { class: "drawing small" + (c.just_moved ? " wiggle" : "") },
        c.kind === "probe" ? probeSvg("#8f8a82", c.node, 44) : cookieSvg("#8f8a82", c.node, 44)),
      h("div", { class: "nearby-text" },
        c.kind === "probe" ? h("strong", {}, tr("search.probe", { model: c.model.split(",")[0] }), " ", h("span", { class: "mono help" }, c.node.slice(-4)))
          : h("strong", { class: "mono" }, c.node),
        c.kind === "probe" ? h("span", { class: "help" }, measuresLine(c.values) + " · " + tr("search.heard", { ago: formatAgo(c.last_heard) }))
        : h("span", { class: "help" }, c.just_moved ? "👋 " + tr("search.just_moved")
          : tr("search.heard", { ago: formatAgo(c.last_heard) }) + (c.signal ? ` · ${c.signal} dBm` : ""))),
      h("button", { type: "button", class: c.just_moved ? "primary" : "", onclick: async () => {
        try { await command("adopt_cookie", { node: c.node }); } catch (e) { return; }
        toast(tr("search.added", { node: c.node }));
        if (onAdded) onAdded();
        load();
      } }, tr("search.add")))));
  };
  const load = async () => { try { render(await api("/api/cookies/nearby")); } catch (e) { /* retried */ } };
  dialog.append(
    h("h2", { id: "search-title" }, tr("search.title")),
    h("p", {}, tr("search.help")),
    list,
    h("p", { class: "help" }, tr("search.others")),
    h("p", { class: "help" }, tr("search.probes_help")),
    h("div", { class: "buttons" }, h("button", { type: "button", onclick: () => dialog.close() }, tr("common.close"))));
  dialog.addEventListener("close", () => { clearInterval(timer); dialog.remove(); });
  document.body.append(dialog);
  dialog.showModal();
  load();
  timer = setInterval(load, 2000);
}

// --- Cookie settings ---------------------------------------------------------------------------

// How a Cookie was set up by Sen.se, as a small tag: object (each gesture live), activity (a summary every 5 min)
function modeTag(mode) {
  const m = ["object", "activity", "probe"].includes(mode) ? mode : "unknown";
  return h("span", { class: "pill mode-" + m, title: tr("mode." + m + ".help") }, tr("mode." + m));
}

function openCookieSettings(c, colors, apps, onSaved) {
  const form = { printed_name: c.printed_name, nickname: c.nickname, color: c.color, apps: [...(c.apps || [])], paused: c.paused };
  const dialog = h("dialog", { "aria-labelledby": "dlg-title" });
  const colorRow = h("div", { class: "swatches" });
  const paintColors = () => colorRow.replaceChildren(...Object.entries(colors).map(([name, hex]) =>
    h("button", { type: "button", class: "swatch", css: { background: hex }, title: tr("colors." + name),
      "aria-label": tr("colors." + name), "aria-pressed": String(form.color === name),
      onclick: () => { form.color = name; paintColors(); } })));
  paintColors();
  // Remove the Cookie from the station (a neighbour's, or one given away): two clicks
  let forgetArmed = false;
  const forgetButton = h("button", { type: "button", class: "danger", onclick: async () => {
    if (!forgetArmed) { forgetArmed = true; forgetButton.textContent = tr("cookie.forget_confirm"); return; }
    try { await command("forget_cookie", { node: c.node }); } catch (e) { return; }
    dialog.close();
    toast(tr("cookie.forgotten"));
    if (onSaved) onSaved();
  } }, tr("cookie.forget"));
  dialog.append(
    h("h2", { id: "dlg-title" }, `${tr("cookie.settings")} · ${c.node}`),
    h("p", { class: "row", css: { gap: ".5rem", "align-items": "center", margin: "0 0 .8rem" } },
      h("span", { class: "help", css: { margin: 0 } }, tr("mode.label")), modeTag(c.mode)),
    h("label", { for: "f-printed" }, tr("cookie.printed_name")),
    h("input", { id: "f-printed", type: "text", value: form.printed_name, maxlength: 40, oninput: e => { form.printed_name = e.target.value; } }),
    h("p", { class: "help" }, tr("cookie.printed_name.help")),
    h("label", { for: "f-nick" }, tr("cookie.nickname")),
    h("input", { id: "f-nick", type: "text", value: form.nickname, maxlength: 40, oninput: e => { form.nickname = e.target.value; } }),
    h("label", {}, tr("cookie.color")), colorRow,
    h("label", {}, tr("cookie.apps")),
    h("p", { class: "help" }, tr("cookie.apps_help")),
    h("div", { class: "app-checks" }, apps.filter(a => a !== "none" && (appFits(a, c.node) || form.apps.includes(a))).map(a => h("label", { class: "app-check" },
      h("input", { type: "checkbox", checked: form.apps.includes(a), onchange: e => {
        form.apps = e.target.checked ? [...form.apps, a] : form.apps.filter(x => x !== a);
      } }), tr("apps." + a)))),
    h("label", { class: "switch", css: { "margin-top": "1rem" } },
      h("input", { type: "checkbox", role: "switch", checked: form.paused, onchange: e => { form.paused = e.target.checked; } }),
      tr("cookie.pause")),
    h("div", { class: "buttons" },
      forgetButton,
      h("span", { class: "spacer" }),
      h("button", { type: "button", onclick: () => dialog.close() }, tr("cookie.cancel")),
      h("button", { type: "button", class: "primary", onclick: async () => {
        await command("set_cookie", { node: c.node, ...form });
        dialog.close();
        toast(tr("common.saved"));
        if (onSaved) onSaved();
      } }, tr("cookie.save"))));
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}

// Settings of the Mother, in a dialog: nickname, eyes, mouth, night mode.
function openMotherSettings(mother, look, onSaved, name) {
  const EYES = ["0,255,0", "0,120,255", "255,255,255", "255,140,0", "180,0,255", "255,0,60"];
  const initialName = name || (mother ? mother.nickname : "") || "";
  const form = { nickname: initialName, eyes: look.eyes, mouth: look.mouth, night: look.night };
  const dialog = h("dialog", { "aria-labelledby": "dlg-mother" });
  const eyeRow = h("div", { class: "swatches" });
  const paintEyes = () => eyeRow.replaceChildren(
    ...EYES.map(c => h("button", { type: "button", class: "swatch", css: { background: `rgb(${c})` }, "aria-label": c,
      "aria-pressed": String(form.eyes === c), onclick: () => { form.eyes = c; paintEyes(); } })),
    h("input", { type: "color", value: colorToHex(form.eyes), "aria-label": "RGB",
      onchange: e => { form.eyes = hexToColor(e.target.value); paintEyes(); } }));
  paintEyes();
  const mouthKind = form.mouth === null ? "original" : form.mouth === "0,0,0" ? "off" : "custom";
  // Remove the Mother from the station (to install another one): two clicks
  let forgetArmed = false;
  const forgetButton = h("button", { type: "button", class: "danger", onclick: async () => {
    if (!forgetArmed) { forgetArmed = true; forgetButton.textContent = tr("mother.forget_confirm"); return; }
    try { await command("forget_mother", { serial: mother.serial }); } catch (e) { return; }
    dialog.close();
    toast(tr("mother.forgotten"));
    loadStationMeta();
    if (onSaved) onSaved();
  } }, tr("mother.forget"));
  dialog.append(
    h("h2", { id: "dlg-mother" }, `${tr("cookie.settings")} · ${initialName || "Mother"}`),
    h("label", { for: "m-nick" }, tr("mother.nickname")),
    h("input", { id: "m-nick", type: "text", value: form.nickname, maxlength: 40, placeholder: tr("setup.custom.placeholder"),
      oninput: e => { form.nickname = e.target.value; } }),
    h("label", {}, tr("mother.eyes")), eyeRow,
    h("label", { for: "m-mouth" }, tr("mother.mouth")),
    h("select", { id: "m-mouth", onchange: e => {
        form.mouth = { original: null, off: "0,0,0", custom: look.mouth && look.mouth !== "0,0,0" ? look.mouth : "255,140,0" }[e.target.value];
      } },
      ["original", "off", "custom"].map(k => h("option", { value: k, selected: k === mouthKind ? "" : null }, tr("mother.mouth." + k)))),
    h("label", { class: "switch", css: { "margin-top": "1rem" } },
      h("input", { type: "checkbox", role: "switch", checked: form.night, onchange: e => { form.night = e.target.checked; } }),
      tr("mother.night")),
    h("div", { class: "buttons" },
      mother ? forgetButton : null,
      h("span", { class: "spacer" }),
      h("button", { type: "button", onclick: () => dialog.close() }, tr("cookie.cancel")),
      h("button", { type: "button", class: "primary", onclick: async () => {
        if (form.nickname.trim() !== initialName) {
          await command("set_mother_name", { serial: mother ? mother.serial : null, nickname: form.nickname.trim() });
        }
        if (form.eyes !== look.eyes) await command("set_eyes", { color: form.eyes });
        if (form.mouth !== look.mouth) await command("set_mouth", { color: form.mouth });
        if (form.night !== look.night) await command("set_night", { on: form.night });
        dialog.close();
        toast(tr("common.saved"));
        if (onSaved) onSaved();
      } }, tr("cookie.save"))));
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}

// Browser notifications: every open page checks for new alerts meant for the browser.
// The last alert shown is remembered, so several tabs do not repeat it.
// --- Sounds in the browser (from the station's sound library) ------------------------------------

let browserAudio = null;
function playInBrowser(sound, quiet) {
  if (!sound) return;
  try { if (browserAudio) browserAudio.pause(); } catch (e) { /* ignore */ }
  browserAudio = new Audio(`/library/sound/${encodeURIComponent(sound)}.wav`);
  browserAudio.play().catch(() => { if (!quiet) toast(tr("sounds.unavailable"), "warning"); });
}

function alertSoundOn() {
  try { return localStorage.getItem("ms_alert_sound") !== "off"; } catch (e) { return true; }
}

// A sound choice with a button to listen to it here, in the browser.
function soundPicker(sounds, current, onChange, label) {
  const select = h("select", { "aria-label": label || tr("sounds.sound"), onchange: e => onChange(e.target.value) },
    h("option", { value: "" }, tr("sounds.none")),
    sounds.map(s => h("option", { value: s, selected: s === current ? "" : null }, s)));
  select.value = current || "";
  return h("span", { class: "sound-picker" }, select,
    h("button", { type: "button", class: "ghost small", title: tr("sounds.listen"), "aria-label": tr("sounds.listen"),
      onclick: () => playInBrowser(select.value) }, icon("headphones", 16)));
}

// New alerts for the browser: a system notification when allowed (https or localhost), otherwise a
// message in the page, and the alert's sound.
async function checkBrowserAlerts() {
  let after = 0;
  try { after = Number(localStorage.getItem("ms_alerts_after")) || 0; } catch (e) { /* ignore */ }
  let data;
  try { data = await api(`/api/alerts/feed?after=${after || Date.now() / 1000 - 60}`); } catch (e) { return; }
  let last = after;
  const system = "Notification" in window && Notification.permission === "granted";
  let sound = "";
  for (const a of data.alerts) {
    if (a.started <= after) continue;
    if (system) new Notification("Mother station", { body: alertTitle(a), tag: `alert-${a.id}`, icon: "/static/icon.svg" });
    else toast(alertTitle(a), a.severity === "alert" ? "error" : a.severity === "warning" ? "warning" : "success");
    sound = sound || a.sound;
    last = Math.max(last, a.started);
  }
  if (sound && alertSoundOn()) playInBrowser(sound, true);
  try { localStorage.setItem("ms_alerts_after", String(Math.max(last, data.now - 60))); } catch (e) { /* ignore */ }
}
if (document.querySelector("header.top")) {
  setTimeout(checkBrowserAlerts, 2000);
  setInterval(checkBrowserAlerts, 15000);
}

// --- Notifications: bell, tab title and tab icon --------------------------------------------------

let notifications = { count: 0, alerts: [] };
let faviconImage = null;

async function refreshNotifications() {
  try { notifications = await api("/api/alerts/unread"); } catch (e) { return; }
  const n = notifications.count;
  const badge = document.getElementById("notif-badge");
  if (badge) {
    badge.hidden = n === 0;
    badge.textContent = n > 9 ? "9+" : String(n);
    const toggle = document.getElementById("notif-toggle");
    const label = n ? `${tr("notif.title")} (${n})` : tr("notif.title");
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
  }
  renderNotificationList();
  // the number in the tab title: "(3) Tableau de bord · Mother station"
  document.title = (n ? `(${n}) ` : "") + document.title.replace(/^\(\d+\+?\) /, "");
  drawFaviconBadge(n);
  // the badge of the app icon, when the site is installed as an app (Chrome, Edge, Safari)
  try {
    if (n && navigator.setAppBadge) navigator.setAppBadge(n);
    else if (navigator.clearAppBadge) navigator.clearAppBadge();
  } catch (e) { /* not available */ }
}

function renderNotificationList() {
  const list = document.getElementById("notif-list");
  if (!list) return;
  const ackAll = document.getElementById("notif-ack-all");
  if (ackAll) ackAll.hidden = notifications.count < 2;
  if (!notifications.alerts.length) {
    list.replaceChildren(h("p", { class: "menu-empty" }, "✓ " + tr("alerts.none")));
    return;
  }
  const symbol = { alert: "circle-x", warning: "triangle-alert", info: "bell" };
  list.replaceChildren(...notifications.alerts.map(a => h("div", { class: `notif-item sev-${a.severity}` },
    icon(symbol[a.severity] || "bell", 16),
    h("div", { class: "notif-text" }, h("div", {}, alertTitle(a)), h("small", {}, formatAgo(a.started))),
    h("button", { type: "button", class: "ghost small", title: tr("alerts.ack"), "aria-label": tr("alerts.ack"),
      onclick: async (e) => {
        e.stopPropagation();
        await command("ack_alert", { id: a.id });
        refreshNotifications();
        if (typeof refresh === "function") refresh();
      } }, icon("check", 16)))));
}

// The tab icon (the Mother) with a red bubble holding the number
function drawFaviconBadge(n) {
  const link = document.querySelector("link[rel=icon]");
  if (!link) return;
  if (!n) { link.href = "/static/icon.svg"; link.type = "image/svg+xml"; return; }
  const paint = () => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 64;
    const g = canvas.getContext("2d");
    g.drawImage(faviconImage, 0, 0, 64, 64);
    g.fillStyle = "#d4372b";
    g.beginPath(); g.arc(44, 20, 19, 0, 2 * Math.PI); g.fill();
    g.lineWidth = 3; g.strokeStyle = "#ffffff"; g.stroke();
    g.fillStyle = "#ffffff";
    g.font = "bold 26px system-ui, sans-serif";
    g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(n > 9 ? "9+" : String(n), 44, 21);
    link.type = "image/png";
    link.href = canvas.toDataURL("image/png");
  };
  if (faviconImage && faviconImage.complete) { paint(); return; }
  faviconImage = new Image();
  faviconImage.onload = paint;
  faviconImage.src = "/static/icon.svg";
}

if (document.querySelector("header.top")) {
  setTimeout(refreshNotifications, 300);
  setInterval(refreshNotifications, 15000);
}

// --- Applications ------------------------------------------------------------------------------

const APP_ICONS = { temperature: "thermometer", fridge: "refrigerator", door: "door-open", medication: "pill",
  plant: "sprout", coffee: "coffee", activity: "activity", intrusion: "siren", presence: "key-round", object: "package",
  sleep: "moon", walk: "footprints", humidity: "droplets", barometer: "gauge", electricity: "zap" };

// The sheet of an application (Applications page): what it does, what it needs, where to put the
// Cookie, tips and limits, the Cookies it is installed on, and installing it on another Cookie.
// Settings an App asks for (chosen at install, changed in its settings): [name, step, unit key, shown at install]
const APP_PARAMS = {
  coffee: [["water_cups", 1, "inst.coffee.cups_unit", true], ["bean_cups", 1, "inst.coffee.cups_unit", true]],
  walk: [["goal", 500, "inst.walk.goal_unit", true], ["factor", 0.05, "inst.walk.factor_unit", false], ["step_m", 0.01, "inst.walk.step_unit", false]],
  barometer: [["altitude", 1, "inst.barometer.altitude_unit", true], ["floor", 1, "inst.barometer.floor_unit", true]],
};

function paramFields(appId, values, onlyInstall) {
  const fields = (APP_PARAMS[appId] || []).filter(p => !onlyInstall || p[3]).map(([name, step, unit]) => {
    const id = `param-${appId}-${name}`;
    return h("div", { class: "param-field" },
      h("label", { for: id }, tr(`inst.${appId}.${name}`)),
      h("div", { class: "param-input" },
        h("input", { id, type: "number", step, min: 0, value: values[name], inputmode: "decimal",
          oninput: e => { const v = parseFloat(e.target.value); if (!Number.isNaN(v)) values[name] = v; } }),
        h("span", { class: "help" }, tr(unit))),
      h("p", { class: "help" }, tr(`inst.${appId}.${name}_help`)));
  });
  return appId === "barometer" ? [townFinder(values), ...fields] : fields;
}

// Barometer: the home's altitude from its town, looked up at Open-Meteo (geocoding, free, no key) by the
// browser when asked. Only the typed name leaves; the station itself needs no Internet.
function townFinder(values) {
  const town = h("input", { id: "param-barometer-city", type: "text", maxlength: 80, value: values.city || "",
    placeholder: tr("inst.barometer.city_placeholder"), autocomplete: "address-level2" });
  const results = h("div", { class: "town-results" });
  const pick = place => {
    values.city = [place.name, place.admin2 || place.admin1, place.country_code].filter(Boolean).join(", ");
    values.altitude = Math.round(place.elevation);
    town.value = values.city;
    const field = document.getElementById("param-barometer-altitude");
    if (field) field.value = values.altitude;
    results.replaceChildren(h("p", { class: "help" }, tr("inst.barometer.found", { m: values.altitude })));
  };
  const search = async () => {
    const name = town.value.trim();
    if (name.length < 2) return;
    results.replaceChildren(h("p", { class: "help" }, "…"));
    let data;
    try {
      const r = await fetch(`https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(name)}` +
        `&count=6&language=${LANG === "fr" ? "fr" : "en"}&format=json`);
      data = await r.json();
    } catch (e) { results.replaceChildren(h("p", { class: "help" }, tr("inst.barometer.offline"))); return; }
    const places = (data.results || []).filter(x => typeof x.elevation === "number");
    if (!places.length) { results.replaceChildren(h("p", { class: "help" }, tr("inst.barometer.none"))); return; }
    if (places.length === 1) { pick(places[0]); return; }
    results.replaceChildren(...places.map(x => h("button", { type: "button", class: "ghost small", onclick: () => pick(x) },
      `${x.name} (${[x.admin2 || x.admin1, x.country].filter(Boolean).join(", ")}) · ${Math.round(x.elevation)} m`)));
  };
  town.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); search(); } });
  town.addEventListener("input", () => { values.city = town.value; });
  return h("div", { class: "param-field town-finder" },
    h("label", { for: "param-barometer-city" }, tr("inst.barometer.city")),
    h("div", { class: "param-input" }, town, h("button", { type: "button", onclick: search }, tr("inst.barometer.find"))),
    results,
    h("p", { class: "help" }, tr("inst.barometer.city_help")));
}

async function openAppSettings(appId, onSaved) {
  let data;
  try { data = await api("/api/apps"); } catch (e) { toast(e.message, "error"); return; }
  const app = data.apps.find(a => a.id === appId) || { id: appId, installed: false, cookies: [], installations: [], rules: [] };
  const dialog = h("dialog", { class: "wide app-sheet", "aria-labelledby": "app-title" });
  const section = (key, text) => h("div", { class: "sheet-part" }, h("h4", {}, tr(key)), h("p", {}, text));
  const colorOf = node => { const c = data.cookies.find(x => x.node === node); return data.colors[c && c.color] || "#8f8a82"; };
  const installed = app.installations.length ? h("ul", { class: "inst-list" }, app.installations.map(i =>
    h("li", {},
      h("span", { class: "cookie-dot big", css: { background: colorOf(i.node) } }),
      h("span", {}, h("strong", {}, i.name), i.title ? ` · ${i.cookie_name}` : "", i.paused ? ` · ${tr("card.paused")}` : ""),
      h("span", { class: "spacer" }),
      h("button", { type: "button", class: "ghost small", onclick: () => {
        dialog.close(); openInstallationSettings(i.id, onSaved);
      } }, icon("settings", 15), tr("inst.settings_short"))))) : h("p", { class: "help" }, tr("applications.not_yet"));
  // install on another Cookie: each application only once per Cookie
  const fitting = data.cookies.filter(c => appFits(app.id, c.node));
  const free = fitting.filter(c => !c.apps.includes(app.id));
  const select = h("select", { id: "inst-cookie", "aria-label": tr("inst.cookie") },
    fitting.map(c => h("option", { value: c.node, disabled: c.apps.includes(app.id) ? "" : null },
      c.name + (c.printed_name && c.printed_name !== c.name ? ` · ${c.printed_name}` : "") +
      (c.apps.includes(app.id) ? ` (${tr("inst.already")})` : ""))));
  if (free.length) select.value = free[0].node;
  const title = h("input", { id: "inst-title", type: "text", maxlength: 40, placeholder: tr("inst.title_placeholder") });
  const params = { coffee: { water_cups: 10, bean_cups: 15 }, walk: { goal: 10000, factor: 0.5, step_m: 0.73 },
    barometer: { altitude: 0, floor: 0, city: "" } }[app.id] || {};
  const installer = !fitting.length ? h("p", { class: "help" }, tr(PROBE_ONLY.includes(app.id) ? "applications.none_probe" : "applications.none_known"))
    : !free.length ? h("p", { class: "help" }, tr("applications.all_taken"))
    : h("div", { class: "inst-add" },
        h("div", {}, h("label", { for: "inst-cookie" }, tr("inst.cookie")), select),
        h("div", {}, h("label", { for: "inst-title" }, tr("inst.title")), title),
        h("button", { type: "button", class: "primary", onclick: async () => {
          try {
            const r = await command("add_installation", { app: app.id, node: select.value, title: title.value,
              ...(APP_PARAMS[app.id] ? { params } : {}) });
            dialog.close();
            toast(tr("applications.installed_on", { name: r.installation.title || select.selectedOptions[0].textContent }));
            if (onSaved) onSaved();
            openInstallationSettings(r.installation.id, onSaved);
          } catch (e) { toast(e.message, "error"); }
        } }, tr("applications.install")),
        APP_PARAMS[app.id] ? h("div", { class: "param-fields inst-params" }, paramFields(app.id, params, true)) : null);
  dialog.append(...[
    h("div", { class: "sheet-head" },
      h("span", { class: "app-icon big" }, icon(APP_ICONS[app.id] || "layout-grid", 34)),
      h("div", {}, h("h2", { id: "app-title" }, tr("apps." + app.id)), h("p", { class: "help" }, tr(`app.${app.id}.tagline`)))),
    h("div", { class: "sheet-grid" },
      section("applications.what", tr(`app.${app.id}.what`)),
      section("applications.needs", tr(`app.${app.id}.needs`)),
      section("applications.attach", tr(`app.${app.id}.attach`)),
      section("applications.tips", tr(`app.${app.id}.tips`)),
      h("div", { class: "sheet-part limits" }, h("h4", {}, icon("triangle-alert", 16), tr("applications.limits")),
        h("p", {}, tr(`app.${app.id}.limits`)))),
    h("h4", { class: "choose-title" }, tr("applications.installed_on_title")), installed,
    h("h4", { class: "choose-title" }, tr("applications.install_on")), installer,
    h("div", { class: "buttons" }, h("button", { type: "button", onclick: () => dialog.close() }, tr("common.close")))]);
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}

// The editor of one alert rule: on/off, its sentence with thresholds, its destinations. Changes go
// into `draft` ({enabled, params, channels}), saved by the caller.
function ruleEditor(rule, draft) {
  const template = trRaw(`rule.${rule.id}.when`);
  const parts = [];
  let last = 0;
  template.replace(/\{(\w+)\}/g, (m, key, index) => {
    parts.push(template.slice(last, index));
    last = index + m.length;
    const value = rule.params[key];
    if (typeof value === "boolean") return m;
    if (key === "place") {     // where the person comes back to: home, office, or a place they name
      const name = h("input", { type: "text", class: "param place-name", maxlength: 40, value: rule.params.place_name || "",
        placeholder: tr("place.other_placeholder"), "aria-label": tr("place.other_placeholder"), hidden: value !== "other" ? "" : null,
        disabled: !rule.available, oninput: e => { draft.params = { ...(draft.params || {}), place_name: e.target.value }; } });
      parts.push(h("select", { class: "param", "aria-label": tr("place.label"), disabled: !rule.available,
        onchange: e => { draft.params = { ...(draft.params || {}), place: e.target.value }; name.hidden = e.target.value !== "other"; if (!name.hidden) name.focus(); } },
        ["home", "office", "other"].map(p => h("option", { value: p, selected: p === value ? "" : null }, tr("place." + p)))), name);
      return m;
    }
    const isTime = typeof value === "string";
    parts.push(h("input", { type: isTime ? "time" : "number", class: "param", value, step: isTime ? 60 : key === "volts" ? 0.1 : 1, min: 0,
      disabled: !rule.available, "aria-label": key,
      onchange: e => { draft.params = { ...(draft.params || {}), [key]: isTime ? e.target.value : Number(e.target.value) }; } }));
    return m;
  });
  parts.push(template.slice(last));
  const extras = Object.entries(rule.params).filter(([, v]) => typeof v === "boolean").map(([key, v]) =>
    h("label", { class: "inline-check" }, h("input", { type: "checkbox", checked: v,
      onchange: e => { draft.params = { ...(draft.params || {}), [key]: e.target.checked }; } }), tr(`rule.param.${key}`)));
  const channels = ["mother", "dashboard", "browser", "phone"].filter(c => c !== "mother" || rule.mother);
  const sounds = ruleEditor.sounds || [];
  return h("div", { class: "inst-rule" + (rule.available ? "" : " unavailable") },
    h("label", { class: "switch" },
      h("input", { type: "checkbox", role: "switch", checked: rule.enabled, disabled: !rule.available,
        onchange: e => { draft.enabled = e.target.checked; } }),
      h("span", { class: `sev-dot sev-${rule.severity}`, title: tr(`alerts.severity.${rule.severity}`) }),
      h("strong", {}, tr(`rule.${rule.id}.name`))),
    h("div", { class: "rule-when" }, parts, extras),
    rule.available ? h("div", { class: "inst-channels" },
      h("span", { class: "help" }, tr("inst.notify_on")),
      channels.map(c => h("label", { class: "inline-check" },
        h("input", { type: "checkbox", checked: rule.channels[c],
          onchange: e => { draft.channels = { ...(draft.channels || {}), [c]: e.target.checked }; } }),
        tr(`alerts.channel.${c}`)))) : h("p", { class: "help" }, tr("rule.unavailable")),
    rule.available && sounds.length ? h("div", { class: "inst-channels" },
      h("span", { class: "help" }, tr("sounds.sound") + " :"),
      soundPicker(sounds, rule.sound, v => { draft.sound = v; }),
      h("span", { class: "help" }, tr(rule.mother ? "sounds.where_mother" : "sounds.where_browser"))) : null);
}

// Settings of one installation (one application on one Cookie, one dashboard tile): its title,
// its Cookie, its own alerts, pause, delete.
async function openInstallationSettings(id, onSaved) {
  let data;
  try { data = await api(`/api/installation?id=${encodeURIComponent(id)}`); } catch (e) { toast(e.message, "error"); return; }
  const inst = data.installation;
  const form = { title: inst.title, node: inst.node, paused: inst.paused };
  const params = inst.params ? { ...inst.params } : null;
  const drafts = {};
  const dialog = h("dialog", { class: "wide app-sheet", "aria-labelledby": "inst-dlg-title" });
  const cookieSelect = h("select", { id: "inst-node", onchange: e => { form.node = e.target.value; } },
    data.cookies.filter(c => c.node === inst.node || appFits(inst.app, c.node)).map(c => {
      const taken = c.node !== inst.node && c.apps.includes(inst.app);
      return h("option", { value: c.node, disabled: taken ? "" : null, selected: c.node === inst.node ? "" : null },
        c.name + (taken ? ` (${tr("inst.already")})` : ""));
    }));
  cookieSelect.value = inst.node;
  ruleEditor.sounds = data.sounds || [];
  const rules = data.rules.length ? data.rules.map(r => ruleEditor(r, drafts[r.id] = {}))
    : [h("p", { class: "help" }, tr("inst.no_alerts"))];
  let confirmDelete = false;
  const del = h("button", { type: "button", class: "danger", onclick: async () => {
    if (!confirmDelete) { confirmDelete = true; del.textContent = tr("inst.delete_confirm"); return; }
    await command("delete_installation", { id: inst.id });
    dialog.close(); toast(tr("inst.deleted")); if (onSaved) onSaved();
  } }, tr("inst.delete"));
  dialog.append(
    h("div", { class: "sheet-head" },
      h("span", { class: "app-icon big" }, icon(APP_ICONS[inst.app] || "layout-grid", 34)),
      h("div", {},
        h("h2", { id: "inst-dlg-title" }, tr("applications.settings_of", { name: inst.name })),
        h("p", { class: "help" }, tr("apps." + inst.app), " · ", h("a", { href: "/applications#" + inst.app }, tr("applications.full_sheet") + " →")))),
    h("div", { class: "two-fields" },
      h("div", {},
        h("label", { for: "inst-title-f" }, tr("inst.title")),
        h("input", { id: "inst-title-f", type: "text", value: form.title, maxlength: 40, placeholder: inst.cookie_name,
          oninput: e => { form.title = e.target.value; } }),
        h("p", { class: "help" }, tr("inst.title_help", { name: inst.cookie_name }))),
      h("div", {}, h("label", { for: "inst-node" }, tr("inst.cookie")), cookieSelect)),
    params ? h("div", { class: "param-fields" }, paramFields(inst.app, params, false)) : "",
    h("h4", { class: "choose-title" }, tr("inst.alerts")),
    h("div", { class: "inst-rules" }, rules),
    h("label", { class: "switch", css: { "margin-top": "1rem" } },
      h("input", { type: "checkbox", role: "switch", checked: form.paused, onchange: e => { form.paused = e.target.checked; } }),
      tr("inst.pause")),
    h("div", { class: "buttons" },
      del,
      h("span", { class: "spacer" }),
      h("button", { type: "button", onclick: () => dialog.close() }, tr("cookie.cancel")),
      h("button", { type: "button", class: "primary", onclick: async () => {
        const alerts = Object.fromEntries(Object.entries(drafts).filter(([, d]) => Object.keys(d).length));
        try {
          await command("update_installation", { id: inst.id, title: form.title, node: form.node, paused: form.paused,
            ...(params ? { params } : {}), ...(Object.keys(alerts).length ? { alerts } : {}) });
        } catch (e) { toast(e.message, "error"); return; }
        dialog.close(); toast(tr("common.saved")); if (onSaved) onSaved();
      } }, tr("cookie.save"))));
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}
