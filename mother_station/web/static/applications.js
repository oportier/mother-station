// Applications: the catalog, each application's sheet, and the Cookies it uses.
"use strict";

renderHeader("/applications");
document.title = tr("applications.title") + " · Mother station";
const main = document.getElementById("main");

const COMING_SOON = ["sleep"];
let data = null;

async function load() {
  try { data = await api("/api/apps"); } catch (e) { return; }
  render();
}

function cookieDots(nodes) {
  return h("span", { class: "cookie-dots" }, nodes.map(n => {
    const c = data.cookies.find(x => x.node === n);
    return c ? h("span", { class: "cookie-dot", title: c.name, css: { background: data.colors[c.color] || "#8f8a82" } }) : null;
  }));
}

function appCard(app) {
  const soon = COMING_SOON.includes(app.id);
  return h("button", { type: "button", class: "panel app-card" + (app.installed ? " installed" : "") + (soon ? " soon" : ""),
      onclick: soon ? null : () => openApp(app), disabled: soon },
    h("span", { class: "app-icon" }, icon(APP_ICONS[app.id] || "layout-grid", 26)),
    h("span", { class: "app-name" }, tr("apps." + app.id)),
    h("span", { class: "app-tagline" }, tr(`app.${app.id}.tagline`)),
    h("span", { class: "app-foot" },
      soon ? h("span", { class: "pill" }, tr("applications.soon"))
        : app.installed ? [h("span", { class: "pill on" }, tr("applications.installed")),
                           app.cookies.length ? cookieDots(app.cookies) : h("span", { class: "help" }, tr("applications.no_cookie"))]
        : h("span", { class: "pill" }, tr("applications.not_installed"))));
}

function render() {
  const apps = [...data.apps, ...COMING_SOON.map(id => ({ id, installed: false, cookies: [], rules: [] }))];
  const installed = apps.filter(a => a.installed), others = apps.filter(a => !a.installed);
  main.replaceChildren(h("section", { class: "applications-page" },
    h("h2", { class: "setup-title" }, tr("applications.title")),
    h("p", { class: "help" }, tr("applications.intro")),
    installed.length ? h("h3", { class: "group-title" }, tr("applications.installed")) : null,
    installed.length ? h("div", { class: "app-grid" }, installed.map(appCard)) : null,
    h("h3", { class: "group-title" }, tr("applications.not_installed")),
    h("div", { class: "app-grid" }, others.map(appCard))));
}

function openApp(app) {
  openAppSettings(app.id, load);
}

// "/applications#coffee" (from a dashboard tile) opens that application's sheet.
load().then(() => {
  const id = decodeURIComponent(location.hash.slice(1));
  if (id && data && data.apps.some(a => a.id === id)) { history.replaceState(null, "", "/applications"); openAppSettings(id, load); }
});
