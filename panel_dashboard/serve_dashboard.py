"""Launch the TokWatt Panel dashboard in a browser.

Examples::

    python serve_dashboard.py
    python serve_dashboard.py --port 5010 --no-show

The page itself lives in ``tokwatt_panel_dashboard.py`` and can also be served
with Panel's own command::

    python -m panel serve tokwatt_panel_dashboard.py --show
"""

from __future__ import annotations

import argparse
import os

import panel as pn

from tokwatt_panel_dashboard import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "5006")),
        help="HTTP port (default: 5006 or $PORT)",
    )
    parser.add_argument(
        "--address",
        default=os.environ.get("HOST", "127.0.0.1"),
        help="Bind address (default: 127.0.0.1 or $HOST)",
    )
    parser.add_argument(
        "--no-show",
        action="store_true",
        help="Do not open a browser window",
    )
    args = parser.parse_args()

    origins = [
        f"localhost:{args.port}",
        f"127.0.0.1:{args.port}",
    ]
    print(f"TokWatt dashboard: http://127.0.0.1:{args.port}/")
    # ``create_app`` is a function app: Panel calls it once per browser session,
    # so every tab gets its own widgets, filters, theme and file downloads.
    pn.serve(
        create_app,
        port=args.port,
        address=args.address,
        websocket_origin=origins,
        show=not args.no_show,
        title="TokWatt — AI inference energy dashboard",
    )


if __name__ == "__main__":
    main()
