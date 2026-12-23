"""Settings, read from a TOML file and overridable by MOTHER_STATION_* environment variables."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path

DEFAULT_CONFIG_FILE = Path("/etc/mother-station/config.toml")
LOCAL_CONFIG_FILE = Path("config.toml")

try:   # Python 3.11+
    import tomllib
except ImportError:   # Python 3.9 and 3.10: our settings file only needs flat "key = value" lines
    tomllib = None

_LINE = re.compile(r"""^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*("(?:[^"\\]|\\.)*"|'[^']*'|[^#]*?)\s*(?:#.*)?$""")


def parse_simple_toml(text: str) -> dict:
    """Read the flat subset of TOML used by config.toml: strings, integers and booleans."""
    values: dict = {}
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _LINE.match(line)
        if not match:
            raise ValueError(f"config line {number} not understood: {stripped}")
        key, raw = match.groups()
        if raw.startswith('"'):
            value = raw[1:-1].encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")
        elif raw.startswith("'"):
            value = raw[1:-1]
        elif raw in ("true", "false"):
            value = raw == "true"
        elif re.fullmatch(r"[+-]?\d+", raw):
            value = int(raw)
        else:
            raise ValueError(f"config line {number}: unsupported value {raw!r}")
        values[key] = value
    return values


@dataclass
class Settings:
    # Where the HTTP/WebSocket server listens. A Mother calls port 80 unless told otherwise (serverPort;
    # mother-rebirth --to ADDRESS:PORT). The Mothers always use plain HTTP on this port.
    host: str = "0.0.0.0"
    port: int = 80
    # Web interface in HTTPS on this port (e.g. 443), needed by browsers for the microphone. 0: no HTTPS.
    # When set, a browser that opens the plain port is sent to HTTPS; the Mothers stay on `port`.
    https_port: int = 0
    # Certificate and key for HTTPS (e.g. from your own authority or `tailscale cert`). Empty: the station
    # makes its own self-signed certificate in data_dir/tls/.
    tls_cert: Path | None = None
    tls_key: Path | None = None
    # Address announced to Mothers as their server (stored in the Mother's memory as serverUrl).
    # Leave empty to keep whatever the Mother already uses.
    public_address: str = ""
    # Folder holding the database, the password file and the log.
    data_dir: Path = field(default_factory=lambda: Path("./data"))
    # Optional folder with a sound/animation library served to factory-reset Mothers.
    # Mother station ships no sounds; see docs/library.md.
    library_dir: Path | None = None
    # Network used to set up blank Mothers (the setup interface of the station), e.g. "192.168.50."
    setup_network_prefix: str = "192.168.50."
    setup_address: str = "192.168.50.1"
    # Interval, in seconds, between two state reports of the Mother.
    state_frequency: int = 180
    # Language of the interface when the browser gives no preference: "fr" or "en".
    default_language: str = "fr"
    log_level: str = "INFO"
    # mother-hub: its address (e.g. "https://hub.example.com"). Set here, never typed in the interface.
    hub_url: str = ""
    # mother-hub: certificate (or authority) to trust for the hub's https, e.g. the development
    # certificate of mother-hub ("../mother-hub/docker/certs/hub.crt"). Empty: the system's authorities.
    hub_ca_file: Path | None = None
    # mother-hub over plain http, on this computer or the local network only. Never in production.
    hub_allow_http: bool = False
    # RFXCOM RFXtrx433 receiver for 433 MHz sensors (Oregon, OWL…): its device, e.g. "/dev/ttyUSB0" or
    # "/dev/cu.usbserial-A1Y075WB", or "auto" to find it. Empty: no receiver.
    rfxcom_port: str = ""

    @property
    def database(self) -> Path:
        return self.data_dir / "mother-station.db"

    @property
    def password_file(self) -> Path:
        return self.data_dir / "password"

    @property
    def log_file(self) -> Path:
        return self.data_dir / "mother-station.log"


def _convert(kind, value):
    if value is None or value == "":
        return None if "None" in str(kind) else value
    text = str(kind)
    if "bool" in text:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if "int" in text:
        return int(value)
    if "Path" in text:
        return Path(value).expanduser()
    return str(value)


def load_settings(config_file: str | os.PathLike | None = None, env: dict | None = None) -> Settings:
    """Build settings from defaults, then the TOML file (if any), then environment variables."""
    env = os.environ if env is None else env
    values: dict = {}
    chosen = config_file or env.get("MOTHER_STATION_CONFIG")
    # a config.toml in the folder the station is started from (development, Mac) comes before /etc
    path = Path(chosen) if chosen else (LOCAL_CONFIG_FILE if LOCAL_CONFIG_FILE.is_file() else DEFAULT_CONFIG_FILE)
    if path.is_file():
        if tomllib is not None:
            with path.open("rb") as handle:
                values.update(tomllib.load(handle))
        else:
            values.update(parse_simple_toml(path.read_text(encoding="utf-8")))
    settings = Settings()
    for f in fields(Settings):
        raw = env.get(f"MOTHER_STATION_{f.name.upper()}", values.get(f.name))
        if raw is not None:
            setattr(settings, f.name, _convert(f.type, raw))
    if settings.default_language not in ("fr", "en"):
        settings.default_language = "en"
    return settings
