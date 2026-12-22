// Backup: export and restore the configuration; link with mother-hub and encrypted automatic backups.
"use strict";

renderHeader("/backup");
document.title = tr("backup.title") + " · Mother station";
const main = document.getElementById("main");
let hub = null;
let pending = null;        // a checked pairing key, waiting for the owner's confirmation
let unlinkArmed = false;
let changingPass = false;   // the passphrase form is shown only to choose one, or after "Change"

async function load() {
  try { hub = await api("/api/hub"); } catch (e) { return; }
  render();
}

function render() {
  main.replaceChildren(h("section", { class: "alerts-page" },
    h("h2", { class: "setup-title" }, tr("backup.title")),
    h("p", { class: "help" }, tr("backup.intro")),
    configPanel(), hubPanel(), hub.linked ? autoPanel() : null));
}

const when = ts => ts ? `${new Date(ts * 1000).toLocaleDateString(LANG)} ${formatClock(ts)}` : "—";

// --- Configuration file ----------------------------------------------------------------------------

function configPanel() {
  const status = h("div", { class: "restore-box" });
  const file = h("input", { type: "file", id: "restore-file", accept: ".json,application/json", onchange: async () => {
    status.replaceChildren();
    const f = file.files[0];
    if (!f) return;
    let documentData;
    try { documentData = JSON.parse(await f.text()); } catch (e) {
      status.append(h("p", { class: "help error" }, tr("backup.not_json"))); return;
    }
    let summary;
    try { summary = (await api("/api/backup/preview", { document: documentData })).summary; } catch (e) {
      status.append(h("p", { class: "help error" }, tr("common.error", { message: e.message }))); return;
    }
    status.append(
      h("p", {}, tr("backup.restore_summary", { date: when(summary.created), cookies: summary.cookies,
        apps: summary.installations, alarms: summary.alarms, mothers: summary.mothers })),
      h("p", { class: "help warn" }, tr("backup.restore_warning")),
      h("div", { class: "buttons" },
        h("button", { type: "button", onclick: () => { file.value = ""; status.replaceChildren(); } }, tr("cookie.cancel")),
        h("button", { type: "button", class: "primary", onclick: async () => {
          try {
            await api("/api/backup/restore", { document: documentData });
            toast(tr("backup.restored"));
            file.value = ""; status.replaceChildren();
          } catch (e) { toast(tr("common.error", { message: e.message }), "error"); }
        } }, tr("backup.restore_confirm"))));
  } });
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("backup.config_title")),
    h("p", { class: "help" }, tr("backup.config_help")),
    h("p", {}, h("a", { class: "button", href: "/api/backup/export", download: "" }, icon("package", 16), tr("backup.export"))),
    h("label", { for: "restore-file" }, tr("backup.restore")), file, status);
}

// --- mother-hub link -------------------------------------------------------------------------------

function hubPanel() {
  const body = hub.linked ? linkedView() : pairingForm();
  return h("section", { class: "panel setup-card" },
    h("h3", {}, "mother-hub"),
    h("p", { class: "help" }, tr("hub.intro")), body);
}

function pairingForm() {
  if (!hub.url_configured) {
    return h("div", {}, h("p", { class: "help warn" }, tr("hub.no_url")),
      h("pre", { class: "code" }, 'hub_url = "https://…"'));
  }
  const code = h("input", { type: "text", id: "hub-code", placeholder: "MH-XXXX-XXXX-XXXX-XXXX", autocomplete: "off",
    spellcheck: "false", value: (pending && pending.code) || "" });
  if (pending) {
    return h("div", { class: "confirm-box" },
      h("p", {}, tr("hub.confirm", { account: pending.account, url: pending.url })),
      h("p", { class: "help" }, tr("hub.confirm_help")),
      h("div", { class: "buttons" },
        h("button", { type: "button", onclick: () => { pending = null; render(); } }, tr("cookie.cancel")),
        h("button", { type: "button", class: "primary", onclick: async () => {
          try {
            hub = await command("hub_pair", { code: pending.code });
            pending = null;
            toast(tr("hub.linked_ok"));
            render();
          } catch (e) { pending = null; render(); }
        } }, tr("hub.link"))));
  }
  return h("form", { class: "hub-form", onsubmit: async e => {
    e.preventDefault();
    try {
      const r = await command("hub_preview", { code: code.value });
      pending = { url: r.url, account: r.account, code: code.value };
      render();
    } catch (err) { /* toast shown */ }
  } },
    h("ol", { class: "steps" }, h("li", {}, tr("hub.step1")), h("li", {}, tr("hub.step2"))),
    h("p", {}, h("span", { class: "help" }, tr("hub.url") + " : "), h("strong", {}, hub.url)),
    h("label", { for: "hub-code" }, tr("hub.code")), code,
    h("div", { class: "buttons" }, h("button", { type: "submit", class: "primary" }, tr("hub.check_key"))));
}

