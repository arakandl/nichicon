"""Entry point for running the Nichicon ESS-T3 resident server."""

from __future__ import annotations

import logging
import signal
import sys
import threading

from .config import AppConfig
from .controller import EssController
from .db import Database
from .server import make_server


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stdout,
    )
    config = AppConfig.from_env()
    db = Database(config.db_path)
    controller = EssController(config, db)
    server = make_server(config, db, controller)

    def _shutdown(signum, _frame) -> None:
        logging.getLogger("nichicon_app").info("Received signal %s, shutting down...", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    controller.start()
    logging.getLogger("nichicon_app").info("HTTP server listening on http://%s:%d", config.http_host, config.http_port)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        controller.stop()
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
