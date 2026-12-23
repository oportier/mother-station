"""HTTP + WebSocket server: Mothers, the web interface and its JSON API, on one port; optionally the web
interface in HTTPS on a second port (the Mothers stay on plain HTTP)."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import re
import time
import urllib.parse
from pathlib import Path

from . import __version__
from . import protocol as p
from . import backup, library
from .alerts import ANIMATIONS
from .apps import APPS, COLORS, card
from .auth import COOKIE_NAME, SESSION_DAYS, Sessions
from .config import Settings
from .hub import CommandError, Hub
from .store import Store
from .websocket import WebSocket, handshake_response

log = logging.getLogger("mother_station")

WEB_DIR = Path(__file__).resolve().parent / "web"
PAGES = {"/": "index.html", "/objects": "objects.html", "/setup": "setup.html", "/console": "console.html",
         "/alerts": "alerts.html", "/applications": "applications.html", "/backup": "backup.html"}
LEGACY = {"/board": "/", "/objets": "/objects", "/init": "/setup", "/panel": "/console", "/apps": "/applications"}
MAX_BODY = 1024 * 1024   # a restored configuration backup fits easily
HEADER_TIMEOUT = 15
SECURITY_HEADERS = {
    # connect-src: the Barometer App looks up the town's altitude at Open-Meteo, from the browser, when asked
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; style-src 'self'; script-src 'self'; "
                               "connect-src 'self' https://geocoding-api.open-meteo.com; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
LIBRARY_FILE = re.compile(r"^/library/(sound|animation)/([a-z0-9_]{1,32}\.(?:wav|json))$")


class Request:
    def __init__(self, method: str, target: str, headers: dict[str, str], body: bytes):
        self.method = method
        url = urllib.parse.urlsplit(target)
        self.path = url.path
        self.query = dict(urllib.parse.parse_qsl(url.query))
        self.headers = headers
        self.body = body
        self.secure = False          # received on the HTTPS port

    def cookie(self, name: str) -> str | None:
        for part in self.headers.get("cookie", "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
        return None

    def json(self) -> dict:
        try:
            data = json.loads(self.body or b"{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}


class Station:
    def __init__(self, settings: Settings, store: Store | None = None):
        self.settings = settings
        self.store = store or Store(settings.database)
        self.hub = Hub(settings, self.store)
        self.sessions = Sessions(settings.password_file)
        self.server: asyncio.base_events.Server | None = None
        self.tls_server: asyncio.base_events.Server | None = None

    async def start(self) -> None:
        self.hub.start()
        self.server = await asyncio.start_server(self._client, self.settings.host, self.settings.port)
        log.info("Mother station %s listening on %s:%s, data in %s", __version__, self.settings.host,
                 self.settings.port, self.settings.data_dir)
        if self.settings.https_port:
            from . import tls
            context, cert = tls.server_context(self.settings)
            self.tls_server = await asyncio.start_server(lambda r, w: self._client(r, w, secure=True),
                                                         self.settings.host, self.settings.https_port, ssl=context)
            suffix = "" if self.settings.https_port == 443 else f":{self.settings.https_port}"
            log.info("Dashboard: https://localhost%s/ (Mothers: http, port %s)", suffix, self.settings.port)
            log.info("https certificate %s, SHA-256 fingerprint %s", cert, tls.fingerprint(cert))
        else:
            suffix = "" if self.settings.port == 80 else f":{self.settings.port}"
            log.info("Dashboard: http://localhost%s/", suffix)
        if self.settings.port != 80:
            log.warning("Port %s: Mothers call port 80 unless they were given this one "
                        "(mother-rebirth --to ADDRESS:%s)", self.settings.port, self.settings.port)
        if not self.settings.public_address:
            log.warning("public_address is empty: Mothers keep the server address they already know")

    async def stop(self) -> None:
        await self.hub.stop()
        for server in (self.server, self.tls_server):
            if server:
                server.close()
                await server.wait_closed()

    # --- connection handling ---------------------------------------------------------------------

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, secure: bool = False) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEADER_TIMEOUT)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError,
                OSError):         # OSError: a browser that refused the certificate during the TLS handshake
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) < 3:
            writer.close()
            return
        headers = {}
        for line in lines[1:]:
            key, sep, value = line.partition(":")
            if sep:
                headers[key.strip().lower()] = value.strip()
        if "websocket" in headers.get("upgrade", "").lower():
            if urllib.parse.urlsplit(parts[1]).path in ("/websocket", "/"):
                writer.write(handshake_response(headers.get("sec-websocket-key", "")))
                await writer.drain()
                await self.hub.serve_mother(WebSocket(reader, writer))
            else:
                writer.close()
            return
        length = int(headers.get("content-length", "0") or 0)
        if length > MAX_BODY:
            await self._respond(writer, 413, {"error": "too large"})
            return
        try:
            body = await asyncio.wait_for(reader.readexactly(length), HEADER_TIMEOUT) if length else b""
        except (asyncio.TimeoutError, asyncio.IncompleteReadError):
            writer.close()
            return
        request = Request(parts[0].upper(), parts[1], headers, body)
        request.secure = secure
        peer = writer.get_extra_info("peername")
        request.peer = peer[0] if peer else ""
        if self.settings.https_port and not secure and not LIBRARY_FILE.match(request.path):
            # the plain port is the Mothers' (websocket, library); a browser is sent to the HTTPS interface
            await self._respond(writer, 302, "", {"Location": self.https_url(request)})
            return
        try:
            status, payload, extra = await self.route(request)
        except Exception:
            log.exception("error while serving %s %s", request.method, request.path)
            status, payload, extra = 500, {"error": "internal error"}, {}
        if request.path.startswith("/library/") or status == 404:
            # library downloads (by the Mother) and unknown paths: kept in the log, to follow a library update
            peer = writer.get_extra_info("peername")
            log.info("%s %s from %s: %s", request.method, parts[1][:120], peer[0] if peer else "?", status)
        await self._respond(writer, status, payload, extra)

    def https_url(self, req: Request) -> str:
        host = req.headers.get("host", "") or self.settings.public_address or "localhost"
        host = host.rsplit(":", 1)[0] if not host.endswith("]") and host.count(":") == 1 else host
        if host.startswith("[") and "]:" in host:
            host = host.split("]:", 1)[0] + "]"
        port = "" if self.settings.https_port == 443 else f":{self.settings.https_port}"
        target = req.path + (("?" + urllib.parse.urlencode(req.query)) if req.query else "")
        return f"https://{host}{port}{target}"

    async def _respond(self, writer, status: int, payload, extra: dict | None = None) -> None:
        extra = dict(extra or {})
        if isinstance(payload, (dict, list)):
            body, kind = json.dumps(payload).encode(), "application/json; charset=utf-8"
        elif isinstance(payload, tuple):
            body, kind = payload
        else:
            body, kind = str(payload or "").encode(), "text/plain; charset=utf-8"
        reason = {200: "OK", 302: "Found", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
                  404: "Not Found", 413: "Payload Too Large", 429: "Too Many Requests",
                  500: "Internal Server Error", 503: "Service Unavailable"}.get(status, "OK")
        headers = {"Content-Type": kind, "Content-Length": str(len(body)), "Connection": "close",
                   "Cache-Control": "no-store", **SECURITY_HEADERS, **extra}
        head = f"HTTP/1.1 {status} {reason}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
        try:
            writer.write(head.encode("latin-1") + body)
            await writer.drain()
        except ConnectionError:
            pass
        writer.close()

    # --- routing ---------------------------------------------------------------------------------

    async def route(self, req: Request):
        path = req.path
        if path in LEGACY:
            return 302, "", {"Location": LEGACY[path]}
        match = LIBRARY_FILE.match(path)
        if match and req.method == "GET":
            status = self._library_file(match.group(1), match.group(2))
            if status[0] == 200:
                self.hub.library_downloaded(match.group(1), match.group(2).rsplit(".", 1)[0], getattr(req, "peer", ""))
            return status
        if path.startswith("/static/") and req.method == "GET":
            return self._static(path[len("/static/"):])
        if path == "/login" and req.method == "GET":
            return self._file(WEB_DIR / "login.html")
        if path == "/api/login" and req.method == "POST":
            return self._login(req)
        if path == "/api/auth" and req.method == "GET":
            return 200, {"configured": self.sessions.configured,
                         "authenticated": self.sessions.valid(req.cookie(COOKIE_NAME)),
                         "language": self.settings.default_language}, {}

        authenticated = self.sessions.valid(req.cookie(COOKIE_NAME))
        if path in PAGES and req.method == "GET":
            if not authenticated:
                return 302, "", {"Location": "/login"}
            return self._file(WEB_DIR / PAGES[path])
        if not path.startswith("/api/"):
            return 404, {"error": "not found"}, {}
        if not authenticated:
            return 401, {"error": "authentication required"}, {}
        if req.method == "POST" and req.headers.get("x-requested-with") != "mother-station":
            return 403, {"error": "missing request header"}, {}
        return await self._api(req)

    async def _api(self, req: Request):
        path = req.path
        if path == "/api/logout" and req.method == "POST":
            self.sessions.logout(req.cookie(COOKIE_NAME))
            return 200, {"ok": True}, {"Set-Cookie": f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"
                                                     + ("; Secure" if req.secure else "")}
        if path == "/api/status" and req.method == "GET":
            return 200, self.status(), {}
        if path == "/api/hub" and req.method == "GET":
            return 200, self.hub.hublink.public(), {}
        if path == "/api/backup/export" and req.method == "GET":
            document = backup.export_config(self.store)
            name = time.strftime("mother-station-%Y-%m-%d-%H%M.json")
            body = json.dumps(document, ensure_ascii=False, indent=2).encode()
            return 200, (body, "application/json; charset=utf-8"), {
                "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
        if path in ("/api/backup/preview", "/api/backup/restore") and req.method == "POST":
            document = req.json().get("document")
            try:
                if path.endswith("preview"):
                    return 200, {"summary": backup.summary(document)}, {}
                result = backup.restore_config(self.store, document)
            except backup.BackupError as exc:
                return 400, {"error": str(exc)}, {}
            await self.hub.alerts.evaluate()
            await self.hub.apply_light()
            log.info("configuration restored from a backup: %s", result)
            return 200, {"restored": result}, {}
        if path == "/api/history" and req.method == "GET":
            node = req.query.get("node", "").upper()
            try:
                hours = max(1, min(24 * 31, int(req.query.get("hours", "24"))))
            except ValueError:
                hours = 24
            since = time.time() - hours * 3600
            temps = [[round(ts), p.fahrenheit_hundredths_to_celsius(v)]
                     for ts, v in self.store.history(node, p.Event.TEMPERATURE, since)]
            moves = [round(ts) for ts, _ in self.store.history(node, p.Event.MOVE, since)] + \
                    [round(ts) for ts, _ in self.store.history(node, p.Event.SHOCK, since)]
            battery = [[round(ts), v] for ts, v in self.store.history(node, p.Event.BATTERY, since)]
            measures = {}
            for name, feed in (("humidity", p.Event.HUMIDITY), ("pressure", p.Event.PRESSURE), ("power", p.Event.POWER)):
                measures[name] = [[round(ts), float(v)] for ts, v in self.store.history(node, feed, since)
                                  if v.replace(".", "", 1).isdigit()]
            return 200, {"node": node, "temperature": [t for t in temps if t[1] is not None],
                         "moves": sorted(moves), "battery": battery, "outages": self.hub.outages(since), **measures}, {}
        if path == "/api/cookies/nearby" and req.method == "GET":
            return 200, {"cookies": self.hub.nearby_cookies(), "mother_connected": bool(self.hub.connections),
                         "rfxcom": self.hub.rfx.status() if self.hub.rfx else None}, {}
        if path == "/api/walk-week" and req.method == "GET":
            from .apps import walk_week
            try:
                inst = self.store.installation(int(req.query.get("id", "")))
                offset = max(0, min(520, int(req.query.get("offset", "0") or 0)))
            except ValueError:
                inst = None
            if inst is None or inst["app"] != "walk":
                return 404, {"error": "unknown installation"}, {}
            return 200, walk_week(self.store, inst, time.time(), offset), {}
        if path == "/api/door-week" and req.method == "GET":
            from .apps import door_week
            node = req.query.get("node", "").upper()
            if self.store.cookie(node) is None:
                return 404, {"error": "unknown cookie"}, {}
            return 200, door_week(self.store, node, time.time()), {}
        if path == "/api/meta" and req.method == "GET":
            mother = self.hub.mother
            return 200, {"mother": {"serial": mother["serial"], "name": self.hub.mother_name()} if mother else None}, {}
        if path == "/api/setup" and req.method == "GET":
            mother = self.hub.mother
            return 200, {"installed": {"serial": mother["serial"], "name": self.hub.mother_name()} if mother else None,
                         "refused": sorted(self.hub.refused),
                         "mothers": sorted(self.hub.setup.values(), key=lambda e: -e["last"]),
                         "public_address": self.settings.public_address,
                         "library": bool(self.settings.library_dir), "now": time.time()}, {}
        if path == "/api/alerts" and req.method == "GET":
            from .alerts import RULES
            alerts = self.hub.alerts
            settings = alerts.settings()
            # general rules are set here; the rules of an application are set on each installation
            rules = [alerts.public_rule(r, settings[r.id]) for r in RULES if r.app is None]
            installs = [{**self._installation_summary(i), "rules": alerts.installation_rules(i)}
                        for i in self.store.installations()]
            return 200, {"rules": rules, "installations": installs, "phone": alerts.phone, "sounds": self.hub.all_sounds(),
                         **alerts.listing()}, {}
        if path == "/api/apps" and req.method == "GET":
            from .alerts import RULES
            installs = self.store.installations()
            catalog = [{"id": a, "installed": any(i["app"] == a for i in installs),
                        "cookies": [i["node"] for i in installs if i["app"] == a],
                        "installations": [self._installation_summary(i) for i in installs if i["app"] == a],
                        "rules": [r.id for r in RULES if r.app == a]} for a in APPS if a != "none"]
            return 200, {"apps": catalog, "cookies": self._cookie_choices(), "colors": COLORS}, {}
        if path == "/api/installation" and req.method == "GET":
            try:
                inst = self.store.installation(int(req.query.get("id", "")))
            except ValueError:
                inst = None
            if inst is None:
                return 404, {"error": "unknown installation"}, {}
            return 200, {"installation": self._installation_summary(inst), "rules": self.hub.alerts.installation_rules(inst),
                         "cookies": self._cookie_choices(), "colors": COLORS, "sounds": self.hub.all_sounds()}, {}
        if path == "/api/alerts/unread" and req.method == "GET":
            unread = self.hub.alerts.listing()["banner"]
            return 200, {"count": len(unread), "alerts": unread[:20]}, {}
        if path == "/api/alerts/feed" and req.method == "GET":
            try:
                after = float(req.query.get("after", "0"))
            except ValueError:
                after = 0
            return 200, {"now": time.time(), "alerts": self.hub.alerts.feed(after)}, {}
        if path == "/api/traffic" and req.method == "GET":
            try:
                after = float(req.query.get("after", "0"))
            except ValueError:
                after = 0
            try:
                rfx_after = float(req.query.get("rfx_after", "0"))
            except ValueError:
                rfx_after = 0
            rfx = self.hub.rfx
            return 200, {"traffic": [t for t in self.hub.traffic if t["ts"] > after],
                         "events": self.store.recent_events(50),
                         "rfx": None if rfx is None else {"status": rfx.status(),
                                                          "packets": [x for x in rfx.raw if x["ts"] > rfx_after]}}, {}
        if path == "/api/command" and req.method == "POST":
            data = req.json()
            try:
                result = await self.hub.command(str(data.get("name", "")), data.get("args") or {})
            except CommandError as exc:
                return 400, {"error": str(exc)}, {}
            return 200, {"ok": True, **result}, {}
        if path == "/api/raw" and req.method == "POST":
            message = req.json().get("message")
            if not isinstance(message, (dict, str)):
                return 400, {"error": "message must be a JSON object or a string"}, {}

            def build(serial):
                if isinstance(message, dict) and message.get("type") == "gateway":
                    return {**message, "auth": serial}
                return message
            return 200, {"ok": True, "applied": await self.hub.broadcast(build)}, {}
        return 404, {"error": "not found"}, {}

    def status(self) -> dict:
        now = time.time()
        live = {c.session.serial for c in self.hub.connections if c.session.serial}
        mothers = [{**m, "connected": m["serial"] in live} for m in self.store.mothers()]
        return {
            "station": {"version": __version__, "now": now, "public_address": self.settings.public_address},
            "mother": {"connected": bool(live), "mothers": mothers, "look": self.hub.look, "name": self._mother_name(mothers),
                       "alarms": self.hub.alarms, "ringing": self.hub.alarm_ringing, "sounds": self.hub.all_sounds(),
                       "starting": self.hub.starting(),
                       "library_sounds": library.available(self.settings.library_dir, "sound")},
            "cookies": [card(self.store, c, now) for c in self.store.cookies()],
            "alerts": self.hub.alerts.listing(now)["banner"],
            "apps": APPS,
            "installations": [self._installation_summary(i) for i in self.store.installations()],
            "colors": COLORS,
            "outages": self.hub.outages(now - 2 * 86400),
        }

    def _cookie_name(self, node: str) -> str:
        c = self.store.cookie(node)
        return (c["nickname"] or c["printed_name"] or node) if c else node

    def _installation_summary(self, inst: dict) -> dict:
        from .apps import APP_PARAMS, app_params
        return {"id": inst["id"], "app": inst["app"], "node": inst["node"], "title": inst["title"],
                "paused": inst["paused"], "cookie_name": self._cookie_name(inst["node"]),
                "name": inst["title"] or self._cookie_name(inst["node"]),
                "params": app_params(inst) if inst["app"] in APP_PARAMS else None}

    def _cookie_choices(self) -> list:
        return [{"node": c["node"], "name": c["nickname"] or c["printed_name"] or c["node"],
                 "printed_name": c["printed_name"], "color": c["color"], "apps": self.store.cookie_apps(c["node"])}
                for c in self.store.cookies()]

    def _mother_name(self, mothers: list) -> str:
        return self.hub.mother_name()

    def _login(self, req: Request):
        if not self.sessions.configured:
            return 503, {"error": "no password configured"}, {}
        if self.sessions.throttled():
            return 429, {"error": "too many attempts, wait a few minutes"}, {}
        token = self.sessions.login(str(req.json().get("password", "")))
        if not token:
            return 401, {"error": "wrong password"}, {}
        cookie = f"{COOKIE_NAME}={token}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Strict"
        if req.secure:
            cookie += "; Secure"
        return 200, {"ok": True}, {"Set-Cookie": cookie}

    # --- files -----------------------------------------------------------------------------------

    def _file(self, path: Path):
        if not path.is_file():
            return 404, {"error": "not found"}, {}
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind in ("application/javascript", "application/json"):
            kind += "; charset=utf-8"
        return 200, (path.read_bytes(), kind), {}

    def _static(self, name: str):
        if not re.fullmatch(r"[a-z0-9_\-]+\.(css|js|svg|png|ico)", name):
            return 404, {"error": "not found"}, {}
        return self._file(WEB_DIR / "static" / name)

    def _library_file(self, folder: str, name: str):
        item, _ = name.rsplit(".", 1)
        found = library.find(self.settings.library_dir, folder, item)
        if found is None and folder == "sound" and item in library.custom_sounds(self.settings.data_dir):
            custom = library.custom_dir(self.settings.data_dir) / f"{item}.wav"
            found = custom if custom.is_file() else None
        if found is None or not name.endswith(library.KINDS[folder][0]):
            return 404, {"error": "not in the library"}, {}
        return self._file(found)
