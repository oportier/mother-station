// Alerts: current alerts and history, the rules with their destinations, phone and browser notifications.
"use strict";

renderHeader("/alerts");
document.title = tr("alerts.title") + " · Mother station";
const main = document.getElementById("main");
let data = null;

async function load() {
  try { data = await api("/api/alerts"); } catch (e) { return; }
  render();
}

function render() {
  main.replaceChildren(h("section", { class: "alerts-page" },
    h("h2", { class: "setup-title" }, tr("alerts.title")),
    h("p", { class: "help" }, tr("alerts.intro")),
    currentPanel(), rulesPanel(), installationsPanel(), phonePanel(), browserPanel(), historyPanel()));
}

// --- Current alerts ------------------------------------------------------------------------------

function alertRow(a, withAck) {
  return h("li", { class: `alert-row sev-${a.severity}` },
    icon(a.severity === "alert" ? "circle-x" : a.severity === "warning" ? "triangle-alert" : "bell", 18),
    h("div", { class: "alert-text" }, h("div", {}, alertTitle(a)),
      h("small", {}, `${formatClock(a.started)} · ${formatAgo(a.started)}`, a.ended && a.ended !== a.started ? ` · ${tr("alerts.ended")}` : "")),
    withAck ? h("button", { type: "button", class: "ghost small", onclick: async () => {
      await command("ack_alert", { id: a.id }); load();
    } }, tr("alerts.ack")) : null);
}

function currentPanel() {
  const banner = data.banner;
  return h("section", { class: "panel setup-card" },
    h("div", { class: "row spread" }, h("h3", {}, tr("alerts.current")),
      banner.length > 1 ? h("button", { type: "button", class: "ghost small", onclick: async () => {
        await command("ack_alert", { all: true }); load();
      } }, tr("alerts.ack_all")) : null),
    banner.length ? h("ul", { class: "alert-list" }, banner.map(a => alertRow(a, true)))
      : h("p", { class: "help" }, "✓ " + tr("alerts.none")));
}

function historyPanel() {
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("alerts.history")),
    data.history.length ? h("ul", { class: "alert-list" }, data.history.slice(0, 50).map(a => alertRow(a, false)))
      : h("p", { class: "help" }, tr("alerts.history_empty")));
}

// --- Rules ---------------------------------------------------------------------------------------

async function saveRule(rule, change) {
  try {
    const r = await api("/api/command", { name: "set_alert_rule", args: { rule: rule.id, ...change } });
    Object.assign(rule, r.rule);
    toast(tr("common.saved"));
  } catch (e) {
    toast(tr("common.error", { message: e.message }), "error");
    load();
  }
}

// The rule's sentence, with its thresholds as small inputs: "Above {max_c} °C for {minutes} min"
function ruleSentence(rule) {
  const template = trRaw(`rule.${rule.id}.when`);
  const parts = [];
  let last = 0;
  template.replace(/\{(\w+)\}/g, (m, key, index) => {
    parts.push(template.slice(last, index));
    last = index + m.length;
    const value = rule.params[key];
    if (typeof value === "boolean") return m;
    const isTime = typeof value === "string";
    parts.push(h("input", { type: isTime ? "time" : "number", class: "param", value, step: isTime ? 60 : key === "volts" ? 0.1 : 1, min: 0,
      disabled: !rule.available, "aria-label": key,
      onchange: e => saveRule(rule, { params: { [key]: isTime ? e.target.value : Number(e.target.value) } }) }));
    return m;
  });
  parts.push(template.slice(last));
  const extras = Object.entries(rule.params).filter(([, v]) => typeof v === "boolean").map(([key, v]) =>
    h("label", { class: "inline-check" }, h("input", { type: "checkbox", checked: v,
      onchange: e => saveRule(rule, { params: { [key]: e.target.checked } }) }), tr(`rule.param.${key}`)));
  return h("div", { class: "rule-when" }, parts, extras);
}

function rulesPanel() {
  const head = h("div", { class: "rule-row rule-head" }, h("span", {}, tr("alerts.rule")),
    ["mother", "dashboard", "browser", "phone"].map(c => h("span", { class: "channel-head" }, tr(`alerts.channel.${c}`))));
  const rows = data.rules.map(rule => h("div", { class: "rule-row" + (rule.enabled ? "" : " off") + (rule.available ? "" : " unavailable") },
    h("div", { class: "rule-main" },
      h("label", { class: "switch" },
        h("input", { type: "checkbox", role: "switch", checked: rule.enabled, disabled: !rule.available,
          onchange: e => { saveRule(rule, { enabled: e.target.checked }).then(render); } }),
        h("span", { class: `sev-dot sev-${rule.severity}`, title: tr(`alerts.severity.${rule.severity}`) }),
        h("strong", {}, tr(`rule.${rule.id}.name`))),
      ruleSentence(rule),
      rule.available ? null : h("p", { class: "help" }, tr("rule.unavailable")),
      rule.available ? h("div", { class: "rule-when" }, h("span", { class: "help" }, tr("sounds.sound") + " :"),
        soundPicker(data.sounds, rule.sound, v => saveRule(rule, { sound: v }))) : null,
      rule.app ? h("p", { class: "help" }, tr("alerts.for_app", { app: tr("apps." + rule.app) })) : null),
    ["mother", "dashboard", "browser", "phone"].map(c => {
      const possible = c !== "mother" || rule.mother;
      return h("div", { class: "channel-cell" },
        possible ? h("input", { type: "checkbox", checked: rule.channels[c], disabled: !rule.available,
          "aria-label": `${tr(`rule.${rule.id}.name`)} · ${tr(`alerts.channel.${c}`)}`,
          onchange: e => saveRule(rule, { channels: { [c]: e.target.checked } }) }) : h("span", { class: "help" }, "–"),
        c === "mother" && possible && rule.available ? h("button", { type: "button", class: "ghost small", title: tr("alerts.try"),
          "aria-label": tr("alerts.try"), onclick: async () => {
            const r = await command("test_animation", { rule: rule.id });
            if (r.applied === false) toast(tr("mother.offline_now"), "warning");
          } }, icon("play", 14)) : null);
    })));
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("alerts.rules")),
    h("p", { class: "help" }, tr("alerts.rules_help")),
    h("div", { class: "rules" }, head, rows));
}

