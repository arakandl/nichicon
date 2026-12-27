"""Read-only UDP ECHONET Lite client with passive multicast listener."""

from __future__ import annotations

from datetime import datetime, timezone
import select
import socket
import struct
import time
from typing import Any

from .protocol import (
    CONTROLLER_EOJ,
    ECHONET_PORT,
    EOJ,
    GET,
    GET_RES,
    GET_SNA,
    MULTICAST_ADDR,
    SETC,
    SETC_SNA,
    SETI,
    SETI_SNA,
    SET_RES,
    Frame,
    Property,
    decode_frame,
    encode_frame,
    esv_name,
    format_eoj,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


class EchonetClient:
    """Strictly read-only ECHONET Lite UDP client.

    Binds to (0.0.0.0, port) with SO_REUSEADDR and configures IP_MULTICAST_IF
    to `local_ip` so multi-homed hosts reliably communicate over the target VLAN.
    """

    def __init__(
        self,
        local_ip: str = "0.0.0.0",
        port: int = ECHONET_PORT,
        timeout: float = 2.0,
        min_interval: float = 0.06,
        seoj: EOJ = CONTROLLER_EOJ,
    ) -> None:
        self.local_ip = local_ip
        self.port = port
        self.timeout = timeout
        self.min_interval = min_interval
        self.seoj = seoj
        self._sock: socket.socket | None = None
        self._tid = 1
        self._last_tx = 0.0
        self.observed_traffic: list[dict[str, Any]] = []

    def __enter__(self) -> EchonetClient:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.bind(("0.0.0.0", self.port))
        if self.local_ip and self.local_ip != "0.0.0.0":
            sock.setsockopt(
                socket.IPPROTO_IP,
                socket.IP_MULTICAST_IF,
                socket.inet_aton(self.local_ip),
            )
        sock.setblocking(False)
        self._sock = sock
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    @property
    def sock(self) -> socket.socket:
        if self._sock is None:
            raise RuntimeError("EchonetClient must be used as a context manager")
        return self._sock

    def _next_tid(self) -> int:
        tid = self._tid
        self._tid = (self._tid + 1) & 0xFFFF
        if self._tid == 0:
            self._tid = 1
        return tid

    def _pace(self) -> None:
        if self.min_interval <= 0:
            return
        elapsed = time.monotonic() - self._last_tx
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)

    def _record_packet(self, src_ip: str, src_port: int, frame: Frame) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "timestamp": _now_iso(),
            "src_ip": src_ip,
            "src_port": src_port,
            "tid": frame.tid,
            "seoj": format_eoj(frame.seoj),
            "deoj": format_eoj(frame.deoj),
            "esv": f"0x{frame.esv:02X}",
            "esv_name": esv_name(frame.esv),
            "properties": [
                {"epc": f"0x{p.epc:02X}", "edt": p.edt.hex().upper()}
                for p in frame.properties
            ],
        }
        self.observed_traffic.append(entry)
        return entry

    def _drain_pending(self) -> None:
        while True:
            readable, _, _ = select.select([self.sock], [], [], 0)
            if not readable:
                break
            try:
                data, (src_ip, src_port) = self.sock.recvfrom(4096)
            except BlockingIOError:
                break
            try:
                frame = decode_frame(data)
            except ValueError:
                continue
            self._record_packet(src_ip, src_port, frame)

    def passive_listen(self, duration_sec: float) -> list[dict[str, Any]]:
        """Join ECHONET Lite multicast on local_ip and listen without transmitting."""
        mreq = struct.pack(
            "=4s4s",
            socket.inet_aton(MULTICAST_ADDR),
            socket.inet_aton(self.local_ip),
        )
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        captured: list[dict[str, Any]] = []
        deadline = time.monotonic() + max(0.0, duration_sec)
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                readable, _, _ = select.select([self.sock], [], [], min(remaining, 0.5))
                if not readable:
                    continue
                try:
                    data, (src_ip, src_port) = self.sock.recvfrom(4096)
                except BlockingIOError:
                    continue
                try:
                    frame = decode_frame(data)
                except ValueError:
                    continue
                captured.append(self._record_packet(src_ip, src_port, frame))
        finally:
            try:
                self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP, mreq)
            except OSError:
                pass
        return captured

    def get_properties(
        self,
        target_ip: str,
        deoj: EOJ,
        epcs: list[int],
        retries: int = 2,
    ) -> dict[int, bytes | None]:
        """Send a strictly read-only unicast Get (ESV=0x62) request.

        Returns a dict mapping each requested EPC to its EDT bytes, or None if
        the target returned Get_SNA / empty PDC / timed out.
        """
        result: dict[int, bytes | None] = {epc: None for epc in epcs}
        if not epcs:
            return result

        for attempt in range(retries + 1):
            self._drain_pending()
            tid = self._next_tid()
            req = Frame(
                tid=tid,
                seoj=self.seoj,
                deoj=deoj,
                esv=GET,
                properties=[Property(epc=epc, edt=b"") for epc in epcs],
            )
            payload = encode_frame(req)
            self._pace()
            self.sock.sendto(payload, (target_ip, self.port))
            self._last_tx = time.monotonic()

            deadline = time.monotonic() + self.timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                readable, _, _ = select.select([self.sock], [], [], remaining)
                if not readable:
                    break
                try:
                    data, (src_ip, src_port) = self.sock.recvfrom(4096)
                except BlockingIOError:
                    continue
                try:
                    frame = decode_frame(data)
                except ValueError:
                    continue

                if (
                    src_ip == target_ip
                    and frame.tid == tid
                    and frame.seoj == deoj
                    and frame.esv in (GET_RES, GET_SNA)
                ):
                    for prop in frame.properties:
                        if prop.epc in result:
                            result[prop.epc] = prop.edt if prop.pdc > 0 else None
                    return result

                # Record unrelated packets (e.g., multicast INF or HEMS traffic)
                self._record_packet(src_ip, src_port, frame)

            if attempt < retries:
                time.sleep(0.1)

        return result

    def get_property(
        self,
        target_ip: str,
        deoj: EOJ,
        epc: int,
        retries: int = 2,
    ) -> bytes | None:
        """Convenience wrapper for single-EPC read-only Get."""
        return self.get_properties(target_ip, deoj, [epc], retries=retries)[epc]

    def set_property(
        self,
        target_ip: str,
        deoj: EOJ,
        epc: int,
        edt: bytes,
        *,
        response_required: bool = True,
        retries: int = 1,
    ) -> tuple[bool, int | None]:
        """Send a single-EPC SetC (default) or SetI command.

        Returns (ok, response_esv):
        - SetC: (True, SET_RES) on 0x71, (False, SETC_SNA) on 0x51, (False, None) on timeout.
        - SetI: listens 0.3s for SETI_SNA (0x50); returns (False, SETI_SNA) if rejected, else (True, None).
        """
        esv = SETC if response_required else SETI
        expected_esvs = (SET_RES, SETC_SNA) if response_required else (SETI_SNA,)
        attempts = retries + 1 if response_required else 1

        for attempt in range(attempts):
            self._drain_pending()
            tid = self._next_tid()
            req = Frame(
                tid=tid,
                seoj=self.seoj,
                deoj=deoj,
                esv=esv,
                properties=[Property(epc=epc, edt=edt)],
            )
            payload = encode_frame(req)
            self._pace()
            self.sock.sendto(payload, (target_ip, self.port))
            self._last_tx = time.monotonic()

            wait_sec = self.timeout if response_required else 0.3
            deadline = time.monotonic() + wait_sec
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                readable, _, _ = select.select([self.sock], [], [], remaining)
                if not readable:
                    break
                try:
                    data, (src_ip, src_port) = self.sock.recvfrom(4096)
                except BlockingIOError:
                    continue
                try:
                    frame = decode_frame(data)
                except ValueError:
                    continue

                if (
                    src_ip == target_ip
                    and frame.tid == tid
                    and frame.seoj == deoj
                    and frame.esv in expected_esvs
                ):
                    ok = frame.esv == SET_RES
                    return (ok, frame.esv)

                self._record_packet(src_ip, src_port, frame)

            if not response_required:
                return (True, None)
            if attempt < attempts - 1:
                time.sleep(0.1)

        return (False, None)
