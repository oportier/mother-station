// Dashboard: the Mother (look, sounds, alarms) and one tile per installation (an application on a Cookie).
"use strict";

const EYE_PRESETS = ["0,255,0", "0,120,255", "255,255,255", "255,140,0", "180,0,255", "255,0,60"];
const MOUTH_PRESETS = ["255,0,0", "255,140,0", "0,120,255", "0,255,0", "255,255,255"];
let state = null;
let alarmsDraft = null;     // alarms being edited (kept while the page refreshes)
let dragTile = null;        // tile currently being dragged
let dragInitialOrder = [];  // installation ids before the drag started

renderHeader("/");
document.title = tr("nav.dashboard") + " · Mother station";
const main = document.getElementById("main");
// The Mother's settings (look, sounds, alarms) open in a drawer on the right, over the dashboard.
const drawer = h("dialog", { class: "drawer", "aria-labelledby": "drawer-title" });
document.body.append(drawer);
drawer.addEventListener("click", e => { if (e.target === drawer) drawer.close(); });   // click on the backdrop
drawer.addEventListener("close", () => { alarmsDraft = null; });                      // unsaved alarm edits are dropped

async function refresh() {
  try {
    state = await api("/api/status");
    render();
  } catch (e) { /* keep the last view; a toast would repeat every few seconds */ }
}

function render() {
  const el = document.activeElement;
  const typing = el && el.closest("#mother-section") &&
    (["SELECT", "TEXTAREA"].includes(el.tagName) || (el.tagName === "INPUT" && el.type !== "checkbox"));
  if (dragTile) return;                                         // don't redraw while dragging a tile
  if (el && el.classList.contains("tile-title-input")) return;   // a tile title is being edited
  if (typing) {
    renderCookies();   // don't rebuild the controls while the user types in them
    return;
  }
  main.replaceChildren(...[renderAlertBanner(), renderMotherStrip(), renderCookiesSection()].filter(Boolean));
  renderCookies();
  if (drawer.open) fillDrawer();
}

// Active alerts, at the top of the dashboard, until they end or are marked as seen.
function renderAlertBanner() {
  if (!state.alerts || !state.alerts.length) return null;
  // the most serious first, three at most
  const order = { alert: 0, warning: 1, info: 2 };
  const shown = [...state.alerts].sort((a, b) => order[a.severity] - order[b.severity] || b.started - a.started).slice(0, 3);
  const more = state.alerts.length - shown.length;
  return h("section", { class: "alert-banner", "aria-label": tr("alerts.current") },
    shown.map(a => h("div", { class: `alert-row sev-${a.severity}` },
      icon(a.severity === "alert" ? "circle-x" : a.severity === "warning" ? "triangle-alert" : "bell", 18),
      h("div", { class: "alert-text" }, h("div", {}, alertTitle(a)), h("small", {}, formatAgo(a.started))),
      h("button", { type: "button", class: "ghost small", onclick: async () => {
        await command("ack_alert", { id: a.id }); refresh();
      } }, tr("alerts.ack")))),
    h("a", { href: "/alerts", class: "back-link small-link" }, more > 0 ? tr("alerts.more", { count: more }) : tr("alerts.title") + " →"));
}

// --- The Mother --------------------------------------------------------------------------------

// Connected, disconnected, or starting: downloading her sounds after a library update (she cannot play then).
function motherPill(m) {
  if (m.connected && m.starting) {
    return h("span", { class: "pill busy", title: tr("mother.starting_help") },
      tr("mother.starting", { done: m.starting.done, total: m.starting.total }));
  }
  return h("span", { class: "pill" + (m.connected ? " on" : "") }, tr(m.connected ? "mother.connected" : "mother.disconnected"));
}

// On the dashboard: a one-line summary of the Mother; her settings open in the drawer.
function renderMotherStrip() {
  const m = state.mother;
  const look = m.look;
  const next = nextAlarm(m.alarms || []);
  return h("section", {},
    h("div", { class: "section-head" },
      h("h2", {}, m.name || tr("mother.title")),
      motherPill(m),
      m.ringing ? h("span", { class: "ringing" }, "⏰ " + tr("alarms.ringing")) : null),
    h("button", { type: "button", class: "panel mother-strip", "aria-haspopup": "dialog", onclick: openDrawer },
      h("span", { class: "mother-strip-face" }, motherSvg(look, 56)),
      h("span", { class: "mother-strip-facts" },
        h("span", {}, look.night ? "🌙 " + tr("mother.night") : tr("mother.awake")),
        h("span", {}, `${tr("mother.volume")} ${look.volume} %`),
        h("span", {}, next ? tr("alarms.next", { day: next.dayName, time: next.time }) : tr("alarms.none_active"))),
      h("span", { class: "mother-strip-open" }, icon("settings", 18), tr("mother.settings_open"))));
}

// The next enabled alarm from now ({day: 0 = Monday, time}), or null.
function nextAlarm(alarms) {
  const now = new Date();
  const today = (now.getDay() + 6) % 7;
  const minutes = now.getHours() * 60 + now.getMinutes();
  let best = null;
  for (const a of alarms) {
    if (!a.enabled || !a.time) continue;
    const [hh, mm] = a.time.split(":").map(Number);
    for (const d of a.days || []) {
      let wait = ((d - today + 7) % 7) * 1440 + hh * 60 + mm - minutes;
      if (wait <= 0) wait += 7 * 1440;
      if (!best || wait < best.wait) best = { wait, day: d, time: a.time };
    }
  }
  if (best) {
    const when = new Date(now.getTime() + best.wait * 60000);
    best.dayName = best.wait < 1440 - minutes ? tr("alarms.today")
      : when.toLocaleDateString(LANG === "fr" ? "fr-FR" : "en-GB", { weekday: "long" });
  }
  return best;
}

function openDrawer() {
  fillDrawer();
  drawer.showModal();
  mySounds().load();
}

function fillDrawer() {
  const m = state.mother;
  drawer.replaceChildren(
    h("div", { class: "drawer-head" },
      h("h2", { id: "drawer-title" }, m.name || tr("mother.title")),
      motherPill(m),
      h("button", { type: "button", class: "ghost drawer-close", "aria-label": tr("common.close"), title: tr("common.close"),
        onclick: () => drawer.close() }, icon("x", 20))),
    renderMother());
}

