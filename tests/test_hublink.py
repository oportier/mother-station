"""Link with mother-hub, against a small fake hub (HTTP on localhost)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import ssl
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from mother_station import hublink
from mother_station.store import Store

KEY = "MH-ABCD-EFGH-JKMN-PQRS"


class FakeHub(BaseHTTPRequestHandler):
    state: dict = {}

    def log_message(self, *args):
        pass

    def _answer(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def _authorized(self):
        return self.headers.get("Authorization") == "Bearer " + self.state.get("token", "-")

    def do_POST(self):
        body = self._body()
        if self.path == "/api/station/pair/preview":
            return self._answer(200 if body.get("code") == KEY else 404, {"account": {"name": "Léa M."}})
        if self.path == "/api/station/pair":
            if body.get("code") != KEY:
                return self._answer(404, {"error": "invalid or expired key"})
            self.state["token"] = "mhs_" + "t" * 43
            self.state["paired"] = body
            if body["station"].get("mother") == "MO-OTHER":
                return self._answer(409, {"error": "this Mother is registered in another account"})
            return self._answer(201, {"token": self.state["token"], "account": {"name": "Léa M."}, "resumed": False,
                                      "station": {"id": 1, **body["station"]}})
        if self.path == "/api/station/backups":
            if not self._authorized():
                return self._answer(401, {"error": "unknown or revoked station"})
            self.state.setdefault("backups", []).append(body)
            return self._answer(201, {"id": 1})
        self._answer(404, {})

    def do_GET(self):
        if self.path == "/api/station/status":
            if not self._authorized():
                return self._answer(401, {"error": "unknown or revoked station"})
            return self._answer(200, {"account": {"name": "Léa M."}, "station": {"id": 1, "name": "Rose", "mother": "MO1"}})
        self._answer(404, {})

    def do_PUT(self):
        body = self._body()
        self.state["put"] = body
        if self.path != "/api/station":
            return self._answer(404, {})
        self._answer(200 if self._authorized() else 401, {"account": {"name": "Léa M."}, "station": {"id": 1, **body["station"]}})

    def do_DELETE(self):
        self.state.pop("token", None)
        self._answer(200, {"unlinked": True})


class HubLinkTest(unittest.TestCase):
    def setUp(self):
        FakeHub.state = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeHub)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(":memory:")
        self.store.mother_seen("MO1", "1.0", "192.168.0.9")
        self.store.update_mother("MO1", "Rose")
        # the fake hub speaks plain http: allowed here as in development
        self.link = hublink.HubLink(SimpleNamespace(data_dir=self.tmp.name, hub_allow_http=True, hub_ca_file=None, hub_url=self.url),
                                    self.store, None)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def run_async(self, coro):
        return asyncio.run(coro)

    def test_urls(self):
        self.assertEqual(hublink.check_url("https://hub.example.com/"), "https://hub.example.com")
        with self.assertRaises(hublink.HubError):
            hublink.check_url("http://localhost:8000")          # https by default
        for ok in ("http://localhost:8000", "http://127.0.0.1:8000", "http://192.168.0.10:8000", "http://mac.local"):
            hublink.check_url(ok, allow_http=True)
        for bad in ("http://hub.example.com", "ftp://x", "https://", "https://hub.example.com/?a=1", ""):
            with self.assertRaises(hublink.HubError):
                hublink.check_url(bad, allow_http=True)

    def test_address_comes_from_the_settings(self):
        self.link.settings.hub_url = ""
        with self.assertRaises(hublink.HubError) as caught:
            self.run_async(self.link.preview(KEY))
        self.assertIn("hub_url", str(caught.exception))
        self.assertFalse(self.link.public()["url_configured"])

    def test_existing_http_link_stops_when_http_is_no_longer_allowed(self):
        self.run_async(self.link.pair(KEY))
        self.link.settings.hub_allow_http = False
        self.assertIn("https", self.run_async(self.link.check())["last_error"])

    @unittest.skipIf(not shutil.which("openssl"), "openssl not available")
    def test_https_with_the_development_certificate(self):
        """mother-hub's development certificate (same command as docker/php/entrypoint.sh)."""
        cert, key = os.path.join(self.tmp.name, "hub.crt"), os.path.join(self.tmp.name, "hub.key")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-days", "825", "-keyout", key, "-out", cert, "-subj", "/CN=mother-hub (development)",
                        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
                        "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                        "-addext", "keyUsage=critical,digitalSignature,keyCertSign",
                        "-addext", "extendedKeyUsage=serverAuth"], check=True, capture_output=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeHub)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"https://localhost:{server.server_address[1]}"
            strict = hublink.HubLink(SimpleNamespace(data_dir=self.tmp.name, hub_allow_http=False, hub_ca_file=None, hub_url=url), self.store, None)
            with self.assertRaises(hublink.HubError) as caught:
                self.run_async(strict.preview(KEY))
            self.assertIn("hub_ca_file", str(caught.exception), "an unknown certificate is refused")
            strict.settings.hub_ca_file = cert
            self.assertEqual(self.run_async(strict.preview(KEY))["account"], "Léa M.")
        finally:
            server.shutdown()
            server.server_close()

    def test_mother_of_another_account(self):
        self.store.db.execute("delete from mothers")
        self.store.mother_seen("MO-OTHER", "414", "192.168.0.9")
        with self.assertRaises(hublink.HubError) as caught:
            self.run_async(self.link.pair(KEY))
        self.assertEqual(caught.exception.status, 409)
        self.assertFalse(self.link.public()["linked"])

    def test_pairing_check_unlink(self):
        with self.assertRaises(hublink.HubError):
            self.run_async(self.link.preview("MH-0000-0000-0000-0000"))
        self.assertEqual(self.run_async(self.link.preview(KEY))["account"], "Léa M.")
        state = self.run_async(self.link.pair(KEY))
        self.assertTrue(state["linked"])
        self.assertNotIn("token", state, "the token never reaches the interface")
        paired = FakeHub.state["paired"]["station"]
        self.assertEqual((paired["name"], paired["mother"]), ("Rose", "MO1"), "named after its Mother, identified by her")
        self.assertEqual(state["mother"], "MO1")
        self.store.update_mother("MO1", "Capucine")
        self.assertEqual(stat.S_IMODE(os.stat(self.link.path).st_mode), 0o600)
        self.assertEqual(self.run_async(self.link.check())["last_error"], "")
        put = FakeHub.state["put"]
        self.assertEqual((put["station"]["name"], put["station"]["mother"]), ("Capucine", "MO1"))
        self.assertEqual(put["station"]["info"]["mother"]["id"], "MO1")
        self.assertEqual((put["station"]["info"]["cookies"], put["station"]["info"]["apps"]), (0, 0))

        FakeHub.state.pop("token")            # revoked from the hub
        state = self.run_async(self.link.check())
        self.assertTrue(state["revoked"])
        state = self.run_async(self.link.unlink())
        self.assertFalse(state["linked"])
        self.assertFalse(self.link.path.exists())

    @unittest.skipIf(hublink.AESGCM is None, "cryptography not installed")
    def test_encrypted_backup_matches_the_hub_format(self):
        self.run_async(self.link.pair(KEY))
        with self.assertRaises(hublink.HubError):
            self.run_async(self.link.backup_now())          # no passphrase yet
        with self.assertRaises(hublink.HubError):
            self.run_async(self.link.set_passphrase("court"))
        before = time.time()
        state = self.run_async(self.link.set_passphrase("une phrase secrète"))
        self.assertGreaterEqual(state["passphrase_set_at"], before, "the interface shows when it was chosen")
        self.assertEqual(stat.S_IMODE(os.stat(self.link.key_path).st_mode), 0o600)
        self.assertNotIn("une phrase", self.link.key_path.read_text())
        state = self.run_async(self.link.backup_now("essai"))
        self.assertTrue(state["backup"]["last"])

        sent = FakeHub.state["backups"][0]
        self.assertEqual((sent["algorithm"], sent["iterations"], sent["label"]), (hublink.ALGORITHM, 600_000, "essai"))
        self.assertEqual(len(base64.b64decode(sent["salt"])), 16)
        self.assertEqual(len(base64.b64decode(sent["iv"])), 12)
        # what the owner does in the hub: derive the key from the passphrase and the backup's salt
        key = hublink.derive_key("une phrase secrète", base64.b64decode(sent["salt"]), sent["iterations"])
        document = json.loads(hublink.decrypt(sent, key))
        self.assertEqual(document["format"], "mother-station-backup")
        self.assertEqual(document["mothers"][0]["nickname"], "Rose")

    def test_backup_schedule(self):
        self.assertFalse(self.link._backup_due(0), "not linked")
        with self.assertRaises(hublink.HubError):
            self.link.set_schedule(hour=24)
        self.assertEqual(self.link.set_schedule(enabled=False, hour=2)["backup"], {"enabled": False, "hour": 2, "last": None, "last_error": ""})


if __name__ == "__main__":
    unittest.main()
