"""Command line: `python -m mother_station [serve|passwd|import-legacy|simulate] ...`"""

from __future__ import annotations

import argparse
import asyncio
import errno
import getpass
import logging
import logging.handlers
import signal
import sys

from . import __version__
from .auth import write_password
from .config import load_settings


def setup_logging(settings) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    try:
        handlers.append(logging.handlers.RotatingFileHandler(settings.log_file, maxBytes=5_000_000, backupCount=3))
    except OSError as exc:
        print(f"warning: cannot write the log file: {exc}", file=sys.stderr)
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO), handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s")


async def serve(settings) -> None:
    from .server import Station
    station = Station(settings)
    await station.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()
    await station.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mother-station", description="Local server for Sen.se Mother hubs.")
    parser.add_argument("--config", help="path to a config.toml file")
    parser.add_argument("--version", action="version", version=f"mother-station {__version__}")
    sub = parser.add_subparsers(dest="command")
    srv = sub.add_parser("serve", help="run the station (default)")
    srv.add_argument("--port", type=int, help="HTTP port (default: config.toml, else 80; Mothers call port 80)")
    srv.add_argument("--host", help="listening address (default: 0.0.0.0, all interfaces)")
    sub.add_parser("passwd", help="set the password of the web interface")
    imp = sub.add_parser("import-legacy", help="import data from the 2026 prototype (mother.db, applications.json)")
    imp.add_argument("folder")
    imp.add_argument("--force", action="store_true", help="import again even if already done")
    sim = sub.add_parser("simulate", help="run a simulated Mother with cookies against a station")
    sim.add_argument("--host", default="127.0.0.1")
    sim.add_argument("--port", type=int, help="port of the station (default: the station's own setting)")
    sim.add_argument("--serial", default="MO0004A3000001")
    sim.add_argument("--cookies", type=int, default=4)
    sim.add_argument("--speed", type=float, default=1.0, help="speed factor for events (e.g. 10 = ten times faster)")
    sim.add_argument("--blank", action="store_true", help="behave like a factory-reset Mother")
    sim.add_argument("--duration", type=float, default=0, help="stop after this many seconds (0 = never)")
    args = parser.parse_args(argv)
    settings = load_settings(args.config)
    # command-line options come before config.toml and environment variables
    if getattr(args, "port", None) is not None and args.command != "simulate":
        settings.port = args.port
    if getattr(args, "host", None) and args.command not in ("simulate", None):
        settings.host = args.host
    if not 0 < settings.port < 65536:
        print(f"Invalid port: {settings.port}", file=sys.stderr)
        return 1

    if args.command == "passwd":
        first = getpass.getpass("New password for the web interface: ")
        if first != getpass.getpass("Repeat it: "):
            print("The two passwords differ.", file=sys.stderr)
            return 1
        try:
            write_password(settings.password_file, first)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"Password saved in {settings.password_file}. Restart the station to log out open sessions.")
        return 0
    if args.command == "import-legacy":
        from .legacy import import_legacy
        from .store import Store
        try:
            report = import_legacy(args.folder, Store(settings.database), force=args.force)
        except FileNotFoundError as exc:
            print(f"Import failed: {exc}", file=sys.stderr)
            return 1
        print(report)
        print(f"Data written to {settings.database.resolve()}")
        return 0
    if args.command == "simulate":
        from .simulator import run
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
        asyncio.run(run(args.host, args.port or settings.port, serial=args.serial, cookies=args.cookies, speed=args.speed,
                        blank=args.blank, duration=args.duration))
        return 0
    setup_logging(settings)
    try:
        asyncio.run(serve(settings))
    except PermissionError:
        ports = f"{settings.port}" + (f" or {settings.https_port}" if settings.https_port else "")
        print(f"Cannot listen on port {ports}: run with sudo, or choose another port "
              "(serve --port 8080, or port = 8080 in config.toml).", file=sys.stderr)
        return 1
    except OSError as exc:
        if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", -1)):
            ports = f"{settings.port}" + (f" or {settings.https_port}" if settings.https_port else "")
            print(f"Port {ports} is already in use by another program: stop it, or choose another port "
                  "(serve --port 8080, or port = 8080 in config.toml).", file=sys.stderr)
            return 1
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
