"""The web interface in HTTPS on a second port; the Mothers stay on plain HTTP."""

from __future__ import annotations

import asyncio
import json
import socket
import ssl
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from mother_station import tls
from mother_station.auth import write_password
from mother_station.config import Settings, parse_simple_toml
from mother_station.server import Station
from mother_station.simulator import SimulatedMother

PASSWORD = "test password"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HttpsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        library = data / "library"
        (library / "sound").mkdir(parents=True)
        (library / "animation").mkdir(parents=True)
        (library / "sound" / "wakeup.wav").write_bytes(b"RIFF....WAVE")
        write_password(data / "password", PASSWORD)
        self.settings = Settings(host="127.0.0.1", port=0, https_port=free_port(), public_address="192.168.0.10",
                                 data_dir=data, library_dir=library)
        self.station = Station(self.settings)
        await self.station.start()
        self.port = self.station.server.sockets[0].getsockname()[1]
        self.insecure = ssl.create_default_context()
        self.insecure.check_hostname = False
        self.insecure.verify_mode = ssl.CERT_NONE
        self.tasks = []

    async def asyncTearDown(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.sleep(0.2)              # the station sees the Mother leave before it stops
        await self.station.stop()
        self.station.store.close()
        self.tmp.cleanup()

    def _open(self, url, method="GET", body=None, headers=None):
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=self.insecure))
        try:
            with opener.open(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    async def call(self, *args, **kwargs):
        return await asyncio.to_thread(self._open, *args, **kwargs)

    async def test_browser_on_the_plain_port_goes_to_https(self):
        status, headers, _ = await self.call(f"http://127.0.0.1:{self.port}/objects?x=1")
        self.assertEqual(status, 302)
        self.assertEqual(headers["Location"], f"https://127.0.0.1:{self.settings.https_port}/objects?x=1")

    async def test_mother_library_stays_on_the_plain_port(self):
        status, _, body = await self.call(f"http://127.0.0.1:{self.port}/library/sound/wakeup.wav")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"RIFF....WAVE")

    async def test_mother_connects_on_the_plain_port(self):
        mother = SimulatedMother("MO0004A3FF1234", cookies=1, speed=50, seed=1)
        await mother.connect("127.0.0.1", self.port)
        self.tasks.append(asyncio.create_task(mother.listen()))
        await asyncio.wait_for(mother.ready.wait(), 5)

    async def test_interface_in_https_with_a_secure_cookie(self):
        base = f"https://127.0.0.1:{self.settings.https_port}"
        status, _, _ = await self.call(base + "/login")
        self.assertEqual(status, 200)
        status, headers, _ = await self.call(base + "/api/login", "POST", {"password": PASSWORD},
                                             {"X-Requested-With": "mother-station"})
        self.assertEqual(status, 200)
        self.assertIn("; Secure", headers["Set-Cookie"])

    async def test_own_certificate(self):
        cert = self.settings.data_dir / "tls" / "station.crt"
        key = self.settings.data_dir / "tls" / "station.key"
        self.assertTrue(cert.exists())
        self.assertEqual(key.stat().st_mode & 0o077, 0)                 # the key is private
        names, ips = tls.station_names(self.settings)
        self.assertIn("192.168.0.10", ips)
        self.assertTrue(tls._covers(cert, names, ips))
        before = tls.fingerprint(cert)
        tls.certificate_files(self.settings)                           # still good: kept
        self.assertEqual(tls.fingerprint(cert), before)
        self.settings.public_address = "192.168.0.20"                  # a new address: made again
        tls.certificate_files(self.settings)
        self.assertNotEqual(tls.fingerprint(cert), before)


class SettingsTest(unittest.TestCase):
    def test_cert_and_key_go_together(self):
        with self.assertRaises(ValueError):
            tls.certificate_files(Settings(tls_cert=Path("a.crt")))

    def test_config_lines(self):
        values = parse_simple_toml('port = 8080\nhttps_port = 443\n')
        self.assertEqual((values["port"], values["https_port"]), (8080, 443))


if __name__ == "__main__":
    unittest.main()