function renderMother() {
  const m = state.mother;
  const look = m.look;
  const mother = m.mothers[0];
  return h("section", { id: "mother-section" },
    h("div", { class: "mother-panel" },
      h("div", { class: "mother-side" },
        motherSvg(look, 140),
        mother ? h("div", { class: "meta" },
          h("div", {}, mother.serial),
          h("div", {}, `${tr("mother.firmware")} ${mother.firmware || "?"}`)) : h("p", { class: "help" }, tr("mother.never"))),
      h("div", {},
        control(tr("mother.eyes"), colorPicker(EYE_PRESETS, look.eyes, c => command("set_eyes", { color: c }).then(refresh))),
        control(tr("mother.mouth"), mouthPicker(look.mouth)),
        control(tr("mother.night"), h("label", { class: "switch" },
          h("input", { type: "checkbox", role: "switch", checked: look.night,
            onchange: e => command("set_night", { on: e.target.checked }).then(refresh) }),
          h("span", { class: "help" }, tr("mother.night.help")))),
        control(`${tr("mother.volume")}`, volumeSlider(look.volume))),
      // full-width bands below the Mother: her sounds and messages, then the alarms
      h("div", { class: "drawer-band" },
        h("h3", { class: "band-title" }, tr("mother.sounds")),
        soundPlayer(m.sounds, m.connected, m.starting),
        mySounds()),
      h("div", { class: "drawer-band" }, renderAlarms(m))));
}

function control(label, content) {
  return h("div", { class: "control" }, h("div", { class: "label" }, label), content);
}

function colorPicker(presets, current, onPick) {
  return h("div", { class: "swatches" },
    presets.map(c => h("button", { type: "button", class: "swatch", css: { background: `rgb(${c})` }, title: c,
      "aria-label": c, "aria-pressed": String(c === current), onclick: () => onPick(c) })),
    h("input", { type: "color", value: colorToHex(current), "aria-label": "RGB",
      onchange: e => onPick(hexToColor(e.target.value)) }));
}

function mouthPicker(mouth) {
  const kind = mouth === null ? "original" : mouth === "0,0,0" ? "off" : "custom";
  const select = h("select", { onchange: e => {
      const v = e.target.value;
      if (v === "original") command("set_mouth", { color: null }).then(refresh);
      else if (v === "off") command("set_mouth", { color: "0,0,0" }).then(refresh);
      else command("set_mouth", { color: MOUTH_PRESETS[1] }).then(refresh);
    } },
    ["original", "off", "custom"].map(k => h("option", { value: k, selected: k === kind ? "" : null }, tr("mother.mouth." + k))));
  select.value = kind;
  return h("div", {},
    select,
    kind === "custom" ? h("div", { class: "swatches", css: { "margin-top": ".5rem" } },
      colorPicker(MOUTH_PRESETS, mouth, c => command("set_mouth", { color: c }).then(refresh))) : null);
}

function volumeSlider(volume) {
  const value = h("span", {}, `${volume} %`);
  return h("div", { class: "row" },
    h("input", { type: "range", min: 0, max: 100, step: 5, value: volume, "aria-label": tr("mother.volume"),
      oninput: e => { value.textContent = `${e.target.value} %`; },
      onchange: e => command("set_volume", { level: Number(e.target.value) }).then(refresh) }),
    value);
}

function soundPlayer(sounds, connected, starting) {
  const select = h("select", { "aria-label": tr("mother.sounds") }, sounds.map(s => h("option", { value: s }, s)));
  // without the Mother (disconnected, or starting: downloading her sounds) nothing can be played on her
  const off = connected === false || Boolean(starting);
  return h("div", {},
    h("div", { class: "row" }, select,
      h("button", { type: "button", title: tr("sounds.listen"), "aria-label": tr("sounds.listen"),
        onclick: () => playInBrowser(select.value) }, icon("headphones", 16)),
      h("button", { type: "button", disabled: off, onclick: () => command("play_sound", { sound: select.value }) }, "▶ " + tr("mother.play")),
      h("button", { type: "button", disabled: off, onclick: () => command("stop").then(refresh) }, "■ " + tr("mother.stop"))),
    off ? h("p", { class: "help warning-text" }, tr(starting ? "mother.play_starting" : "mother.play_offline")) : null);
}

// --- Alarms ------------------------------------------------------------------------------------

function renderAlarms(m) {
  if (alarmsDraft === null) alarmsDraft = JSON.parse(JSON.stringify(m.alarms));
  const list = h("div", {});
  if (!alarmsDraft.length) list.append(h("p", { class: "help" }, tr("alarms.none")));
  alarmsDraft.forEach((a, i) => list.append(alarmRow(a, i, m.sounds)));
  return h("div", {},
    h("h3", { class: "band-title" }, tr("alarms.title")),
    list,
    h("div", { class: "row", css: { "margin-top": ".8rem" } },
      h("button", { type: "button", onclick: () => {
        const defaultVol = state.mother?.look?.volume ?? 30;
        alarmsDraft.push({ label: "", enabled: true, time: "07:30", days: [0, 1, 2, 3, 4], sound: "wakeup", volume: defaultVol });
        rerenderMother();
      } }, "+ " + tr("alarms.add")),
      h("button", { type: "button", class: "primary", onclick: saveAlarms }, tr("alarms.save"))));
}

