// "My things": the Mother and her Cookies drawn in their real colours.
"use strict";

renderHeader("/objects");
document.title = tr("objects.title") + " · Mother station";
const main = document.getElementById("main");

function motherCard(s) {
  const look = s.mother.look;
  const mother = s.mother.mothers[0];
  return h("article", { class: "panel thing" },
    h("div", { class: "kind" }, "Mother"),
    h("div", { class: "name" }, s.mother.name || "Mother"),
    h("div", { class: "sub" }, mother ? `${mother.serial}${mother.firmware ? " · firmware " + mother.firmware : ""}` : ""),
    h("div", { class: "drawing" }, motherSvg(look, 170)),
    h("div", { class: "foot" },
      h("span", {}, h("span", { class: "dot" + (s.mother.connected ? " on" : "") }),
        tr(s.mother.connected ? "mother.connected" : "mother.disconnected")),
      look.night ? h("span", {}, "🌙 " + tr("things.night")) : null,
      h("button", { type: "button", class: "apps", title: tr("things.configure"), "aria-label": tr("things.configure"),
        onclick: () => openMotherSettings(mother, look, refresh, s.mother.name) }, icon("settings"))));
}

function cookieCard(s, c) {
  return h("article", { class: "panel thing" },
    c.just_moved ? h("div", { class: "moving" }, "👋 " + tr("cookie.moving")) : null,
    h("div", { class: "kind" }, c.probe ? tr("probe.kind") + " " : "Motion Cookie ", modeTag(c.mode)),
    h("div", { class: "name" }, c.printed_name || c.nickname || c.node),
    h("div", { class: "sub" }, (c.nickname && c.printed_name && c.printed_name !== c.nickname ? c.nickname + " · " : "") + (c.apps && c.apps.length ? c.apps.map(a => tr("apps." + a)).join(" · ") : tr("apps.none"))),
    h("div", { class: "drawing" + (c.just_moved ? " wiggle" : "") }, thingSvg(c, s.colors[c.color], 170)),
    c.probe ? h("div", { class: "sub" }, measuresLine(c) || tr("probe.no_measure")) : null,
    h("div", { class: "foot" },
      h("span", {}, h("span", { class: "dot" + (c.online ? " on" : "") }), formatAgo(c.last_seen)),
      c.battery_v ? h("span", {}, "🔋 ", h("b", {}, `${formatNumber(c.battery_v)} V`)) : null,
      c.battery_low ? h("span", {}, "🔋 ", h("b", {}, tr("probe.battery_low"))) : null,
      h("button", { type: "button", class: "apps", title: tr("things.configure"), "aria-label": tr("things.configure"),
        onclick: () => openCookieSettings(c, s.colors, s.apps, refresh) }, icon("settings"))));
}

async function refresh() {
  let s;
  try { s = await api("/api/status"); } catch (e) { return; }
  main.replaceChildren(
    h("section", {},
      h("div", { class: "section-head" }, h("h2", {}, tr("objects.title")),
        h("button", { type: "button", class: "primary", onclick: () => openCookieSearch(refresh) }, "+ " + tr("search.title"))),
      h("p", { class: "help" }, tr("objects.help")),
      h("div", { class: "things", css: { "margin-top": "1.2rem" } },
        motherCard(s), s.cookies.map(c => cookieCard(s, c))),
      s.cookies.length ? null : h("p", { class: "help", css: { "margin-top": "1rem" } }, tr("search.empty_station"))));
}

refresh();
// Pause the refresh while a settings dialog is open, so the form is not rebuilt under the user.
setInterval(() => { if (!document.querySelector("dialog[open]")) refresh(); }, 4000);