// --- Alerts of the applications: set on each installation (dashboard tile) ------------------------

function installationsPanel() {
  const channels = ["mother", "dashboard", "browser", "phone"];
  const rows = data.installations.filter(i => i.rules.length).map(i => {
    const on = i.rules.filter(r => r.enabled);
    return h("li", { class: "inst-summary" },
      h("span", { class: "app-icon small" }, icon(APP_ICONS[i.app] || "layout-grid", 16)),
      h("div", {},
        h("strong", {}, i.name), h("span", { class: "help" }, ` · ${tr("apps." + i.app)}`, i.paused ? ` · ${tr("card.paused")}` : ""),
        h("div", { class: "help" }, on.length ? on.map(r => `${tr(`rule.${r.id}.name`)} (${channels.filter(c => r.channels[c])
          .map(c => tr(`alerts.channel.${c}`)).join(", ") || tr("alerts.history_only")})`).join(" · ") : tr("alerts.none_on"))),
      h("button", { type: "button", class: "ghost small", onclick: () => openInstallationSettings(i.id, load) },
        icon("settings", 15), tr("inst.settings_short")));
  });
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("alerts.apps_section")),
    h("p", { class: "help" }, tr("alerts.apps_help")),
    rows.length ? h("ul", { class: "inst-summaries" }, rows) : h("p", { class: "help" }, tr("alerts.apps_none")));
}

// --- Phone (ntfy) --------------------------------------------------------------------------------

function phonePanel() {
  const server = h("input", { type: "text", value: data.phone.server, id: "ntfy-server" });
  const topic = h("input", { type: "text", value: data.phone.topic, id: "ntfy-topic", placeholder: "mother-" + randomWord() });
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("alerts.phone")),
    h("ol", { class: "instructions" },
      h("li", {}, tr("alerts.phone.1")), h("li", {}, tr("alerts.phone.2")), h("li", {}, tr("alerts.phone.3"))),
    h("p", { class: "help" }, tr("alerts.phone.privacy")),
    h("div", { class: "two-fields" },
      h("div", {}, h("label", { for: "ntfy-server" }, tr("alerts.phone.server")), server),
      h("div", {}, h("label", { for: "ntfy-topic" }, tr("alerts.phone.topic")), topic)),
    h("div", { class: "row", css: { "margin-top": "1rem" } },
      h("button", { type: "button", class: "primary", onclick: async () => {
        if (!topic.value.trim()) topic.value = topic.placeholder;
        await command("set_phone", { server: server.value, topic: topic.value });
        toast(tr("common.saved"));
      } }, tr("cookie.save")),
      h("button", { type: "button", onclick: async () => {
        const r = await command("test_phone");
        toast(r.sent ? tr("alerts.phone.sent") : tr("alerts.phone.failed"), r.sent ? "success" : "error");
      } }, tr("alerts.phone.test"))));
}

function randomWord() {
  const bytes = new Uint8Array(6);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b => (b % 36).toString(36)).join("");
}

// --- Browser notifications -----------------------------------------------------------------------

function browserPanel() {
  let status, action = null;
  if (!("Notification" in window) || !window.isSecureContext) status = tr("alerts.browser.unsupported");
  else if (Notification.permission === "granted") status = "✓ " + tr("alerts.browser.on");
  else if (Notification.permission === "denied") status = tr("alerts.browser.denied");
  else {
    status = tr("alerts.browser.off");
    action = h("button", { type: "button", class: "primary", onclick: async () => {
      await Notification.requestPermission();
      render();
    } }, tr("alerts.browser.enable"));
  }
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("alerts.browser")),
    h("p", {}, status), action,
    h("p", { class: "help" }, tr("alerts.browser.help")),
    h("label", { class: "switch", css: { "margin-top": ".6rem" } },
      h("input", { type: "checkbox", role: "switch", checked: alertSoundOn(), onchange: e => {
        try { localStorage.setItem("ms_alert_sound", e.target.checked ? "on" : "off"); } catch (err) { /* ignore */ }
      } }), tr("sounds.browser_switch")),
    h("p", { class: "help" }, tr("sounds.browser_help")));
}

load();
setInterval(() => { if (!document.activeElement || !document.activeElement.closest("input, select")) load(); }, 15000);