function alarmRow(a, i, sounds) {
  const days = tr("days.short");
  const vol = a.volume != null && Number.isFinite(Number(a.volume)) ? Number(a.volume) : (state.mother?.look?.volume ?? 30);
  const volText = h("span", {}, `${vol} %`);
  return h("div", { class: "alarm" },
    h("label", { class: "switch" }, h("input", { type: "checkbox", role: "switch", checked: a.enabled, "aria-label": "on/off",
      onchange: e => { a.enabled = e.target.checked; } })),
    h("input", { type: "time", value: a.time, required: true, "aria-label": "time", onchange: e => { a.time = e.target.value; } }),
    h("input", { type: "text", value: a.label, placeholder: tr("alarms.label"), maxlength: 40, "aria-label": tr("alarms.label"),
      oninput: e => { a.label = e.target.value; } }),
    h("div", { class: "row" },
      h("button", { type: "button", class: "ghost", title: tr("alarms.test"), "aria-label": tr("alarms.test"),
        disabled: !state.mother.connected || Boolean(state.mother.starting),
        onclick: () => command("test_alarm", { sound: a.sound, volume: a.volume != null ? Number(a.volume) : vol }).then(refresh) }, "▶"),
      h("button", { type: "button", class: "ghost danger", title: tr("alarms.delete"), "aria-label": tr("alarms.delete"),
        onclick: () => { alarmsDraft.splice(i, 1); rerenderMother(); } }, "✕")),
    h("div", { class: "days" },
      days.map((d, n) => h("button", { type: "button", class: "day", "aria-pressed": String(a.days.includes(n)),
        onclick: e => {
          a.days = a.days.includes(n) ? a.days.filter(x => x !== n) : [...a.days, n].sort();
          e.target.setAttribute("aria-pressed", String(a.days.includes(n)));
        } }, d)),
      h("select", { "aria-label": "preset", onchange: e => {
          a.days = { all: [0, 1, 2, 3, 4, 5, 6], week: [0, 1, 2, 3, 4], weekend: [5, 6] }[e.target.value] || a.days;
          rerenderMother();
        } },
        h("option", { value: "" }, "…"),
        h("option", { value: "all" }, tr("alarms.every_day")),
        h("option", { value: "week" }, tr("alarms.weekdays")),
        h("option", { value: "weekend" }, tr("alarms.weekend"))),
      h("select", { "aria-label": tr("mother.sounds"), onchange: e => { a.sound = e.target.value; } },
        sounds.map(s => h("option", { value: s, selected: s === a.sound ? "" : null }, s))),
      h("button", { type: "button", class: "ghost", title: tr("sounds.listen"), "aria-label": tr("sounds.listen"),
        onclick: () => playInBrowser(a.sound) }, icon("headphones", 16)),
      h("label", { class: "alarm-volume" },
        h("span", {}, tr("mother.volume")),
        h("input", { type: "range", min: 0, max: 100, step: 5, value: vol, "aria-label": tr("mother.volume"),
          oninput: e => { a.volume = Number(e.target.value); volText.textContent = `${a.volume} %`; } }),
        volText)));
}

async function saveAlarms() {
  const result = await command("set_alarms", { alarms: alarmsDraft });
  alarmsDraft = result.alarms;
  toast(tr("alarms.saved"));
  refresh();
}

function rerenderMother() {
  const old = document.getElementById("mother-section");
  if (old) old.replaceWith(renderMother());
}


// --- Applications: one tile per installed application -------------------------------------------

const SEVERITY = ["alert", "warning", "info", "ok", "waiting", "neutral", "paused"];

function renderCookiesSection() {
  const box = h("div", { id: "cookies", class: "cookies" });
  box.addEventListener("dragover", onTileDragOver);
  box.addEventListener("drop", onTileDrop);
  return h("section", {},
    h("div", { class: "section-head" },
      h("h2", {}, tr("dash.apps_title")),
      h("a", { href: "/applications", class: "small-link" }, "+ " + tr("dash.add_app"))),
    box);
}

function tileOrderIds(box) {
  return [...box.querySelectorAll(".use-tile[data-inst-id]")].map(el => Number(el.dataset.instId));
}

function onTileDragStart(e) {
  if (e.target.closest("input, textarea, select, button, a")) {
    e.preventDefault();
    return;
  }
  const tile = e.currentTarget;
  const box = tile.parentElement;
  if (!box) return;
  dragTile = tile;
  dragInitialOrder = tileOrderIds(box);
  tile.classList.add("dragging");
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", tile.dataset.instId || "");
}

function onTileDragOver(e) {
  if (!dragTile) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "move";
  const box = e.currentTarget;
  const target = e.target.closest(".use-tile[data-inst-id]");
  if (!target || target === dragTile || target.parentElement !== box) return;
  const tiles = [...box.querySelectorAll(".use-tile[data-inst-id]")];
  const from = tiles.indexOf(dragTile);
  const to = tiles.indexOf(target);
  if (from < 0 || to < 0) return;
  if (from < to) target.after(dragTile);
  else target.before(dragTile);
}

function onTileDrop(e) {
  if (!dragTile) return;
  e.preventDefault();
}

async function onTileDragEnd() {
  const tile = dragTile;
  if (!tile) return;
  const box = tile.parentElement;
  const before = dragInitialOrder;
  dragTile = null;
  dragInitialOrder = [];
  tile.classList.remove("dragging");
  if (!box) return;
  const after = tileOrderIds(box);
  const changed = after.length === before.length && after.some((id, idx) => id !== before[idx]);
  if (!changed) return;
  if (state && Array.isArray(state.installations)) {
    const byId = new Map(state.installations.map(i => [i.id, i]));
    state.installations = after.map(id => byId.get(id)).filter(Boolean);
  }
  try {
    await command("reorder_installations", { ids: after });
    toast(tr("dash.order_saved"));
  } catch (err) {
    refresh();
  }
}

function gripIcon() {
  const dots = [[9, 5], [9, 12], [9, 19], [15, 5], [15, 12], [15, 19]];
  return h("svg:svg", { viewBox: "0 0 24 24", width: 15, height: 15, "aria-hidden": "true", class: "icon icon-grip",
    fill: "currentColor", stroke: "none" }, dots.map(([cx, cy]) => h("svg:circle", { cx, cy, r: 1.6 })));
}

function renderCookies() {
  const box = document.getElementById("cookies");
  if (!box) return;
  // one tile per installation: one application on one Cookie, with its own title and settings
  const installs = state.installations || [];
  const canDrag = installs.length > 1;
  const tiles = installs.map(inst => {
    const c = state.cookies.find(x => x.node === inst.node);
    const use = c && c.uses.find(u => u.installation === inst.id);
    return c && use ? useTile(c, use, inst, canDrag) : null;
  }).filter(Boolean);
  const free = state.cookies.filter(c => !c.apps.length);
  if (free.length) tiles.push(freeCookiesTile(free));
  if (!tiles.length) {
    box.replaceChildren(h("p", { class: "empty" }, state.cookies.length ? tr("dash.no_apps") : tr("cookies.none"),
      state.cookies.length ? [" ", h("a", { href: "/applications" }, tr("dash.add_app") + " →")] : null));
    return;
  }
  box.replaceChildren(...tiles);
}

