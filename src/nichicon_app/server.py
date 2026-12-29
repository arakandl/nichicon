"""HTTP server & REST JSON API for Nichicon ESS-T3 dashboard and Home Assistant."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import AppConfig
from .controller import EssController
from .db import Database
from .weather import build_weather_api_response

log = logging.getLogger("nichicon_app.server")

STATIC_DIR = Path(__file__).resolve().parent / "static"


def make_server(config: AppConfig, db: Database, controller: EssController) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer bound to config.http_host:http_port."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            log.debug("%s - %s", self.address_string(), format % args)

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_csv(self, filename: str, text: str) -> None:
            body = text.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > 65536:
                raise ValueError("Payload too large")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON object expected")
            return data

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            try:
                if path in ("/", "/index.html"):
                    html_path = STATIC_DIR / "index.html"
                    body = html_path.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if path == "/api/status":
                    self._send_json(HTTPStatus.OK, controller.get_status())
                    return

                if path == "/api/history":
                    range_key = qs.get("range", ["24h"])[0]
                    self._send_json(HTTPStatus.OK, {
                        "range": range_key,
                        "points": db.get_history(range_key),
                    })
                    return

                if path == "/api/weather":
                    self._send_json(
                        HTTPStatus.OK,
                        build_weather_api_response(
                            db,
                            subarea_code=config.jma_subarea_code,
                            location_name=config.location_name,
                        ),
                    )
                    return

                if path == "/api/logs":
                    limit = int(qs.get("limit", ["50"])[0])
                    self._send_json(HTTPStatus.OK, {"logs": db.get_control_logs(limit)})
                    return

                if path == "/api/queue":
                    status = qs.get("status", [None])[0]
                    limit = int(qs.get("limit", ["30"])[0])
                    self._send_json(HTTPStatus.OK, {"commands": db.list_commands(status=status, limit=limit)})
                    return

                if path == "/api/daily":
                    days = int(qs.get("days", ["90"])[0])
                    self._send_json(HTTPStatus.OK, {
                        "daily": db.get_daily_summary(days=days),
                        "ev_trips": db.get_ev_trips(limit=20),
                    })
                    return

                if path == "/api/export/hourly.csv":
                    days = int(qs.get("days", ["365"])[0])
                    self._send_csv("nichicon_hourly_ml.csv", db.export_hourly_csv(days=days))
                    return

                if path == "/api/export/daily.csv":
                    days = int(qs.get("days", ["365"])[0])
                    self._send_csv("nichicon_daily_ml.csv", db.export_daily_csv(days=days))
                    return

                if path == "/api/export/forecasts.csv":
                    days = int(qs.get("days", ["30"])[0])
                    self._send_csv("nichicon_weather_forecasts.csv", db.export_forecasts_csv(days=days))
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except Exception as exc:
                log.warning("GET %s failed: %s", path, exc)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json()

                if path == "/api/control/mode_schedule":
                    active_mode = int(body["active_mode"])
                    sell = body.get("sell")
                    green = body.get("green")
                    res = controller.set_mode_and_schedule(active_mode, sell=sell, green=green, actor="web_ui")
                    self._send_json(HTTPStatus.OK if res["ok"] else HTTPStatus.BAD_GATEWAY, res)
                    return

                if path == "/api/control/battery_discharge_min":
                    pct = int(body["pct"])
                    res = controller.set_battery_discharge_min(pct, actor="web_ui")
                    self._send_json(HTTPStatus.OK if res["ok"] else HTTPStatus.BAD_GATEWAY, res)
                    return

                if path == "/api/control/battery_mode":
                    mode = str(body["mode"])
                    res = controller.set_battery_mode(mode, actor="web_ui")
                    self._send_json(HTTPStatus.OK if res["ok"] else HTTPStatus.BAD_GATEWAY, res)
                    return

                if path == "/api/control/ev_mode":
                    mode = str(body["mode"])
                    res = controller.set_ev_mode(mode, actor="web_ui")
                    self._send_json(HTTPStatus.OK if res["ok"] else HTTPStatus.BAD_GATEWAY, res)
                    return

                if path == "/api/guardrails":
                    updated = controller.update_guardrails(body, actor="web_ui")
                    self._send_json(HTTPStatus.OK, {"ok": True, "guardrails": updated})
                    return

                if path == "/api/solar_batt_priority":
                    sbp = controller.update_solar_batt_priority(body, actor="web_ui")
                    self._send_json(HTTPStatus.OK, {"ok": True, "solar_batt_priority": sbp})
                    return

                if path == "/api/peak_cut":
                    pc = controller.update_peak_cut(body, actor="web_ui")
                    self._send_json(HTTPStatus.OK, {"ok": True, "peak_cut": pc})
                    return

                if path == "/api/queue":
                    actor = str(body.get("created_by") or "api")
                    cmd = controller.enqueue_command(body, actor=actor)
                    self._send_json(HTTPStatus.CREATED, {"ok": True, "command": cmd})
                    return

                if path == "/api/queue/cancel":
                    cid = int(body["id"])
                    ok = controller.cancel_command(cid, actor="web_ui")
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                        {"ok": ok, "id": cid} if ok else {"ok": False, "error": "Pending command not found"},
                    )
                    return

                if path == "/api/admin/backup":
                    res = controller.run_manual_backup()
                    self._send_json(HTTPStatus.OK, res)
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except (KeyError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                log.warning("POST %s failed: %s", path, exc)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                if path.startswith("/api/queue/"):
                    cid = int(path.removeprefix("/api/queue/").strip("/"))
                    ok = controller.cancel_command(cid, actor="web_ui")
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                        {"ok": ok, "id": cid} if ok else {"ok": False, "error": "Pending command not found"},
                    )
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                log.warning("DELETE %s failed: %s", path, exc)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    server = ThreadingHTTPServer((config.http_host, config.http_port), Handler)
    server.daemon_threads = True
    return server