function linkedView() {
  const unlink = h("button", { type: "button", class: "danger", onclick: async () => {
    if (!unlinkArmed) { unlinkArmed = true; unlink.textContent = tr("hub.unlink_confirm"); return; }
    unlinkArmed = false;
    hub = await command("hub_unlink");
    toast(tr("hub.unlinked"));
    render();
  } }, tr("hub.unlink"));
  return h("div", {},
    hub.revoked ? h("p", { class: "flash-like warning" }, tr("hub.revoked")) : null,
    h("dl", { class: "facts" },
      h("dt", {}, tr("hub.account")), h("dd", {}, hub.account || "—"),
      h("dt", {}, tr("hub.url")), h("dd", {}, h("a", { href: hub.url, target: "_blank", rel: "noopener" }, hub.url)),
      h("dt", {}, tr("hub.name")), h("dd", {}, hub.station_name),
      h("dt", {}, tr("hub.paired_at")), h("dd", {}, when(hub.paired_at)),
      h("dt", {}, tr("hub.last_check")), h("dd", {}, when(hub.last_check),
        hub.last_error ? h("span", { class: "help error" }, ` · ${hub.last_error}`) : null)),
    hub.url.startsWith("http:") ? h("p", { class: "help warn" }, tr("hub.http_warning")) : null,
    h("div", { class: "buttons" },
      h("button", { type: "button", onclick: async () => { hub = await command("hub_check"); render(); } }, tr("hub.check_now")),
      unlink));
}

// --- Automatic encrypted backups ----------------------------------------------------------------------

function autoPanel() {
  if (!hub.crypto) {
    return h("section", { class: "panel setup-card" }, h("h3", {}, tr("auto.title")),
      h("p", { class: "help warn" }, tr("auto.no_crypto")),
      h("pre", { class: "code" }, "sudo apt install python3-cryptography      # Raspberry Pi OS, Debian, Ubuntu\npython3 -m pip install cryptography        # macOS, Windows"));
  }
  const a = hub.backup;
  const pass1 = h("input", { type: "password", id: "pass1", minlength: 10, autocomplete: "new-password" });
  const pass2 = h("input", { type: "password", id: "pass2", minlength: 10, autocomplete: "new-password" });
  const passForm = h("form", { class: "hub-form", onsubmit: async e => {
    e.preventDefault();
    if (pass1.value !== pass2.value) { toast(tr("auto.pass_mismatch"), "error"); return; }
    try {
      hub = await command("hub_passphrase", { passphrase: pass1.value });
      changingPass = false;
      toast(tr("auto.pass_saved"));
      render();
    } catch (err) { /* toast shown */ }
  } },
    hub.passphrase_set ? h("p", { class: "help warn" }, tr("auto.pass_change_warning")) : null,
    h("div", { class: "two-fields" },
      h("div", {}, h("label", { for: "pass1" }, hub.passphrase_set ? tr("auto.pass_new") : tr("auto.pass")), pass1),
      h("div", {}, h("label", { for: "pass2" }, tr("auto.pass_again")), pass2)),
    h("p", { class: "help warn" }, tr("auto.pass_warning")),
    h("div", { class: "buttons" },
      hub.passphrase_set ? h("button", { type: "button", onclick: () => { changingPass = false; render(); } }, tr("cookie.cancel")) : null,
      h("button", { type: "submit", class: hub.passphrase_set ? null : "primary" }, hub.passphrase_set ? tr("auto.pass_change") : tr("auto.pass_save"))));
  const hours = h("select", { id: "auto-hour", onchange: async e => { hub = await command("hub_schedule", { hour: Number(e.target.value) }); } },
    Array.from({ length: 24 }, (_, i) => h("option", { value: i, selected: i === a.hour ? "" : null }, `${String(i).padStart(2, "0")}:00`)));
  return h("section", { class: "panel setup-card" },
    h("h3", {}, tr("auto.title")),
    h("p", { class: "help" }, tr("auto.help")),
    hub.passphrase_set
      ? h("p", { class: "inline-row" }, icon("check", 16), tr("auto.pass_is_set", { date: when(hub.passphrase_set_at) }),
          changingPass ? null : h("a", { href: "#", class: "small-link", onclick: e => { e.preventDefault(); changingPass = true; render(); } },
            tr("auto.pass_change")))
      : h("p", { class: "help warn" }, tr("auto.pass_needed")),
    !hub.passphrase_set || changingPass ? passForm : null,
    hub.passphrase_set ? h("div", {},
      h("label", { class: "switch", css: { "margin-top": "1rem" } },
        h("input", { type: "checkbox", role: "switch", checked: a.enabled,
          onchange: async e => { hub = await command("hub_schedule", { enabled: e.target.checked }); render(); } }),
        tr("auto.enabled")),
      h("p", { class: "inline-row" }, h("label", { for: "auto-hour" }, tr("auto.hour")), hours),
      h("p", {}, tr("auto.last"), " ", when(a.last), a.last_error ? h("span", { class: "help error" }, ` · ${a.last_error}`) : null),
      h("button", { type: "button", class: "primary", onclick: async e => {
        e.target.disabled = true;
        try { hub = await command("hub_backup_now", { label: tr("auto.manual_label") }); toast(tr("auto.sent")); render(); }
        catch (err) { e.target.disabled = false; load(); }
      } }, tr("auto.now"))) : null);
}

load();
