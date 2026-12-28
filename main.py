from __future__ import annotations

import argparse
import ctypes
import tkinter as tk

from samassh import __version__
from samassh.config import ActionSpec, AppConfig, Target
from samassh.ui import SamaSSHApp


def dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def demo_config() -> AppConfig:
    return AppConfig(
        target=Target(name="Demo server", host="demo", username="demo", services=["ssh.service", "nginx.service", "cron.service"]),
        actions=[
            ActionSpec("reload-web", "Reload web server", "Reload Nginx after a configuration change.", "systemctl reload nginx.service"),
            ActionSpec("disk-usage", "Read disk usage", "Read-only configured diagnostic action.", "df -h /", "read_only"),
        ],
        autonomy="confirm", dock_height=205,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SamaSSH — local-first AI-friendly operations console")
    parser.add_argument("--demo", action="store_true", help="use built-in demo data; never connects to a server")
    parser.add_argument("--lang", choices=["zh", "en"], help="override UI language for this launch")
    args = parser.parse_args(argv)
    dpi_aware()
    config = demo_config() if args.demo else AppConfig.load().normalized()
    if args.lang:
        config.language = args.lang
    root = tk.Tk()
    root.tk.call("tk", "scaling", 1.25)
    app = SamaSSHApp(root, config, demo=args.demo)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