// The status of one installation, in its Cookie's colour.
function useTile(c, u, inst, canDrag) {
  const appId = inst.app;
  const hex = state.colors[c.color] || "#8f8a82";
  const lowBattery = (c.battery_v && c.battery_v < 2.6) || c.battery_low;
  const settings = tr("applications.settings_of", { name: inst.name });
  const tile = h("article", {
      class: `panel card use-tile status-${u.status}`,
      css: { "--cookie": hex },
      "data-inst-id": String(inst.id),
      draggable: canDrag ? "true" : null
    },
    h("div", { class: "top" },
      h("div", { class: "tile-head" },
        canDrag ? h("span", { class: "drag-handle", title: tr("dash.drag_tile"), "aria-hidden": "true" },
          gripIcon()) : null,
        h("span", { class: "app-icon small" }, icon(APP_ICONS[appId] || "layout-grid", 18)),
        h("div", { class: "tile-titles" },
          tileTitle(c, inst),
          h("div", { class: "app" }, tr("apps." + appId) + (inst.title ? ` · ${c.name}` : "")))),
      h("div", { class: "actions" },
        h("button", { type: "button", class: "ghost", title: tr("cookie.history"), "aria-label": tr("cookie.history"),
          onclick: () => openHistory(c, appId, inst) }, icon("activity", 17)),
        h("button", { type: "button", class: "ghost", title: settings, "aria-label": settings,
          onclick: () => openInstallationSettings(inst.id, refresh) }, icon("settings", 18)))),
    h("div", { class: `use status-${u.status}` },
      appId === "barometer" && u.forecast ? weatherBlock(u.forecast) : null,
      h("div", { class: "title" }, trMessage(u.title)),
      u.details.map(d => h("p", { class: "detail" }, trMessage(d))),
      appId === "walk" && u.title.params ? goalMeter(u) : null,
      appId === "coffee" ? h("div", { class: "tile-actions" },
        [["water", "coffee.refill_water"], ["beans", "coffee.refill_beans"]].map(([what, key]) =>
          h("button", { type: "button", class: "ghost small", onclick: async () => {
            try { await command("coffee_refill", { id: inst.id, what }); } catch (e) { return; }
            toast(tr("coffee.refilled_" + what)); refresh();
          } }, tr(key)))) : null),
    (appId === "temperature" || appId === "fridge") && c.chart.length > 1 ? sparkline(c.chart, c.chart_from, c.chart_to, state.outages) : null,
    appId === "humidity" && (c.chart_humidity || []).length > 1 ? sparkline(c.chart_humidity, c.chart_from, c.chart_to, state.outages) : null,
    appId === "barometer" && (c.chart_pressure || []).length > 1 ? sparkline(c.chart_pressure, c.chart_from, c.chart_to, state.outages) : null,
    !c.online || lowBattery ? h("p", { class: "row-warn" },
      !c.online ? `○ ${tr("cookie.offline")} · ${tr("cookie.last_seen")} ${formatAgo(c.last_seen)}` : null,
      lowBattery ? `${!c.online ? " · " : ""}${tr("cookie.battery")} ${c.battery_low ? tr("probe.battery_low") : formatNumber(c.battery_v) + " V"}` : null) : null);
  if (canDrag) {
    tile.addEventListener("dragstart", onTileDragStart);
    tile.addEventListener("dragend", onTileDragEnd);
  }
  return tile;
}

// The tile's title: its own, else the Cookie's name. A click turns it into a text field
// (Enter or leaving the field saves, Escape cancels, an empty title goes back to the Cookie's name).
function tileTitle(c, inst) {
  const shown = inst.title || c.name;
  const title = h("button", { type: "button", class: "name tile-title", title: tr("dash.rename"), "aria-label": tr("dash.rename") + " : " + shown },
    h("span", {}, shown), icon("pencil", 13),
    c.just_moved ? h("span", { class: "moving-badge" }, tr("cookie.moving")) : null);
  title.addEventListener("click", () => {
    let done = false;
    const tile = title.closest(".use-tile");
    const wasDraggable = tile && tile.getAttribute("draggable");
    if (wasDraggable) tile.setAttribute("draggable", "false");
    const input = h("input", { type: "text", class: "tile-title-input", value: shown, maxlength: 40,
      placeholder: c.name, "aria-label": tr("dash.rename") });
    const finish = async (save) => {
      if (done) return;
      done = true;
      if (wasDraggable) tile.setAttribute("draggable", wasDraggable);
      input.blur();   // lets the dashboard refresh again
      const value = input.value.trim();
      if (save && value !== shown) {
        try {
          await command("update_installation", { id: inst.id, title: value === c.name ? "" : value });
          toast(tr("common.saved"));
        } catch (e) { toast(e.message, "error"); }
      }
      refresh();
    };
    input.addEventListener("keydown", e => {
      if (e.key === "Enter") finish(true);
      if (e.key === "Escape") finish(false);
    });
    input.addEventListener("blur", () => finish(true));
    title.replaceWith(input);
    input.focus();
    input.select();
  });
  return title;
}

// Cookies that no application uses yet.
function freeCookiesTile(cookies) {
  return h("article", { class: "panel card use-tile free-tile status-neutral" },
    h("div", { class: "top" },
      h("div", { class: "tile-head" },
        h("span", { class: "app-icon small" }, icon("package", 18)),
        h("div", { class: "name" }, tr("dash.free_cookies")))),
    h("p", { class: "detail" }, tr("dash.free_help")),
    cookies.map(c => h("div", { class: "row-cookie" },
      h("span", { class: "cookie-dot", css: { background: state.colors[c.color] || "#8f8a82" } }),
      h("span", {}, c.name),
      h("span", { class: "spacer" }),
      h("span", { class: "help" }, c.online ? tr("cookie.online") : tr("cookie.offline")))),
    h("a", { href: "/applications", class: "small-link" }, tr("dash.choose_app") + " →"));
}

// A temperature path over a time axis; the line breaks where data is missing for more than `gap` seconds
// (a Mother that was off or disconnected), instead of joining the two ends.
function timePath(points, x, y, gap) {
  let d = "", prev = null;
  for (const [t, v] of points) {
    d += `${prev !== null && t - prev <= gap ? " L" : " M"}${x(t).toFixed(1)} ${y(v).toFixed(1)}`;
    prev = t;
  }
  return d.trim();
}

