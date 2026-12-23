"""HTTPS for the web interface: the station's certificate and the TLS context.

The Mothers keep plain HTTP on `port` (their firmware speaks no TLS). The web interface can be served in
HTTPS on `https_port`, which browsers require for the microphone (recording a sound). Without `tls_cert`
and `tls_key`, the station makes its own self-signed certificate in `data_dir/tls/` for its names and
addresses: the browser warns once, and the fingerprint written in the log lets you check it is this one.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import logging
import os
import shutil
import socket
import ssl
import subprocess
from pathlib import Path

from .config import Settings

log = logging.getLogger("mother_station")

VALID_DAYS = 825          # the longest validity browsers accept for a server certificate
RENEW_DAYS = 30           # made again when it expires within this many days


def station_names(settings: Settings) -> tuple[list[str], list[str]]:
    """(host names, IP addresses) the certificate must cover."""
    host = socket.gethostname().split(".")[0].lower() or "mother-station"
    names = sorted({host, f"{host}.local", "localhost"})
    ips = {"127.0.0.1"}
    for candidate in (settings.public_address, settings.host):
        try:
            if candidate and not ipaddress.ip_address(candidate).is_unspecified:
                ips.add(str(ipaddress.ip_address(candidate)))
        except ValueError:
            if candidate and candidate not in names:
                names.append(candidate.lower())
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))      # no packet is sent: this only picks the main address
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return names, sorted(ips)


def _covers(cert: Path, names: list[str], ips: list[str]) -> bool:
    """True when the certificate exists, is not about to expire and covers every name and address."""
    try:
        info = ssl._ssl._test_decode_cert(str(cert))      # standard library, no extra module
    except (OSError, ssl.SSLError, ValueError):
        return False
    expires = dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(info["notAfter"]), dt.timezone.utc)
    if expires - dt.datetime.now(dt.timezone.utc) < dt.timedelta(days=RENEW_DAYS):
        return False
    have = {(kind, value.strip()) for kind, value in info.get("subjectAltName", ())}
    return all(("DNS", n) in have for n in names) and all(("IP Address", i) in have for i in ips)


def _make_with_cryptography(cert: Path, key: Path, names: list[str], ips: list[str]) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Mother station")])
    now = dt.datetime.now(dt.timezone.utc)
    alt = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    certificate = (x509.CertificateBuilder()
                   .subject_name(subject).issuer_name(subject)
                   .public_key(private.public_key())
                   .serial_number(x509.random_serial_number())
                   .not_valid_before(now - dt.timedelta(days=1))
                   .not_valid_after(now + dt.timedelta(days=VALID_DAYS))
                   .add_extension(x509.SubjectAlternativeName(alt), critical=False)
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                   .sign(private, hashes.SHA256()))
    _write_key(key, private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))


def _make_with_openssl(cert: Path, key: Path, names: list[str], ips: list[str]) -> None:
    alt = ",".join([f"DNS:{n}" for n in names] + [f"IP:{i}" for i in ips])
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-keyout", str(key), "-out", str(cert), "-days", str(VALID_DAYS),
                    "-subj", "/CN=Mother station", "-addext", f"subjectAltName={alt}",
                    "-addext", "basicConstraints=critical,CA:FALSE",
                    "-addext", "extendedKeyUsage=serverAuth"],
                   check=True, capture_output=True)
    os.chmod(key, 0o600)


def _write_key(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def certificate_files(settings: Settings) -> tuple[Path, Path]:
    """The certificate and key to use: the configured ones, or the station's own (made when needed)."""
    if settings.tls_cert or settings.tls_key:
        if not (settings.tls_cert and settings.tls_key):
            raise ValueError("tls_cert and tls_key go together: set both, or neither")
        return settings.tls_cert, settings.tls_key
    folder = settings.data_dir / "tls"
    cert, key = folder / "station.crt", folder / "station.key"
    names, ips = station_names(settings)
    if key.exists() and _covers(cert, names, ips):
        return cert, key
    folder.mkdir(parents=True, exist_ok=True)
    try:
        _make_with_cryptography(cert, key, names, ips)
    except ImportError:
        if not shutil.which("openssl"):
            raise RuntimeError("cannot make the https certificate: install python3-cryptography or openssl, "
                               "or set tls_cert and tls_key") from None
        _make_with_openssl(cert, key, names, ips)
    log.info("New https certificate for %s", ", ".join(names + ips))
    return cert, key


def fingerprint(cert: Path) -> str:
    """SHA-256 fingerprint, as browsers show it in the certificate details."""
    der = ssl.PEM_cert_to_DER_cert(cert.read_text())
    digest = hashlib.sha256(der).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def server_context(settings: Settings) -> tuple[ssl.SSLContext, Path]:
    cert, key = certificate_files(settings)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert), str(key))
    return context, cert
