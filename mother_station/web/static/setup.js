// Setting up a new or factory-reset Mother: instructions, live progress, optional nickname and eye colour.
"use strict";

renderHeader("/setup");
document.title = tr("setup.title") + " · Mother station";
const main = document.getElementById("main");

const STEPS = [["auth", "setup.step.auth"], ["login", "setup.step.login"], ["registration", "setup.step.registration"],
               ["state", "setup.step.state"], ["ready", "setup.step.ready"]];
const EYE_COLORS = ["60,100,240", "0,200,120", "255,140,0", "200,0,255", "0,180,255", "255,40,120", "255,220,0", "255,255,255"];
const RECENT = 600;   // seconds: a Mother seen more than 10 minutes ago is no longer shown
let chosenEye = EYE_COLORS[0];
let followed = null;  // serial of the Mother being set up on the station's port

// --- 1. Instructions -----------------------------------------------------------------------------

const instructions = h("section", { class: "panel setup-card" },
  h("h3", {}, tr("setup.plug.title")),
  h("ol", { class: "instructions" },
    h("li", {}, tr("setup.plug.1a"), h("b", {}, tr("setup.plug.1b")), tr("setup.plug.1c")),
    h("li", {}, tr("setup.plug.2")),
    h("li", {}, tr("setup.plug.3"))));

// --- 2. Progress ---------------------------------------------------------------------------------

const progress = h("section", { class: "panel setup-card" }, h("h3", {}, tr("setup.progress.title")));
const installedNotice = h("section", { class: "panel setup-card", hidden: true });
const progressBody = h("div", {});
const notices = h("div", {});
const others = h("p", { class: "help" });
progress.append(progressBody);

function motherProgress(m, fallbackAddress) {
  const done = key => m.steps.includes(key);
  const sentFiles = done("library_sound") || done("library_resident");
  return h("div", { class: "setup-mother" },
    h("div", { class: "help" }, `Mother ${m.serial} · firmware ${m.firmware || "?"} · ${m.ip || ""}`),
    h("ul", { class: "setup-steps" }, STEPS.map(([key, label]) =>
      h("li", {},
        h("span", { class: "step-state" + (done(key) ? " done" : "") }, done(key) ? icon("check", 14) : null),
        tr(label),
        key === "state" && m.address ? ` : ${m.address}` : "",
        key === "ready" && sentFiles ? ` ${tr("setup.files_sent")}` : ""))),
    done("ready") && done("state") ? h("div", { class: "setup-done" },
      "✓ " + tr("setup.done"),
      h("small", {}, tr("setup.done_detail", { address: m.address || fallbackAddress }))) : null);
}

async function follow() {
  let d;
  try { d = await api("/api/setup"); } catch (e) {
    progressBody.replaceChildren(h("div", { class: "waiting" }, h("span", { class: "pulse" }), tr("setup.unreachable")));
    return;
  }
  // one Mother per station: once installed (and not being set up right now), say so
  const settingUp = d.installed && d.mothers.some(m => m.serial === d.installed.serial && m.setup_network && d.now - m.last < RECENT);
  installedNotice.hidden = !(d.installed && !settingUp);
  if (d.installed) installedNotice.replaceChildren(...[
    h("h3", {}, tr("setup.installed_title")),
    h("p", {}, tr("setup.installed", { name: d.installed.name || d.installed.serial, serial: d.installed.serial })),
    h("p", { class: "help" }, tr("setup.installed_help")),
    d.refused.length ? h("p", { class: "help warn" }, tr("setup.refused", { serials: d.refused.join(", ") })) : null].filter(Boolean));
  for (const part of [instructions, progress, custom, notices]) part.hidden = !installedNotice.hidden;
  const recent = d.mothers.filter(m => d.now - m.last < RECENT);
  const onStation = recent.filter(m => m.setup_network);
  const elsewhere = recent.filter(m => !m.setup_network);
  followed = onStation.length ? onStation[0].serial : null;
  progressBody.replaceChildren(...(onStation.length
    ? onStation.map(m => motherProgress(m, d.public_address))
    : [h("div", { class: "waiting" }, h("span", { class: "pulse" }), tr("setup.waiting"))]));
  notices.replaceChildren(...[
    d.public_address ? null : h("p", { class: "notice" }, tr("setup.no_address")),
    d.library ? null : h("p", { class: "notice" }, tr("setup.no_library"))].filter(Boolean));
  others.textContent = elsewhere.length ? tr("setup.elsewhere", { serials: elsewhere.map(m => m.serial).join(", ") }) : "";
}

// --- 3. Personalisation --------------------------------------------------------------------------

const nickname = h("input", { type: "text", id: "setup-nick", maxlength: 40, placeholder: tr("setup.custom.placeholder") });
const swatches = h("div", { class: "eye-swatches" });
function paintSwatches() {
  swatches.replaceChildren(...EYE_COLORS.map(c => h("button", { type: "button", class: "eye-swatch",
    css: { background: `rgb(${c})` }, "aria-label": c, "aria-pressed": String(c === chosenEye),
    onclick: () => { chosenEye = c; paintSwatches(); } })));
}
paintSwatches();

const custom = h("section", { class: "panel setup-card" },
  h("h3", {}, tr("setup.custom.title")),
  h("label", { for: "setup-nick" }, tr("setup.custom.nickname")), nickname,
  h("label", {}, tr("setup.custom.eyes")), swatches,
  h("button", { type: "button", class: "primary dark", onclick: async () => {
    try {
      if (nickname.value.trim()) await api("/api/command", { name: "set_mother_name",
        args: { serial: followed, nickname: nickname.value.trim() } });
      await api("/api/command", { name: "set_eyes", args: { color: chosenEye } });
      toast(followed ? tr("common.saved") : tr("setup.custom.saved_pending"));
    } catch (e) { toast(tr("common.error", { message: e.message }), "error"); }
  } }, tr("cookie.save")));

main.replaceChildren(h("section", { class: "setup" },
  h("h2", { class: "setup-title" }, tr("setup.title")),
  h("p", { class: "help" }, tr("setup.intro")),
  installedNotice, notices, instructions, progress, custom, others,
  h("p", {}, h("a", { href: "/", class: "back-link" }, "→ " + tr("setup.to_dashboard")))));

follow();
setInterval(follow, 2000);