// Periods when the station could not hear the Cookies live (station stopped, or no Mother): greyed out,
// as data may be missing there (the Mother keeps only a short backlog, and never the presence signals).
function outageRects(outages, t0, t1, x, top, height) {
  return (outages || []).filter(([s, e]) => e > t0 && s < t1).map(([s, e, reason]) => {
    const a = x(Math.max(s, t0)), b = x(Math.min(e, t1));
    return h("svg:rect", { class: "outage", x: a.toFixed(1), y: top, width: Math.max(1, b - a).toFixed(1), height },
      h("svg:title", {}, tr(reason === "station" ? "outage.station" : "outage.mother",
        { from: formatWhen(s), to: formatWhen(e) })));
  });
}

function formatWhen(t) {
  return new Date(t * 1000).toLocaleString(LANG === "fr" ? "fr-FR" : "en-GB",
    { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

// The tile's chart: the last 24 hours on a real time axis (same as the history).
// Barometer: the forecast pictogram, the sea-level pressure and its trend arrow
const WEATHER_ICONS = { sunny: "sun", partly: "cloud-sun", cloudy: "cloud", rain: "cloud-rain", storm: "cloud-lightning" };
function weatherBlock(f) {
  const arrow = f.learning ? "" : { rising: " ↗", falling: " ↘", steady: " →" }[f.state];
  return h("div", { class: "weather weather-" + f.weather },
    h("span", { class: "weather-icon", title: tr("weather." + f.weather) }, icon(WEATHER_ICONS[f.weather], 44)),
    h("div", {},
      h("strong", {}, `${f.sea_level} hPa${arrow}`),
      h("span", { class: "help" }, tr("weather." + f.weather) +
        (f.sensor ? ` · ${tr("barometer.sensor_says", { what: tr("weather." + f.sensor).toLowerCase() })}` : ""))));
}

function sparkline(points, t0, t1, outages) {
  const w = 260, hgt = 42, values = points.map(p => p[1]);
  t0 = t0 || points[0][0]; t1 = t1 || points[points.length - 1][0];
  let lo = Math.min(...values), hi = Math.max(...values);
  if (hi - lo < 1) { lo -= .5; hi += .5; }
  const x = t => ((t - t0) / (t1 - t0 || 1)) * w;
  const y = v => hgt - 3 - ((v - lo) / (hi - lo)) * (hgt - 6);
  const line = timePath(points, x, y, 1800);
  return h("svg:svg", { class: "spark", viewBox: `0 0 ${w} ${hgt}`, preserveAspectRatio: "none", "aria-hidden": "true" },
    ...outageRects(outages, t0, t1, x, 0, hgt),
    h("svg:path", { class: "line", d: line }));
}

// --- Cookie settings (shared dialog in common.js) ------------------------------------------------

function openSettings(c) {
  openCookieSettings(c, state.colors, state.apps, refresh);
}

// --- History -----------------------------------------------------------------------------------

// Today's steps against the goal (the first detail carries the percentage)
function goalMeter(u) {
  const percent = (u.details[0] && u.details[0].params && u.details[0].params.percent) || 0;
  return h("div", { class: "goal-meter", role: "meter", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.min(100, percent) },
    h("span", { css: { width: Math.min(100, percent) + "%" } }));
}

function openHistory(c, appId, inst) {
  const dialog = h("dialog", { class: "wide", "aria-label": tr("history.title", { name: c.name }) });
  const body = h("div", {});
  const tabs = h("div", { class: "tabs" });
  // a door opens on its 7-day dial (openings and presence at home), a walk on its week; 0 = that view
  const special = { door: "history.dial", walk: "history.walk_week" }[appId];
  const choices = (special ? [[0, special]] : []).concat([[24, "history.24h"], [168, "history.7d"], [720, "history.30d"]]);
  const load = async (hours) => {
    tabs.replaceChildren(...choices.map(([hrs, key]) =>
      h("button", { type: "button", "aria-pressed": String(hrs === hours), onclick: () => load(hrs) }, tr(key))));
    if (hours === 0 && appId === "door") {
      body.replaceChildren(doorWeek(await api(`/api/door-week?node=${encodeURIComponent(c.node)}`)));
      return;
    }
    if (hours === 0 && appId === "walk") {
      const show = async offset => body.replaceChildren(walkWeek(await api(`/api/walk-week?id=${inst.id}&offset=${offset}`), show));
      await show(0);
      return;
    }
    const data = await api(`/api/history?node=${encodeURIComponent(c.node)}&hours=${hours}`);
    body.replaceChildren(historyChart(data, hours, appId));
  };
  dialog.append(h("h2", {}, tr("history.title", { name: c.name })), tabs, body,
    h("div", { class: "buttons" }, h("button", { type: "button", onclick: () => dialog.close() }, "OK")));
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  load(choices[0][0]);
}

// A door over 7 days: one ring per day (today outside), 24 h around the dial with midnight at the top.
// Green arcs: someone home (Presence Apps); dots: openings, in red when nobody was home.
function doorWeek(data) {
  const S = 470, C = S / 2, r0 = 70, step = 19, rings = data.days.length;
  const day = t => data.days.findIndex(d => t >= d);              // 0 = today
  const angle = (t, d) => ((t - data.days[d]) / 86400) * 2 * Math.PI - Math.PI / 2;
  const at = (r, a) => [C + r * Math.cos(a), C + r * Math.sin(a)];
  const radius = d => r0 + (rings - 1 - d) * step;
  const parts = [];
  for (let d = 0; d < rings; d++) parts.push(h("svg:circle", { class: "ring", cx: C, cy: C, r: radius(d) }));
  for (let hr = 0; hr < 24; hr += 3) {
    const a = (hr / 24) * 2 * Math.PI - Math.PI / 2;
    const [x1, y1] = at(r0 - 12, a), [x2, y2] = at(radius(0) + 12, a), [tx, ty] = at(radius(0) + 26, a);
    parts.push(h("svg:line", { class: "axis", x1, y1, x2, y2 }),
      h("svg:text", { x: tx, y: ty + 4, "text-anchor": "middle" }, `${hr} h`));
  }
  // presence: each period cut at midnight, one arc per day
  for (const [a, b] of data.home) {
    for (let d = 0; d < rings; d++) {
      const from = Math.max(a, data.days[d]), to = Math.min(b, data.days[d] + 86400, data.now);
      if (to - from < 60) continue;
      const r = radius(d), [x1, y1] = at(r, angle(from, d)), [x2, y2] = at(r, angle(to, d));
      const large = to - from > 43200 ? 1 : 0;
      parts.push(to - from >= 86399 ? h("svg:circle", { class: "home", cx: C, cy: C, r })
        : h("svg:path", { class: "home", d: `M${x1.toFixed(1)} ${y1.toFixed(1)}A${r} ${r} 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}` }));
    }
  }
  for (const o of data.openings) {
    const d = day(o.at);
    if (d < 0) continue;
    const [x, y] = at(radius(d), angle(o.at, d));
    parts.push(h("svg:circle", { class: o.away ? "opening away" : "opening", cx: x.toFixed(1), cy: y.toFixed(1), r: o.away ? 6 : 4 },
      h("svg:title", {}, `${formatDay(o.at)} ${formatClock(o.at)}${o.away ? " · " + tr("week.away") : ""}`)));
  }
  parts.push(h("svg:text", { x: C, y: C + 4, "text-anchor": "middle" }, tr("week.midnight")));
  const away = data.openings.filter(o => o.away).length;
  const legend = h("ul", { class: "week-legend" },
    data.presence ? h("li", {}, h("span", { class: "swatch home" }), tr("week.home")) : null,
    h("li", {}, h("span", { class: "swatch opening" }), tr("week.opening")),
    data.presence ? h("li", {}, h("span", { class: "swatch away" }), tr("week.away")) : null,
    h("li", { class: "muted" }, tr("week.outer")));
  const rows = [...data.openings].reverse().map(o => h("tr", {},
    h("td", {}, formatDay(o.at)), h("td", {}, formatClock(o.at)), h("td", {}, o.away ? tr("week.away") : "")));
  return h("div", { class: "week" },
    h("div", { class: "week-main" },
      h("svg:svg", { class: "chart dial", viewBox: `0 0 ${S} ${S}`, role: "img", "aria-label": tr("week.count", { count: data.openings.length, away }) }, parts),
      h("div", {}, legend,
        h("p", {}, tr("week.count", { count: data.openings.length, away })),
        data.presence ? null : h("p", { class: "help" }, tr("week.no_presence")))),
    rows.length ? h("details", {}, h("summary", {}, tr("week.table")),
      h("table", { class: "list" }, h("tbody", {}, rows))) : null);
}

// A week of walking: steps per day against the goal (dashed line), green when reached; totals below.
function walkWeek(data, show) {
  const W = 760, H = 280, L = 56, R = 14, T = 16, B = 40, plotH = H - T - B;
  const days = 7, slot = (W - L - R) / days, bar = Math.min(34, slot * 0.55);
  const top = Math.max(data.goal * 1.15, ...data.days.map(d => d.steps)) || 1;
  const y = v => T + plotH - (v / top) * plotH;
  const step = [1000, 2000, 2500, 5000, 10000, 20000].find(s => top / s <= 6) || 50000;
  const parts = [];
  for (let v = 0; v <= top; v += step) {
    parts.push(h("svg:line", { class: "axis", x1: L, y1: y(v), x2: W - R, y2: y(v), "stroke-dasharray": v ? "2 4" : null }),
      h("svg:text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, formatNumber(v)));
  }
  for (let i = 0; i < days; i++) {
    const day = data.from + i * 86400 + 3600, x = L + i * slot + slot / 2;
    parts.push(h("svg:text", { x, y: H - B + 18, "text-anchor": "middle" },
      new Date(day * 1000).toLocaleDateString(LANG === "fr" ? "fr-FR" : "en-GB", { weekday: "short", day: "numeric" })));
    const d = data.days[i];
    if (!d) continue;
    const reached = d.steps >= data.goal, height = Math.max(d.steps ? 2 : 0, T + plotH - y(d.steps));
    parts.push(h("svg:rect", { class: reached ? "bar reached" : "bar", x: x - bar / 2, y: T + plotH - height, width: bar, height, rx: 4 },
      h("svg:title", {}, `${formatDay(d.day + 3600)} · ${tr("walk.bar", { steps: formatNumber(d.steps), km: formatNumber(d.km), minutes: d.minutes })}`)));
  }
  parts.push(h("svg:line", { class: "goal", x1: L, y1: y(data.goal), x2: W - R, y2: y(data.goal) }),
    h("svg:text", { class: "goal-label", x: W - R, y: y(data.goal) - 6, "text-anchor": "end" }, tr("walk.goal_line", { goal: formatNumber(data.goal) })));
  const end = data.from + 6 * 86400 + 3600;
  const range = `${formatDay(data.from + 3600)} – ${formatDay(end)}`;
  const tile = (label, value) => h("div", { class: "stat" }, h("div", { class: "help" }, tr(label)), h("div", { class: "value" }, value));
  const t = data.total;
  return h("div", { class: "walk-week" },
    h("div", { class: "week-nav" },
      h("button", { type: "button", class: "ghost", "aria-label": tr("walk.previous"), onclick: () => show(data.offset + 1) }, icon("chevron-left", 18)),
      h("strong", {}, range),
      h("button", { type: "button", class: "ghost", "aria-label": tr("walk.next"), disabled: data.offset ? null : "",
        onclick: () => show(data.offset - 1) }, icon("chevron-right", 18))),
    h("svg:svg", { class: "chart walk", viewBox: `0 0 ${W} ${H}`, role: "img",
      "aria-label": tr("walk.summary", { steps: formatNumber(t.steps), reached: t.reached, days: data.days.length }) }, parts),
    h("div", { class: "stats" },
      tile("walk.steps", formatNumber(t.steps)),
      tile("walk.km", `${formatNumber(t.km)} km`),
      tile("walk.active", `${Math.floor(t.minutes / 60)} h ${String(t.minutes % 60).padStart(2, "0")}`),
      tile("walk.reached_days", `${t.reached} / ${data.days.length}`)),
    h("p", { class: "help" }, tr("walk.calibration", { factor: formatNumber(data.params.factor), step: formatNumber(data.params.step_m) })));
}

function formatDay(ts) {
  return new Date(ts * 1000).toLocaleDateString(LANG === "fr" ? "fr-FR" : "en-GB", { weekday: "short", day: "numeric", month: "short" });
}

// The measure an App follows: temperature by default; humidity, pressure or power for the radio sensor Apps
const HISTORY_SERIES = { humidity: ["humidity", "history.humidity"], barometer: ["pressure", "history.pressure"],
  electricity: ["power", "history.power"] };

function historyChart(data, hours, appId) {
  const now = Date.now() / 1000, t0 = now - hours * 3600;
  const [field, labelKey] = HISTORY_SERIES[appId] || ["temperature", "history.temperature"];
  const temps = data[field] || [], moves = data.moves;
  const probe = String(data.node).startsWith("RF");    // a radio sensor never moves: no movement row
  if (!temps.length && !moves.length && !(data.outages || []).length) return h("p", { class: "empty" }, tr("history.empty"));
  const W = 800, H = 300, L = 44, R = 12, T = 14, B = 64, plotH = H - T - B;
  const x = t => L + ((t - t0) / (now - t0)) * (W - L - R);
  const gaps = (data.outages || []).filter(([s, e]) => e > t0);
  const parts = [...outageRects(gaps, t0, now, x, T, H - T - 22),
    h("svg:line", { class: "axis", x1: L, y1: T + plotH, x2: W - R, y2: T + plotH })];
  if (temps.length) {
    let lo = Math.min(...temps.map(p => p[1])), hi = Math.max(...temps.map(p => p[1]));
    lo = Math.floor(lo - .5); hi = Math.ceil(hi + .5);
    const y = v => T + plotH - ((v - lo) / (hi - lo)) * plotH;
    const step = Math.max(1, Math.ceil((hi - lo) / 5));
    for (let v = lo; v <= hi; v += step) {
      parts.push(h("svg:line", { class: "axis", x1: L, y1: y(v), x2: W - R, y2: y(v), "stroke-dasharray": "2 4" }),
        h("svg:text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, formatNumber(v)));
    }
    // no line across a period without measures (the Cookie normally reports every 3 minutes)
    parts.push(h("svg:path", { class: "temp", d: timePath(temps, x, y, Math.max(1800, hours * 36)) }));
    parts.push(h("svg:text", { x: L, y: T - 2 }, tr(labelKey)));
  }
  const tickY = H - 30;
  if (!probe) {
    parts.push(h("svg:text", { x: L, y: tickY - 10 }, `${tr("history.moves")} (${moves.length})`));
    for (const t of moves) parts.push(h("svg:line", { class: "tick", x1: x(t), x2: x(t), y1: tickY, y2: tickY + 14 }));
  }
  const labels = 6;
  for (let i = 0; i <= labels; i++) {
    const t = t0 + (i / labels) * (now - t0);
    const d = new Date(t * 1000);
    const text = hours <= 24 ? formatClock(t) : d.toLocaleDateString(LANG === "fr" ? "fr-FR" : "en-GB", { day: "numeric", month: "short" });
    parts.push(h("svg:text", { x: x(t), y: H - 4, "text-anchor": i === 0 ? "start" : i === labels ? "end" : "middle" }, text));
  }
  if (gaps.length) {
    parts.push(h("svg:rect", { class: "outage", x: L + 170, y: 2, width: 10, height: 10 }),
      h("svg:text", { x: L + 184, y: 11, class: "legend" }, tr("outage.legend")));
  }
  return h("svg:svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": tr(labelKey) }, parts);
}

// --- start -------------------------------------------------------------------------------------

// "/#settings-NODE" (from the My things page) opens that Cookie's settings.
refresh().then(() => {
  const m = /^#settings-(.+)$/.exec(location.hash);
  const cookie = m && state && state.cookies.find(c => c.node === decodeURIComponent(m[1]));
  if (cookie) { history.replaceState(null, "", "/"); openSettings(cookie); }
});
setInterval(() => { if (!document.querySelector("dialog[open]")) refresh(); }, 5000);

// --- My messages: sounds recorded with the microphone, sent to the Mother ----------------------------
// Recorded in the browser, converted here to the Mother's format (WAV 16 kHz, mono, 16-bit), trimmed and
// levelled, then saved on the station; "Send to the Mother" publishes them (she downloads her library again).
const MAX_RECORD_S = 15;
let soundsBox = null;   // built once and kept across refreshes, so that a recording survives them

function mySounds() {
  if (!soundsBox) soundsBox = buildMySounds();
  return soundsBox;
}

function buildMySounds() {
  const list = h("div", { class: "my-sounds-list" });
  const name = h("input", { type: "text", maxlength: 12, placeholder: "bjr_paul", "aria-label": tr("mysounds.name"),
    oninput: e => { e.target.value = soundId(e.target.value); } });
  const recordButton = h("button", { type: "button", class: "primary" }, "● " + tr("mysounds.record"));
  // or import a file (wav, mp3, m4a…): the browser converts it like a recording; works without https
  const fileInput = h("input", { type: "file", accept: "audio/*,.wav,.mp3,.m4a,.aac,.ogg", hidden: true,
    onchange: async e => {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      if (file.size > 30 * 1024 * 1024) { toast(tr("mysounds.file_too_big"), "error"); return; }
      try { wav = await toMotherWav(file); }
      catch (err) { toast(tr(err.message === "silence" ? "mysounds.silent" : "mysounds.convert_failed"), "error"); return; }
      if (!name.value) name.value = soundId(file.name.replace(/\.[^.]*$/, ""));
      if (wav.cut) toast(tr("mysounds.cut", { seconds: MAX_RECORD_S }), "warning");
      preview.hidden = false;
    } });
  const importButton = h("button", { type: "button", class: "with-icon", onclick: () => fileInput.click() }, icon("upload", 16), tr("mysounds.import"));
  const timer = h("span", { class: "help my-sounds-timer" }, "");
  const publishButton = h("button", { type: "button", class: "primary", disabled: true }, tr("mysounds.publish"));
  const status = h("p", { class: "help" }, "");
  let recorder = null, chunks = [], stream = null, ticking = null, wav = null;

  const preview = h("div", { class: "row my-sounds-preview", hidden: true },
    h("button", { type: "button", class: "with-icon", onclick: () => wav && new Audio(URL.createObjectURL(wav)).play().catch(() => {}) },
      icon("headphones", 16), tr("mysounds.listen")),
    h("button", { type: "button", class: "ghost", onclick: () => { wav = null; preview.hidden = true; } }, tr("mysounds.again")),
    h("button", { type: "button", class: "primary", onclick: save }, tr("mysounds.save")));

  let wasSyncing = false;
  function show(r) {
    const published = new Set(r.library.custom || []);
    const synced = r.synced !== false;      // older station: no follow-up of the download
    const tag = id => !published.has(id) ? ["", "mysounds.to_send"] : synced ? [" on", "mysounds.on_mother"] : [" busy", "mysounds.syncing"];
    list.replaceChildren(...(r.available.length ? r.available.map(id => h("div", { class: "my-sound" },
      h("span", { class: "my-sound-name" }, id),
      h("span", { class: "help" }, `${formatNumber(r.seconds[id])} s`),
      h("span", { class: "pill" + tag(id)[0] }, tr(tag(id)[1])),
      h("button", { type: "button", class: "ghost", title: tr("sounds.listen"), "aria-label": tr("sounds.listen"),
        onclick: () => playInBrowser(id) }, icon("headphones", 16)),
      h("a", { class: "icon-link", href: `/library/sound/${encodeURIComponent(id)}.wav`, download: `${id}.wav`,
        title: tr("mysounds.download"), "aria-label": tr("mysounds.download") }, icon("download", 16)),
      h("button", { type: "button", class: "ghost danger", title: tr("mysounds.delete"), "aria-label": tr("mysounds.delete"),
        onclick: async () => { try { show(await command("delete_sound", { id })); } catch (e) { /* toast shown */ } } }, "✕")))
      : [h("p", { class: "help" }, tr("mysounds.none"))]));
    publishButton.disabled = !r.pending;
    const syncing = r.synced === false && (r.library.custom || []).length + (r.library.version ? 1 : 0) > 0;
    status.textContent = r.pending ? tr("mysounds.pending")
      : !syncing ? ""
      : r.sync ? tr("mysounds.sync_progress", { done: r.sync.done, total: r.sync.total })
      : tr("mysounds.sync_waiting");
    if (wasSyncing && !syncing && r.synced) toast(tr("mysounds.sync_done"));
    wasSyncing = syncing;
    // while the Mother downloads, follow her every 3 s (only while the drawer is open)
    clearTimeout(box.followUp);
    if (syncing && drawer.open) box.followUp = setTimeout(load, 3000);
  }

  async function load() {
    try { show(await api("/api/command", { name: "sound_library", args: {} })); } catch (e) { /* older station */ }
  }

  recordButton.onclick = async () => {
    if (recorder) { recorder.stop(); return; }
    if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
      toast(tr("mysounds.need_https"), "error");
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    } catch (e) { toast(tr("mysounds.mic_refused"), "error"); return; }
    chunks = []; wav = null; preview.hidden = true;
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = async () => {
      clearInterval(ticking);
      stream.getTracks().forEach(t => t.stop());
      const type = recorder.mimeType;
      recorder = null;
      recordButton.textContent = "● " + tr("mysounds.record");
      timer.textContent = "";
      try { wav = await toMotherWav(new Blob(chunks, { type })); }
      catch (e) { toast(tr(e.message === "silence" ? "mysounds.silent" : "mysounds.convert_failed"), "error"); return; }
      preview.hidden = false;
    };
    recorder.start();
    const started = Date.now();
    recordButton.textContent = "■ " + tr("mysounds.stop");
    ticking = setInterval(() => {
      const s = (Date.now() - started) / 1000;
      timer.textContent = `${Math.floor(s)} / ${MAX_RECORD_S} s`;
      if (s >= MAX_RECORD_S && recorder) recorder.stop();
    }, 250);
  };

  async function save() {
    const id = soundId(name.value);
    if (!/^[a-z0-9_]{1,12}$/.test(id)) { toast(tr("mysounds.bad_name"), "error"); name.focus(); return; }
    try { show(await command("add_sound", { id, data: await blobToBase64(wav) })); } catch (e) { return; }
    toast(tr("mysounds.saved", { name: id }));
    wav = null; preview.hidden = true; name.value = "";
  }

  publishButton.onclick = async () => {
    try { await command("sound_library", { publish: true }); } catch (e) { return; }
    toast(tr("mysounds.publishing"));
    load();
    refresh();
  };

  const box = h("div", { class: "control my-sounds" },
    h("h3", { class: "band-title" }, tr("mysounds.title")),
    h("p", { class: "help" }, tr("mysounds.help")),
    list,
    window.isSecureContext ? null : h("p", { class: "help warning-text" }, tr("mysounds.need_https_import")),
    h("div", { class: "row my-sounds-rec" }, name, recordButton, importButton, fileInput, timer),
    preview,
    h("div", { class: "row", css: { "margin-top": ".6rem" } }, publishButton),
    status);
  box.load = load;
  return box;
}

// "Bonjour Paul !" -> "bonjour_paul": the Mother takes ids of 12 characters at most, a-z, 0-9 and _
function soundId(text) {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "_").replace(/^_+/, "").slice(0, 12);
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

// Any recording -> WAV 16 kHz, mono, 16-bit, without the silences around it, peak at about -1 dB.
async function toMotherWav(blob) {
  const Context = window.AudioContext || window.webkitAudioContext;
  const ctx = new Context();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  ctx.close();
  const rate = 16000;
  const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * rate)), rate);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start();
  let x = (await offline.startRendering()).getChannelData(0);
  let peak = 0;
  for (const v of x) peak = Math.max(peak, Math.abs(v));
  if (peak < 0.01) throw new Error("silence");
  const threshold = peak * 0.05;
  let a = 0, b = x.length - 1;
  while (a < b && Math.abs(x[a]) < threshold) a++;
  while (b > a && Math.abs(x[b]) < threshold) b--;
  a = Math.max(0, a - Math.round(rate * 0.1));
  b = Math.min(x.length - 1, b + Math.round(rate * 0.15));
  x = x.subarray(a, b + 1);
  const cut = x.length > rate * MAX_RECORD_S;
  if (cut) x = x.slice(0, rate * MAX_RECORD_S);
  const gain = 0.89 / peak;
  const out = new DataView(new ArrayBuffer(44 + x.length * 2));
  const text = (at, s) => { for (let i = 0; i < s.length; i++) out.setUint8(at + i, s.charCodeAt(i)); };
  text(0, "RIFF"); out.setUint32(4, 36 + x.length * 2, true); text(8, "WAVE");
  text(12, "fmt "); out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, 1, true);
  out.setUint32(24, rate, true); out.setUint32(28, rate * 2, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true);
  text(36, "data"); out.setUint32(40, x.length * 2, true);
  for (let i = 0; i < x.length; i++) {
    const v = Math.max(-1, Math.min(1, x[i] * gain));
    out.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true);
  }
  const result = new Blob([out.buffer], { type: "audio/wav" });
  result.cut = cut;
  return result;
}
