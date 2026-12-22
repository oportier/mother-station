// Console: live messages between the station and the Mother, latest events, expert sending.
"use strict";

renderHeader("/console");
document.title = tr("console.title") + " · Mother station";
const main = document.getElementById("main");
let after = 0;
let rfxAfter = 0;
// Raw RFXCOM stream (433 MHz receiver), shown only when the station has one set up
const rfxLog = h("div", { class: "log rfx-log", role: "log", "aria-live": "off" });
const rfxState = h("span", { class: "help" }, "");
const rfxPanel = h("div", { hidden: true, css: { "margin-top": "1.2rem" } },
  h("div", { class: "row", css: { "justify-content": "space-between", "margin-bottom": ".5rem" } },
    h("strong", {}, tr("console.rfx")), rfxState),
  rfxLog);
let paused = false;
const log = h("div", { class: "log", role: "log", "aria-live": "off" });
const events = h("tbody", {});
const input = h("textarea", { spellcheck: "false", "aria-label": tr("console.send") },
  '{"resource": "state", "method": "post", "type": "gateway", "body": {"leftLed": "0,0,255", "rightLed": "0,0,255"}}');
const pauseButton = h("button", { type: "button", onclick: () => {
  paused = !paused;
  pauseButton.textContent = tr(paused ? "console.resume" : "console.pause");
} }, tr("console.pause"));

main.append(h("section", {},
  h("div", { class: "section-head" }, h("h2", {}, tr("console.title"))),
  h("div", { class: "two" },
    h("div", {},
      h("div", { class: "row", css: { "justify-content": "space-between", "margin-bottom": ".5rem" } },
        h("strong", {}, tr("console.traffic")), pauseButton),
      log,
      rfxPanel),
    h("div", {},
      h("strong", {}, tr("console.events")),
      h("div", { css: { "max-height": "260px", overflow: "auto", "margin-top": ".5rem" } },
        h("table", {}, h("thead", {}, h("tr", {}, ["", "node", "feed", "value", "dBm"].map(x => h("th", {}, x)))), events)),
      h("div", { css: { "margin-top": "1.2rem" } },
        h("strong", {}, tr("console.send")),
        h("p", { class: "help" }, tr("console.send.help")),
        input,
        h("div", { class: "row", css: { "margin-top": ".5rem" } },
          h("button", { type: "button", class: "primary", onclick: send }, tr("console.send")))),
      profilePanel()))));

async function send() {
  let message;
  try { message = JSON.parse(input.value); } catch (e) {
    // Only JSON goes to the Mother: anything else (e.g. JavaScript meant for the browser's console) is refused.
    toast(tr("console.not_json"), "error");
    return;
  }
  try {
    const r = await api("/api/raw", { message });
    toast(r.applied ? tr("console.sent") : tr("mother.offline_now"), r.applied ? "success" : "warning");
  } catch (e) { toast(tr("common.error", { message: e.message }), "error"); }
}

async function refresh() {
  if (paused) return;
  let data;
  try { data = await api(`/api/traffic?after=${after}&rfx_after=${rfxAfter}`); } catch (e) { return; }
  showRfx(data.rfx);
  const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
  for (const t of data.traffic) {
    after = Math.max(after, t.ts);
    const arrow = t.dir === "in" ? "←" : "→";
    const text = t.text.trim() === "" ? JSON.stringify(t.text) : t.text;
    log.append(h("div", { class: t.dir }, `${formatClock(t.ts)} ${arrow} ${text}`));
  }
  while (log.childElementCount > 600) log.firstChild.remove();
  if (atBottom) log.scrollTop = log.scrollHeight;
  events.replaceChildren(...data.events.map(e =>
    h("tr", {}, h("td", {}, formatClock(e.ts)), h("td", {}, e.node || "—"), h("td", {}, e.feed_type),
      h("td", {}, e.value), h("td", {}, e.signal))));
}

function showRfx(rfx) {
  rfxPanel.hidden = !rfx;
  if (!rfx) return;
  const st = rfx.status;
  rfxState.textContent = st.connected ? tr("console.rfx.connected", { port: st.port, firmware: st.firmware ?? "?" })
    : tr("console.rfx.missing", { error: st.error || "…" });
  const atBottom = rfxLog.scrollTop + rfxLog.clientHeight >= rfxLog.scrollHeight - 20;
  for (const x of rfx.packets) {
    rfxAfter = Math.max(rfxAfter, x.ts);
    rfxLog.append(h("div", { class: x.dir }, `${formatClock(x.ts)} ${x.dir === "in" ? "←" : "→"} ${x.hex}`,
      h("span", { class: "rfx-text" }, `  ${x.text}`)));
  }
  while (rfxLog.childElementCount > 300) rfxLog.firstChild.remove();
  if (atBottom) rfxLog.scrollTop = rfxLog.scrollHeight;
}

refresh();
setInterval(refresh, 1500);

// Profile experiments (Cookie command codes): one profile, or a sweep of codes, sent through the Mother.
function profilePanel() {
  const node = h("input", { type: "text", maxlength: 8, placeholder: "2B3C4D5E", "aria-label": tr("console.profile.node"),
    css: { width: "7rem", "font-family": "monospace" } });
  const body = h("input", { type: "text", placeholder: "97,1", "aria-label": tr("console.profile.body"),
    css: { width: "9rem", "font-family": "monospace" } });
  const interval = h("input", { type: "number", min: 5, max: 3600, value: 150, "aria-label": tr("console.profile.interval"),
    css: { width: "5rem" } });
  const status = h("p", { class: "help" }, "");
  const cookie = () => node.value.trim().toUpperCase();
  async function run(name, args, ok) {
    try { const r = await command(name, args); if (ok) toast(ok); show(r.sweep); return r; } catch (e) { return null; }
  }
  function show(sweep) {
    if (!sweep) { status.textContent = tr("console.profile.none"); return; }
    const done = sweep.finished || sweep.stopped;
    status.textContent = tr(done ? (sweep.stopped ? "console.profile.stopped" : "console.profile.finished") : "console.profile.running", {
      node: sweep.node, n: (sweep.index || 0) + 1, total: sweep.bodies.length, body: sweep.body || sweep.bodies[0] });
    if (!node.value) node.value = sweep.node;
  }
  // Quiet polling (api, not command): no error notice every 5 s on a station without this command.
  const poll = () => api("/api/command", { name: "profile_sweep", args: {} }).then(r => show(r.sweep)).catch(() => {});
  setInterval(poll, 5000);
  poll();
  return h("div", { css: { "margin-top": "1.2rem" } },
    h("strong", {}, tr("console.profile.title")),
    h("p", { class: "help" }, tr("console.profile.help")),
    h("div", { class: "row", css: { gap: ".5rem", "flex-wrap": "wrap", "align-items": "center" } },
      tr("console.profile.node"), node, tr("console.profile.body"), body,
      h("button", { type: "button", onclick: () => run("send_profile", { node: cookie(), body: body.value }, tr("console.sent")) },
        tr("console.profile.send"))),
    h("div", { class: "row", css: { gap: ".5rem", "flex-wrap": "wrap", "align-items": "center", "margin-top": ".5rem" } },
      tr("console.profile.interval"), interval,
      h("button", { type: "button", onclick: () => run("profile_sweep", { node: cookie(), interval: Number(interval.value) },
        tr("console.profile.started")) }, tr("console.profile.sweep")),
      h("button", { type: "button", class: "ghost", onclick: () => run("profile_sweep", { stop: true }) }, tr("console.profile.stop"))),
    status);
}
