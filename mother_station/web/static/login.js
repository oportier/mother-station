// Login page.
"use strict";
translateStatic();
document.getElementById("figure").append(motherSvg({ eyes: "0,255,0", mouth: null }, 80));
const errorBox = document.getElementById("error");
fetch("/api/auth").then(r => r.json()).then(info => {
  if (info.authenticated) location.href = "/";
  if (!info.configured) errorBox.textContent = tr("login.none");
});
document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  const res = await fetch("/api/login", {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-Requested-With": "mother-station" },
    body: JSON.stringify({ password: document.getElementById("password").value }),
  });
  if (res.ok) { location.href = "/"; return; }
  errorBox.textContent = tr(res.status === 429 ? "login.throttled" : res.status === 503 ? "login.none" : "login.wrong");
});
