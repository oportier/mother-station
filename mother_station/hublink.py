"""Link with mother-hub: pairing, check-in, encrypted automatic backups.

The station always calls the hub (no port to open), over https: the hub's certificate is checked
against the system's authorities, or against `hub_ca_file` (mother-hub's development certificate).
Plain http needs `hub_allow_http = true` and stays limited to the local network. Pairing uses a one-time key shown by the hub; the
hub then gives the station a token of its own, kept in `hub.json` (readable by the station only).

Backups are encrypted here, before leaving the station, exactly as mother-hub's browser code does
(PBKDF2-SHA256 + AES-256-GCM, additional data "mother-hub/backup/v1"), so that the owner can decrypt
them in the hub with their passphrase. The passphrase is not kept: only the key derived from it, in
`hub-key.json`. AES-GCM needs the `cryptography` package (Raspberry Pi OS: `sudo apt install
python3-cryptography`); without it, the link works but backups are off.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import __version__, backup

log = logging.getLogger("mother_station.hub")

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:   # optional dependency
    AESGCM = None

ALGORITHM = "PBKDF2-SHA256/AES-256-GCM"
ITERATIONS = 600_000
CONTEXT = b"mother-hub/backup/v1"
CHECK_EVERY = 15 * 60
TIMEOUT = 20
MIN_PASSPHRASE = 10


class HubError(Exception):
    """A call to mother-hub failed; the message is safe to show."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def check_url(url: str, allow_http: bool = False) -> str:
    """The hub's base URL. https is required; plain http only when the station's settings allow it
    (hub_allow_http, development), and then only for this computer or the local network."""
    url = (url or "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.query or parts.fragment:
        raise HubError("invalid address of mother-hub")
    if parts.scheme == "http":
        if not allow_http:
            raise HubError("mother-hub must be reached over https")
        host = parts.hostname
        try:
            local = host == "localhost" or ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host.endswith(".local")
        if not local:
            raise HubError("mother-hub must be reached over https")
    return url


def tls_context(ca_file=None) -> ssl.SSLContext:
    """Certificate checks for https: the system's authorities, or the given certificate/authority file
    (the development certificate of mother-hub). Hostname and certificate are always verified."""
    if ca_file:
        path = Path(ca_file)
        if not path.is_file():
            raise HubError(f"certificate file not found: {path}")
        return ssl.create_default_context(cafile=str(path))
    return ssl.create_default_context()


def encrypt(plain: bytes, key: bytes, salt: bytes, iterations: int) -> dict:
    """Same format as mother-hub's browser code (public/js/backup-crypto.js)."""
    if AESGCM is None:
        raise HubError("the cryptography package is missing")
    iv = secrets.token_bytes(12)
    sealed = AESGCM(key).encrypt(iv, plain, CONTEXT)
    b64 = lambda b: base64.b64encode(b).decode()
    return {"algorithm": ALGORITHM, "iterations": iterations, "salt": b64(salt), "iv": b64(iv), "ciphertext": b64(sealed)}


def decrypt(payload: dict, key: bytes) -> bytes:
    """For tests and future restores from the hub."""
    raw = lambda k: base64.b64decode(payload[k])
    return AESGCM(key).decrypt(raw("iv"), raw("ciphertext"), CONTEXT)


def derive_key(passphrase: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode(), salt, iterations, dklen=32)


def _write_private(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class HubLink:
    def __init__(self, settings, store, hub):
        self.settings = settings
        self.store = store
        self.hub = hub
        self.path = Path(settings.data_dir) / "hub.json"
        self.key_path = Path(settings.data_dir) / "hub-key.json"
        self._busy: asyncio.Lock | None = None   # created in the event loop (Python 3.9)

    # --- state -----------------------------------------------------------------------------------

    def _load(self, path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _mtime(path: Path) -> float | None:
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    @property
    def link(self) -> dict:
        return self._load(self.path)

    def _save(self, **values) -> dict:
        data = {**self.link, **values}
        _write_private(self.path, data)
        return data

    def public(self) -> dict:
        """What the interface may show (never the token or the key)."""
        link = self.link
        key = self._load(self.key_path)
        auto = link.get("backup") or {}
        return {
            "linked": bool(link.get("token")),
            "url": str(getattr(self.settings, "hub_url", "") or "") or link.get("url", ""),
            "url_configured": bool(str(getattr(self.settings, "hub_url", "") or "").strip()),
            "account": link.get("account", ""),
            "station_name": link.get("station_name", ""),
            "paired_at": link.get("paired_at"),
            "last_check": link.get("last_check"),
            "last_error": link.get("last_error", ""),
            "revoked": bool(link.get("revoked")),
            "mother": link.get("mother"),
            "crypto": AESGCM is not None,
            "allow_http": bool(getattr(self.settings, "hub_allow_http", False)),
            "ca_file": str(getattr(self.settings, "hub_ca_file", "") or ""),
            "passphrase_set": bool(key.get("key")),
            "passphrase_set_at": key.get("created") or (self._mtime(self.key_path) if key.get("key") else None),
            "backup": {"enabled": bool(auto.get("enabled", True)), "hour": int(auto.get("hour", 3)),
                       "last": auto.get("last"), "last_error": auto.get("last_error", "")},
        }

    # --- HTTP ------------------------------------------------------------------------------------

    def _check_url(self, url: str) -> str:
        return check_url(url, bool(getattr(self.settings, "hub_allow_http", False)))

    def base_url(self) -> str:
        """mother-hub's address, from the settings (hub_url in config.toml)."""
        url = str(getattr(self.settings, "hub_url", "") or "").strip()
        if not url:
            raise HubError("the address of mother-hub is not set (hub_url in config.toml)")
        return self._check_url(url)

    def _call(self, method: str, url: str, body: dict | None = None, token: str | None = None) -> dict:
        self._check_url(url)   # also for an existing link: http stops working once it is not allowed
        context = tls_context(getattr(self.settings, "hub_ca_file", None)) if url.startswith("https:") else None
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json", "Accept": "application/json",
            "User-Agent": f"mother-station/{__version__}", "X-Station-Version": __version__})
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT, context=context) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                message = json.loads(exc.read() or b"{}").get("error") or exc.reason
            except ValueError:
                message = exc.reason
            raise HubError(str(message), exc.code) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise HubError(f"certificate of mother-hub not trusted ({reason.verify_message}); "
                               "set hub_ca_file in config.toml for a development certificate") from None
            raise HubError(f"mother-hub unreachable ({reason})") from None

    async def _run(self, *args, **kwargs) -> dict:
        return await asyncio.get_running_loop().run_in_executor(None, lambda: self._call(*args, **kwargs))

    def _station(self) -> dict:
        """The station as mother-hub knows it: named after its Mother, identified by her serial number
        (None before she is installed). Pairing a new installation with the same Mother takes the
        station over in mother-hub, with its backups."""
        mothers = self.store.mothers()[:1]   # a station manages one Mother
        name = self.hub.mother_name() if self.hub else ((mothers[0]["nickname"] if mothers else "") or "")
        return {"name": name or "Mother station", "mother": mothers[0]["serial"] if mothers else None}

    def _linked_url(self, link: dict) -> str:
        """The configured address; the one saved at pairing if none is configured any more."""
        try:
            return self.base_url()
        except HubError:
            return link["url"]

    def _info(self) -> dict:
        """What mother-hub may show about the station: counts and the Mother's state, no event."""
        mothers = self.store.mothers()[:1]
        mother = mothers[0] if mothers else None
        connected = bool(self.hub and mother and any(c.session.serial == mother["serial"] for c in self.hub.connections))
        return {
            "cookies": len(self.store.cookies()),
            "apps": len(self.store.installations()),
            "mother": {"id": mother["serial"], "firmware": mother["firmware"], "connected": connected,
                       "last_seen": int(mother["last_seen"]) if mother["last_seen"] else None} if mother else None,
        }

    # --- pairing ---------------------------------------------------------------------------------

    @staticmethod
    def _code(code: str) -> str:
        code = (code or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9 -]{16,40}", code):
            raise HubError("invalid pairing key")
        return code

    async def preview(self, code: str) -> dict:
        """Step 1: checks the key and tells which account it belongs to (the key is not used)."""
        url = self.base_url()
        data = await self._run("POST", f"{url}/api/station/pair/preview", {"code": self._code(code)})
        return {"url": url, "account": data.get("account", {}).get("name", "")}

    async def pair(self, code: str) -> dict:
        """Step 2, after the owner confirmed: uses the key, keeps the token. The station is named after
        its Mother."""
        url = self.base_url()
        station = self._station()
        name = station["name"]
        data = await self._run("POST", f"{url}/api/station/pair", {
            "code": self._code(code), "station": {**station, "version": __version__}})
        token = data.get("token")
        if not isinstance(token, str) or not token.startswith("mhs_"):
            raise HubError("unexpected answer from mother-hub")
        self._save(url=url, token=token, station_name=name, account=data.get("account", {}).get("name", ""),
                   paired_at=time.time(), last_check=time.time(), last_error="", revoked=False,
                   mother=(data.get("station") or {}).get("mother"))
        log.info("%s mother-hub %s (%s)", "took over its station in" if data.get("resumed") else "linked to", url, name)
        return self.public()

    async def unlink(self) -> dict:
        link = self.link
        if link.get("token") and not link.get("revoked"):
            try:
                await self._run("DELETE", f"{self._linked_url(link)}/api/station", token=link["token"])
            except HubError as exc:
                if exc.status not in (401, 403):
                    log.warning("mother-hub did not confirm the unlinking: %s", exc)
        for path in (self.path, self.key_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        log.info("unlinked from mother-hub")
        return self.public()

    # --- check-in --------------------------------------------------------------------------------

    async def check(self) -> dict:
        link = self.link
        if not link.get("token"):
            return self.public()
        try:
            station = self._station()
            data = await self._run("PUT", f"{self._linked_url(link)}/api/station",
                                   {"station": {**station, "info": self._info()}}, token=link["token"])
            self._save(last_check=time.time(), last_error="", revoked=False, account=data.get("account", {}).get("name", ""),
                       mother=(data.get("station") or {}).get("mother"), station_name=station["name"])
        except HubError as exc:
            revoked = exc.status == 401
            self._save(last_error=str(exc), revoked=revoked)
            if revoked:
                log.warning("mother-hub no longer knows this station: link revoked")
        return self.public()

    # --- backups ---------------------------------------------------------------------------------

    async def set_passphrase(self, passphrase: str) -> dict:
        if not isinstance(passphrase, str) or len(passphrase) < MIN_PASSPHRASE:
            raise HubError(f"the passphrase needs at least {MIN_PASSPHRASE} characters")
        salt = secrets.token_bytes(16)
        key = await asyncio.get_running_loop().run_in_executor(None, derive_key, passphrase, salt, ITERATIONS)
        _write_private(self.key_path, {"salt": base64.b64encode(salt).decode(), "iterations": ITERATIONS,
                                       "key": base64.b64encode(key).decode(), "created": time.time()})
        return self.public()

    def set_schedule(self, enabled=None, hour=None) -> dict:
        auto = dict(self.link.get("backup") or {})
        if enabled is not None:
            auto["enabled"] = bool(enabled)
        if hour is not None:
            if not isinstance(hour, int) or not 0 <= hour <= 23:
                raise HubError("hour: 0 to 23")
            auto["hour"] = hour
        self._save(backup=auto)
        return self.public()

    async def backup_now(self, label: str = "") -> dict:
        if self._busy is None:
            self._busy = asyncio.Lock()
        async with self._busy:
            link = self.link
            if not link.get("token") or link.get("revoked"):
                raise HubError("this station is not linked to mother-hub")
            key = self._load(self.key_path)
            if not key.get("key"):
                raise HubError("choose the backup passphrase first")
            plain = json.dumps(backup.export_config(self.store), ensure_ascii=False).encode()
            sealed = encrypt(plain, base64.b64decode(key["key"]), base64.b64decode(key["salt"]), int(key["iterations"]))
            sealed["label"] = (label or "automatique")[:120]
            auto = dict(link.get("backup") or {})
            try:
                await self._run("POST", f"{self._linked_url(link)}/api/station/backups", sealed, token=link["token"])
            except HubError as exc:
                auto["last_error"] = str(exc)
                self._save(backup=auto, revoked=exc.status == 401 or link.get("revoked", False))
                raise
            auto.update(last=time.time(), last_error="")
            self._save(backup=auto)
            log.info("encrypted backup sent to mother-hub (%d bytes)", len(plain))
            return self.public()

    def _backup_due(self, now: float) -> bool:
        state = self.public()
        auto = state["backup"]
        if not (state["linked"] and not state["revoked"] and state["crypto"] and state["passphrase_set"] and auto["enabled"]):
            return False
        local = dt.datetime.fromtimestamp(now)
        return local.hour >= auto["hour"] and (not auto["last"] or now - auto["last"] > 20 * 3600)

    async def loop(self) -> None:
        """Check in every 15 minutes; send the nightly backup once a day after the chosen hour."""
        await asyncio.sleep(10)
        while True:
            try:
                if self.link.get("token"):
                    await self.check()
                    if self._backup_due(time.time()):
                        await self.backup_now("automatique")
            except HubError as exc:
                log.warning("mother-hub: %s", exc)
            except Exception:   # never stop the station because of the hub
                log.exception("mother-hub link")
            await asyncio.sleep(CHECK_EVERY)
