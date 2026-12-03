from __future__ import annotations

import argparse
import logging
import signal
import sys
from pathlib import Path

from . import __version__
from .config import BridgeConfig, ConfigError, default_config_path
from .node import BridgeNode


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bumblebxx", description="UDP broadcast bridge for routed networks")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="JSON configuration file")
    parser.add_argument("--service", action="store_true", help="run the bridge in the foreground without a GUI")
    parser.add_argument("--check-config", action="store_true", help="validate the configuration and exit")
    parser.add_argument("--write-example-config", action="store_true", help="write an example configuration and exit")
    return parser


def _configure_logging(service: bool, config_path: Path) -> None:
    handlers: list[logging.Handler] = []
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    elif service:
        log_path = config_path.parent / "bumblebxx.log"
        try:
            handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
        except OSError:
            handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.write_example_config:
        try:
            if args.config.exists():
                raise ConfigError(f"Configuration already exists: {args.config}")
            BridgeConfig.example().save(args.config)
        except ConfigError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"Example configuration written to {args.config}")
        return 0

    if args.check_config:
        try:
            BridgeConfig.load(args.config)
        except ConfigError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"Configuration is valid: {args.config}")
        return 0

    if args.service:
        try:
            config = BridgeConfig.load(args.config)
        except ConfigError as exc:
            print(exc, file=sys.stderr)
            return 2
        _configure_logging(service=True, config_path=args.config)
        node = BridgeNode(config)

        def stop(_signum: int, _frame: object) -> None:
            node.request_stop()

        signal.signal(signal.SIGINT, stop)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, stop)
        node.run()
        return 1 if node.status()["fatal_error"] else 0

    _configure_logging(service=False, config_path=args.config)
    try:
        config = BridgeConfig.load(args.config) if args.config.exists() else BridgeConfig()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    from .gui import launch

    return launch(config, args.config)
