"""ESS-T3 poller, verified Phase 2 control API, SOC guardrails, and schedulers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import struct
import threading
import time
from typing import Any

from nichicon_el import EchonetClient, esv_name

from .config import AppConfig
from .db import Database
from .weather import fetch_and_store_weather

log = logging.getLogger("nichicon_app.controller")

JST = timezone(timedelta(hours=9))

EOJ_PV = (0x02, 0x79, 0x01)
EOJ_BATT = (0x02, 0x7D, 0x01)
EOJ_EV = (0x02, 0x7E, 0x01)
EOJ_PCS = (0x02, 0xA5, 0x01)

BATT_MODE_MAP = {
    "charge": 0x42,
    "discharge": 0x43,
    "standby": 0x44,
    "auto": 0x46,
}

EV_MODE_MAP = {
    "charge": 0x42,
    "discharge": 0x43,
    "standby": 0x44,
}

EV_DEFAULT_DISCHARGE_LIMIT_W = 5900
BATT_DEFAULT_CHARGE_LIMIT_W = 4000
EV_DEFAULT_CHARGE_LIMIT_W = 5900
PEAK_CUT_FAST_POLL_SEC = 3.0
EV_MIN_EFFECTIVE_CHARGE_W = 500
BATT_MIN_EFFECTIVE_CHARGE_W = 300
EV_MAX_VALID_REM_WH = 200_000
EV_TRIP_SETTLE_SEC = 30.0
SBP_ENTER_STREAK = 6
SBP_EXIT_STREAK = 6
SBP_MIN_DWELL_SEC = 120.0
SBP_REENTRY_COOLDOWN_SEC = 180.0


def _parse_hhmm(text: str) -> tuple[int, int]:
    if not isinstance(text, str) or ":" not in text:
        raise ValueError(f"Expected HH:MM string, got {text!r}")
    parts = text.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Expected HH:MM string, got {text!r}")
    hh, mm = int(parts[0]), int(parts[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Invalid HH:MM time: {text!r}")
    return hh, mm


def _fmt_hhmm(hh: int, mm: int) -> str:
    return f"{hh:02d}:{mm:02d}"


def parse_f4_schedule(hex_str: str | None) -> dict[str, Any] | None:
    """Decode the verified 21-byte 027D01:0xF4 payload."""
    if not hex_str:
        return None
    raw = bytes.fromhex(hex_str)
    if len(raw) != 21 or raw[0] != 0x00 or raw[2] != 0x02:
        return None

    def _chunk(offset: int) -> dict[str, Any]:
        c = raw[offset : offset + 9]
        return {
            "mode": c[0],
            "ch_start": _fmt_hhmm(c[1], c[2]),
            "ch_end": _fmt_hhmm(c[3], c[4]),
            "di_start": _fmt_hhmm(c[5], c[6]),
            "di_end": _fmt_hhmm(c[7], c[8]),
        }

    return {
        "active_mode": raw[1],
        "sell": _chunk(3),
        "green": _chunk(12),
    }


def encode_f4_schedule(
    active_mode: int,
    sell: dict[str, Any],
    green: dict[str, Any],
) -> bytes:
    """Encode the verified 21-byte 027D01:0xF4 payload with strict validation."""
    if active_mode not in (1, 2):
        raise ValueError("active_mode must be 1 (sell) or 2 (green)")

    out = bytearray([0x00, active_mode, 0x02])
    for mode_id, sched in ((1, sell), (2, green)):
        ch_sh, ch_sm = _parse_hhmm(sched["ch_start"])
        ch_eh, ch_em = _parse_hhmm(sched["ch_end"])
        di_sh, di_sm = _parse_hhmm(sched["di_start"])
        di_eh, di_em = _parse_hhmm(sched["di_end"])
        out.extend([mode_id, ch_sh, ch_sm, ch_eh, ch_em, di_sh, di_sm, di_eh, di_em])
    return bytes(out)


def _u8(b: bytes | None) -> int | None:
    return b[0] if b is not None and len(b) == 1 else None


def _u16(b: bytes | None) -> int | None:
    return struct.unpack("!H", b)[0] if b is not None and len(b) == 2 else None


def _i16(b: bytes | None) -> int | None:
    return struct.unpack("!h", b)[0] if b is not None and len(b) == 2 else None


def _u32(b: bytes | None) -> int | None:
    return struct.unpack("!I", b)[0] if b is not None and len(b) == 4 else None


def _i32(b: bytes | None) -> int | None:
    return struct.unpack("!i", b)[0] if b is not None and len(b) == 4 else None


def _hex(b: bytes | None) -> str | None:
    return b.hex().upper() if b is not None else None


class EssController:
    """Manages polling, remote control, SOC guardrails, weather & backup threads."""

    def __init__(self, config: AppConfig, db: Database) -> None:
        self.config = config
        self.db = db
        self._el_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self._client: EchonetClient | None = None
        self._latest_sample: dict[str, Any] | None = db.get_latest_telemetry()
        self._prev_settings: dict[str, Any] | None = None
        self._last_poll_error: str | None = None
        self._last_rollup_ts = 0.0
        self._guardrail_cooldowns: dict[str, float] = {}
        self._weather_slots_done: set[str] = set()
        self._sbp_active = False
        self._sbp_entered_mono = 0.0
        self._sbp_last_eb_w: int | None = None
        self._sbp_high_surplus_streak = 0
        self._sbp_low_surplus_streak = 0
        self._sbp_soc_reached_lockout = False
        self._sbp_last_exit_mono = 0.0
        self._sbp_reason = "OFF"
        self._sbp_last_surplus_w: int | None = None
        self._ev_discharge_limit_w: int | None = None
        self._ev_ec_limited = False
        self._ev_charge_limit_w: int | None = None
        self._batt_charge_limit_w: int | None = None
        self._pc_ev_limited = False
        self._pc_batt_limited = False
        self._pc_ev_target_w: int | None = None
        self._pc_batt_target_w: int | None = None
        self._pc_fast_poll = False
        self._pc_headroom_since_mono: float | None = None
        self._pc_reason = "OFF"
        self._pc_last_buy_w: int | None = None
        self._prev_ev_conn: str | None = None
        self._ev_last_connected: dict[str, Any] | None = db.get_setting("ev_last_connected")
        self._ev_departed: dict[str, Any] | None = db.get_setting("ev_departed")
        self._ev_return_seen_epoch: float | None = None

    def start(self) -> None:
        self._client = EchonetClient(
            local_ip=self.config.local_ip,
            port=self.config.echonet_port,
            timeout=1.5,
            min_interval=0.03,
        )
        self._client.__enter__()

        poller = threading.Thread(target=self._poll_loop, name="ess-poller", daemon=True)
        sched = threading.Thread(target=self._scheduler_loop, name="ess-scheduler", daemon=True)
        self._threads = [poller, sched]
        for t in self._threads:
            t.start()
        log.info("EssController started (target=%s, port=%d)", self.config.target_ip, self.config.echonet_port)

    def stop(self) -> None:
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout=5.0)
        if self._client is not None:
            if self._sbp_active:
                try:
                    self._exit_sbp("shutdown", restore_auto=True)
                except Exception as exc:
                    log.warning("Failed to restore ESS-T3 on shutdown: %s", exc)
            if self._ev_ec_limited:
                try:
                    self.restore_ev_discharge_limit("shutdown", actor="guardrail:ev_discharge_min_pct")
                except Exception as exc:
                    log.warning("Failed to restore EV 0xEC on shutdown: %s", exc)
            if self._pc_ev_limited or self._pc_batt_limited:
                try:
                    self._restore_peak_cut("shutdown")
                except Exception as exc:
                    log.warning("Failed to restore peak_cut limits on shutdown: %s", exc)
            self._client.__exit__(None, None, None)
            self._client = None
        log.info("EssController stopped")

    def _get(self, eoj: tuple[int, int, int], epc: int, retries: int = 1) -> bytes | None:
        assert self._client is not None
        return self._client.get_property(self.config.target_ip, eoj, epc, retries=retries)

    def poll_once(self) -> dict[str, Any]:
        now = time.time()
        ts_iso = datetime.fromtimestamp(now, tz=JST).isoformat(timespec="seconds")

        with self._el_lock:
            pv_e0 = self._get(EOJ_PV, 0xE0)
            pv_e1 = self._get(EOJ_PV, 0xE1)
            pv_e3 = self._get(EOJ_PV, 0xE3)
            pv_b2 = self._get(EOJ_PV, 0xB2)
            pv_d1 = self._get(EOJ_PV, 0xD1)
            pv_a0 = self._get(EOJ_PV, 0xA0)
            pv_e5 = self._get(EOJ_PV, 0xE5)

            batt_e4 = self._get(EOJ_BATT, 0xE4)
            batt_e2 = self._get(EOJ_BATT, 0xE2)
            batt_e5 = self._get(EOJ_BATT, 0xE5)
            batt_d3 = self._get(EOJ_BATT, 0xD3)
            batt_cf = self._get(EOJ_BATT, 0xCF)
            batt_da = self._get(EOJ_BATT, 0xDA)
            batt_f0 = self._get(EOJ_BATT, 0xF0)
            batt_f2 = self._get(EOJ_BATT, 0xF2)
            batt_f4 = self._get(EOJ_BATT, 0xF4)
            batt_f5 = self._get(EOJ_BATT, 0xF5)
            batt_eb = self._get(EOJ_BATT, 0xEB)
            batt_d8 = self._get(EOJ_BATT, 0xD8)
            batt_d6 = self._get(EOJ_BATT, 0xD6)

            ev_c7 = self._get(EOJ_EV, 0xC7)
            ev_conn_hex = _hex(ev_c7)
            if ev_conn_hex == "30":
                ev_e4 = None
                ev_e2 = None
                ev_eb = None
                ev_ec = None
            else:
                ev_e4 = self._get(EOJ_EV, 0xE4)
                ev_e2 = self._get(EOJ_EV, 0xE2)
                ev_eb = self._get(EOJ_EV, 0xEB) if ev_conn_hex == "43" else None
                ev_ec = self._get(EOJ_EV, 0xEC) if ev_conn_hex == "43" else None
            ev_d3 = self._get(EOJ_EV, 0xD3)
            ev_d4 = self._get(EOJ_EV, 0xD4)
            ev_d5 = self._get(EOJ_EV, 0xD5)
            ev_da = self._get(EOJ_EV, 0xDA)
            ev_d8 = self._get(EOJ_EV, 0xD8)
            ev_d6 = self._get(EOJ_EV, 0xD6)

            pcs_e7 = self._get(EOJ_PCS, 0xE7)
            pcs_e0 = self._get(EOJ_PCS, 0xE0)
            pcs_e3 = self._get(EOJ_PCS, 0xE3)

        grid_w = load_w = ext_pv_w = None
        if batt_f5 is not None and len(batt_f5) == 16:
            grid_w, load_w, ext_pv_w, _ = struct.unpack("!4i", batt_f5)

        pv_w = _u16(pv_e0)
        total_pv_w = None
        if pv_w is not None or ext_pv_w is not None:
            total_pv_w = (pv_w or 0) + (ext_pv_w or 0)

        ev_rem_wh = _u32(ev_e2)
        if ev_rem_wh is not None and ev_rem_wh > EV_MAX_VALID_REM_WH:
            log.debug("Ignoring invalid ev_rem_wh spike: %d Wh", ev_rem_wh)
            ev_rem_wh = None

        sample: dict[str, Any] = {
            "ts_epoch": now,
            "ts_iso": ts_iso,
            "pv_w": pv_w,
            "pv_cum_gen_wh": _u32(pv_e1),
            "pv_cum_sold_wh": _u32(pv_e3),
            "pv_restraint_b2": _hex(pv_b2),
            "pv_restraint_d1": _hex(pv_d1),
            "pv_limit_a0": _u8(pv_a0),
            "pv_limit_e5": _u8(pv_e5),
            "grid_w": grid_w,
            "load_w": load_w,
            "ext_pv_w": ext_pv_w,
            "total_pv_w": total_pv_w,
            "pcs_net_w": _i32(pcs_e7),
            "pcs_cum_in_wh": _u32(pcs_e0),
            "pcs_cum_out_wh": _u32(pcs_e3),
            "batt_soc": _u8(batt_e4),
            "batt_rem_wh": _u32(batt_e2),
            "batt_soh": _u8(batt_e5),
            "batt_w": _i32(batt_d3),
            "batt_status": _hex(batt_cf),
            "batt_mode_da": _hex(batt_da),
            "batt_vendor_mode": _hex(batt_f0),
            "batt_discharge_min_pct": _u8(batt_f2),
            "batt_schedule_f4": _hex(batt_f4),
            "batt_cum_chg_wh": _u32(batt_d8),
            "batt_cum_dis_wh": _u32(batt_d6),
            "ev_conn": ev_conn_hex,
            "ev_soc": _u8(ev_e4),
            "ev_rem_wh": ev_rem_wh,
            "ev_w": _i32(ev_d3),
            "ev_current_01a": _i16(ev_d4),
            "ev_voltage_v": _u16(ev_d5),
            "ev_mode_da": _hex(ev_da),
            "ev_cum_chg_wh": _u32(ev_d8),
            "ev_cum_dis_wh": _u32(ev_d6),
        }

        if pv_w is None and batt_e4 is None and ev_conn_hex is None:
            raise RuntimeError("No response from ESS-T3 on key EPCs")

        self.db.insert_telemetry(sample)
        self._detect_external_changes(sample)

        with self._state_lock:
            self._latest_sample = sample
            self._last_poll_error = None
            batt_eb_val = _u32(batt_eb)
            if batt_eb_val is not None:
                self._batt_charge_limit_w = batt_eb_val
            if ev_conn_hex == "43":
                ev_eb_val = _u32(ev_eb)
                if ev_eb_val is not None:
                    self._ev_charge_limit_w = ev_eb_val
                ev_ec_val = _u32(ev_ec)
                if ev_ec_val is not None:
                    self._ev_discharge_limit_w = ev_ec_val
            elif ev_conn_hex == "30":
                self._ev_charge_limit_w = None
                self._ev_discharge_limit_w = None

        self._evaluate_command_queue(sample)
        self._evaluate_guardrails(sample)
        self._evaluate_solar_batt_priority(sample)
        self._evaluate_peak_cut(sample)
        self._track_ev_trip(sample)
        return sample

    def _track_ev_trip(self, sample: dict[str, Any]) -> None:
        ev_conn = sample.get("ev_conn")
        ev_rem = sample.get("ev_rem_wh")
        ev_soc = sample.get("ev_soc")
        ts_epoch = sample["ts_epoch"]
        ts_iso = sample["ts_iso"]

        if (
            ev_conn == "43"
            and ev_rem is not None
            and 0 <= ev_rem <= EV_MAX_VALID_REM_WH
            and ev_soc is not None
            and 0 <= ev_soc <= 100
        ):
            if self._ev_departed is not None:
                if self._ev_return_seen_epoch is None:
                    self._ev_return_seen_epoch = ts_epoch
                    return
                if (ts_epoch - self._ev_return_seen_epoch) < EV_TRIP_SETTLE_SEC:
                    return
                dep = self._ev_departed
                away_min = (self._ev_return_seen_epoch - dep["ts_epoch"]) / 60.0
                if away_min >= 5.0:
                    used_wh = (dep["rem_wh"] - ev_rem) if dep.get("rem_wh") is not None else None
                    self.db.record_ev_trip(
                        departed_iso=dep["ts_iso"],
                        departed_epoch=dep["ts_epoch"],
                        departed_soc=dep.get("soc"),
                        departed_rem_wh=dep.get("rem_wh"),
                        returned_iso=ts_iso,
                        returned_epoch=ts_epoch,
                        returned_soc=ev_soc,
                        returned_rem_wh=ev_rem,
                        used_wh=used_wh,
                        away_minutes=away_min,
                    )
                    self.db.log_control(
                        actor="ev_tracker",
                        action="ev_trip_recorded",
                        before_val=f"soc={dep.get('soc')}%,rem={dep.get('rem_wh')}Wh",
                        after_val=f"soc={ev_soc}%,rem={ev_rem}Wh",
                        ok=True,
                        detail=f"away={away_min:.1f}min,used={used_wh}Wh",
                    )
                self._ev_departed = None
                self._ev_return_seen_epoch = None
                self.db.set_setting("ev_departed", None)

            prev_rem = self._ev_last_connected.get("rem_wh") if self._ev_last_connected else None
            self._ev_last_connected = {
                "ts_iso": ts_iso,
                "ts_epoch": ts_epoch,
                "soc": ev_soc,
                "rem_wh": ev_rem,
            }
            if prev_rem != ev_rem:
                self.db.set_setting("ev_last_connected", self._ev_last_connected)
        elif ev_conn == "30":
            self._ev_return_seen_epoch = None
            if self._ev_departed is None and self._ev_last_connected is not None:
                self._ev_departed = dict(self._ev_last_connected)
                self.db.set_setting("ev_departed", self._ev_departed)

    def _snapshot_settings(self, sample: dict[str, Any]) -> dict[str, Any]:
        return {
            "batt_vendor_mode": sample.get("batt_vendor_mode"),
            "batt_mode_da": sample.get("batt_mode_da"),
            "batt_discharge_min_pct": sample.get("batt_discharge_min_pct"),
            "batt_schedule_f4": sample.get("batt_schedule_f4"),
            "ev_mode_da": sample.get("ev_mode_da"),
            "ev_conn": sample.get("ev_conn"),
        }

    def _detect_external_changes(self, sample: dict[str, Any]) -> None:
        cur = self._snapshot_settings(sample)
        if self._prev_settings is not None:
            for k, new_v in cur.items():
                old_v = self._prev_settings.get(k)
                if k == "ev_conn" and new_v == "FF":
                    cur[k] = old_v
                    continue
                if new_v is not None and old_v is not None and new_v != old_v:
                    self.db.log_control(
                        actor="external_change",
                        action=f"state_changed:{k}",
                        before_val=str(old_v),
                        after_val=str(new_v),
                        ok=True,
                        detail="Detected during poll",
                    )
        self._prev_settings = cur

    def _evaluate_guardrails(self, sample: dict[str, Any]) -> None:
        guardrails = self.db.get_guardrails()
        now = time.monotonic()

        def _can_fire(rule_name: str) -> bool:
            last = self._guardrail_cooldowns.get(rule_name, 0.0)
            return (now - last) >= 60.0

        batt_max = guardrails.get("batt_charge_max_pct", {})
        if (
            batt_max.get("enabled")
            and sample.get("batt_soc") is not None
            and sample.get("batt_w") is not None
            and sample["batt_soc"] >= batt_max["pct"]
            and sample["batt_w"] > 100
            and _can_fire("batt_charge_max_pct")
        ):
            self._guardrail_cooldowns["batt_charge_max_pct"] = now
            action = batt_max.get("action", "standby")
            log.info("Guardrail batt_charge_max_pct triggered (soc=%s >= %s)", sample["batt_soc"], batt_max["pct"])
            self.set_battery_mode(action, actor="guardrail:batt_charge_max_pct")

        ev_max = guardrails.get("ev_charge_max_pct", {})
        if (
            ev_max.get("enabled")
            and sample.get("ev_conn") == "43"
            and sample.get("ev_soc") is not None
            and sample.get("ev_w") is not None
            and sample["ev_soc"] >= ev_max["pct"]
            and sample["ev_w"] > 100
            and _can_fire("ev_charge_max_pct")
        ):
            self._guardrail_cooldowns["ev_charge_max_pct"] = now
            action = ev_max.get("action", "auto")
            log.info("Guardrail ev_charge_max_pct triggered (soc=%s >= %s)", sample["ev_soc"], ev_max["pct"])
            self.set_ev_mode(action, actor="guardrail:ev_charge_max_pct")

        ev_min = guardrails.get("ev_discharge_min_pct", {})
        ev_min_action = ev_min.get("action", "ec_zero")
        if ev_min_action == "ec_zero":
            if ev_min.get("enabled"):
                if sample.get("ev_conn") == "43" and sample.get("ev_soc") is not None:
                    pct = ev_min["pct"]
                    ev_soc = sample["ev_soc"]
                    if (
                        ev_soc <= pct
                        and self._ev_discharge_limit_w != 0
                        and _can_fire("ev_discharge_min_pct_zero")
                    ):
                        self._guardrail_cooldowns["ev_discharge_min_pct_zero"] = now
                        log.info(
                            "Guardrail ev_discharge_min_pct (ec_zero) triggered (soc=%s <= %s)",
                            ev_soc,
                            pct,
                        )
                        before_w = self._ev_discharge_limit_w
                        ok, resp_esv = self._set_ev_discharge_power_locked(0)
                        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, soc={ev_soc}%<={pct}%"
                        if ok:
                            with self._state_lock:
                                self._ev_ec_limited = True
                                self._ev_discharge_limit_w = 0
                        self.db.log_control(
                            actor="guardrail:ev_discharge_min_pct",
                            action="set_ev_discharge_limit:0W",
                            eoj="027E01",
                            epc="0xEC",
                            before_val=str(before_w) if before_w is not None else None,
                            requested_val="0",
                            after_val="0" if ok else None,
                            ok=ok,
                            detail=detail,
                        )
                    elif (
                        ev_soc >= pct + 2
                        and (self._ev_ec_limited or self._ev_discharge_limit_w == 0)
                        and _can_fire("ev_discharge_min_pct_restore")
                    ):
                        self._guardrail_cooldowns["ev_discharge_min_pct_restore"] = now
                        self.restore_ev_discharge_limit(
                            f"soc_recovered ({ev_soc}% >= {pct + 2}%)",
                            actor="guardrail:ev_discharge_min_pct",
                        )
            elif self._ev_ec_limited:
                self.restore_ev_discharge_limit("disabled", actor="guardrail:ev_discharge_min_pct")
        elif (
            ev_min.get("enabled")
            and sample.get("ev_conn") == "43"
            and sample.get("ev_soc") is not None
            and sample.get("ev_w") is not None
            and sample["ev_soc"] <= ev_min["pct"]
            and sample["ev_w"] < -100
            and _can_fire("ev_discharge_min_pct")
        ):
            self._guardrail_cooldowns["ev_discharge_min_pct"] = now
            log.info("Guardrail ev_discharge_min_pct triggered (soc=%s <= %s)", sample["ev_soc"], ev_min["pct"])
            self.set_ev_mode(ev_min_action, actor="guardrail:ev_discharge_min_pct")

    def _compute_sbp_target_w(self, surplus_w: int, cfg: dict[str, Any]) -> int:
        raw = surplus_w - cfg["margin_w"]
        rounded = (raw // 50) * 50
        return max(200, min(cfg["max_charge_w"], rounded))

    def _set_eb_raw_locked(self, watts: int) -> tuple[bool, int | None]:
        assert self._client is not None
        edt = struct.pack("!I", watts)
        return self._client.set_property(self.config.target_ip, EOJ_BATT, 0xEB, edt)

    def _set_ev_discharge_power_locked(self, watts: int) -> tuple[bool, int | None]:
        if self._client is None:
            return (False, None)
        with self._el_lock:
            edt = struct.pack("!I", watts)
            return self._client.set_property(self.config.target_ip, EOJ_EV, 0xEC, edt)

    def _set_ev_charge_power_locked(self, watts: int) -> tuple[bool, int | None]:
        if self._client is None:
            return (False, None)
        with self._el_lock:
            edt = struct.pack("!I", watts)
            return self._client.set_property(self.config.target_ip, EOJ_EV, 0xEB, edt)

    def _restore_peak_cut(self, reason: str, actor: str = "peak_cut") -> None:
        ev_was = self._pc_ev_limited
        batt_was = self._pc_batt_limited
        prev_ev = self._pc_ev_target_w
        prev_batt = self._pc_batt_target_w
        self._pc_headroom_since_mono = None
        if not ev_was and not batt_was:
            return

        if ev_was:
            ok, resp_esv = self._set_ev_charge_power_locked(EV_DEFAULT_CHARGE_LIMIT_W)
            detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, reason={reason}"
            if ok:
                with self._state_lock:
                    self._pc_ev_limited = False
                    self._pc_ev_target_w = None
                    self._ev_charge_limit_w = EV_DEFAULT_CHARGE_LIMIT_W
            self.db.log_control(
                actor=actor,
                action=f"restore_ev_charge:{EV_DEFAULT_CHARGE_LIMIT_W}W",
                eoj="027E01",
                epc="0xEB",
                before_val=str(prev_ev) if prev_ev is not None else None,
                requested_val=str(EV_DEFAULT_CHARGE_LIMIT_W),
                after_val=str(EV_DEFAULT_CHARGE_LIMIT_W) if ok else None,
                ok=ok,
                detail=detail,
            )

        if batt_was:
            if self._client is None:
                ok, resp_esv = False, None
            else:
                with self._el_lock:
                    ok, resp_esv = self._set_eb_raw_locked(BATT_DEFAULT_CHARGE_LIMIT_W)
            detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, reason={reason}"
            if ok:
                with self._state_lock:
                    self._pc_batt_limited = False
                    self._pc_batt_target_w = None
                    self._batt_charge_limit_w = BATT_DEFAULT_CHARGE_LIMIT_W
            self.db.log_control(
                actor=actor,
                action=f"restore_batt_charge:{BATT_DEFAULT_CHARGE_LIMIT_W}W",
                eoj="027D01",
                epc="0xEB",
                before_val=str(prev_batt) if prev_batt is not None else None,
                requested_val=str(BATT_DEFAULT_CHARGE_LIMIT_W),
                after_val=str(BATT_DEFAULT_CHARGE_LIMIT_W) if ok else None,
                ok=ok,
                detail=detail,
            )

    def _evaluate_peak_cut(self, sample: dict[str, Any]) -> None:
        cfg = self.db.get_peak_cut()
        grid_w = sample.get("grid_w")
        buy_w = max(0, -grid_w) if grid_w is not None else None
        self._pc_last_buy_w = buy_w

        if not cfg.get("enabled"):
            if self._pc_ev_limited or self._pc_batt_limited:
                self._restore_peak_cut("disabled")
            self._pc_fast_poll = False
            self._pc_reason = "OFF"
            return

        if buy_w is None:
            return

        max_buy = int(cfg["max_grid_buy_w"])
        margin = int(cfg["margin_w"])
        safe_ceiling = max_buy - margin
        self._pc_fast_poll = (buy_w >= int(cfg["fast_poll_w"])) or self._pc_ev_limited or self._pc_batt_limited
        now_mono = time.monotonic()

        if buy_w > max_buy:
            self._pc_headroom_since_mono = None
            if self._sbp_active:
                self._exit_sbp("peak_cut_override", restore_auto=True)

            excess_w = buy_w - safe_ceiling
            actions_taken: list[str] = []

            if sample.get("ev_conn") == "43" and ((sample.get("ev_w") or 0) > 150 or self._pc_ev_limited):
                cur_ev_w = max(0, sample.get("ev_w") or 0)
                cur_cap = (
                    self._pc_ev_target_w
                    if self._pc_ev_target_w is not None
                    else (self._ev_charge_limit_w or EV_DEFAULT_CHARGE_LIMIT_W)
                )
                raw_target = min(cur_ev_w, cur_cap) - excess_w
                new_target = (
                    0
                    if raw_target < EV_MIN_EFFECTIVE_CHARGE_W
                    else min(EV_DEFAULT_CHARGE_LIMIT_W, (int(raw_target) // 100) * 100)
                )
                if not self._pc_ev_limited or new_target != self._pc_ev_target_w:
                    before_w = self._pc_ev_target_w if self._pc_ev_target_w is not None else self._ev_charge_limit_w
                    ok, resp_esv = self._set_ev_charge_power_locked(new_target)
                    detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, buy={buy_w}W>{max_buy}W"
                    if ok:
                        with self._state_lock:
                            self._pc_ev_limited = True
                            self._pc_ev_target_w = new_target
                            self._ev_charge_limit_w = new_target
                    self.db.log_control(
                        actor="peak_cut",
                        action=f"throttle_ev:{new_target}W",
                        eoj="027E01",
                        epc="0xEB",
                        before_val=str(before_w) if before_w is not None else None,
                        requested_val=str(new_target),
                        after_val=str(new_target) if ok else None,
                        ok=ok,
                        detail=detail,
                    )
                actions_taken.append(f"EV充電制限中 ({self._pc_ev_target_w} W)")
                reduced = max(0, cur_ev_w - new_target)
                excess_w = max(0, excess_w - reduced)

            if excess_w > 100 and ((sample.get("batt_w") or 0) > 150 or self._pc_batt_limited):
                cur_batt_w = max(0, sample.get("batt_w") or 0)
                cur_cap = (
                    self._pc_batt_target_w
                    if self._pc_batt_target_w is not None
                    else (self._batt_charge_limit_w or BATT_DEFAULT_CHARGE_LIMIT_W)
                )
                raw_target = min(cur_batt_w, cur_cap) - excess_w
                new_target = (
                    0
                    if raw_target < BATT_MIN_EFFECTIVE_CHARGE_W
                    else min(BATT_DEFAULT_CHARGE_LIMIT_W, (int(raw_target) // 100) * 100)
                )
                if not self._pc_batt_limited or new_target != self._pc_batt_target_w:
                    before_w = self._pc_batt_target_w if self._pc_batt_target_w is not None else self._batt_charge_limit_w
                    if self._client is None:
                        ok, resp_esv = False, None
                    else:
                        with self._el_lock:
                            ok, resp_esv = self._set_eb_raw_locked(new_target)
                    detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, buy={buy_w}W>{max_buy}W"
                    if ok:
                        with self._state_lock:
                            self._pc_batt_limited = True
                            self._pc_batt_target_w = new_target
                            self._batt_charge_limit_w = new_target
                    self.db.log_control(
                        actor="peak_cut",
                        action=f"throttle_batt:{new_target}W",
                        eoj="027D01",
                        epc="0xEB",
                        before_val=str(before_w) if before_w is not None else None,
                        requested_val=str(new_target),
                        after_val=str(new_target) if ok else None,
                        ok=ok,
                        detail=detail,
                    )
                actions_taken.append(f"蓄電池充電制限中 ({self._pc_batt_target_w} W)")

            if actions_taken:
                self._pc_reason = " / ".join(actions_taken) + f" (買電 {buy_w:,} W)"
            else:
                self._pc_reason = f"警戒: 充電なしで買電超過 ({buy_w:,} W > {max_buy:,} W)"
            return

        if self._pc_ev_limited or self._pc_batt_limited:
            headroom_w = safe_ceiling - buy_w
            if headroom_w < 400:
                self._pc_headroom_since_mono = None
                parts = []
                if self._pc_ev_limited:
                    parts.append(f"EV {self._pc_ev_target_w} W")
                if self._pc_batt_limited:
                    parts.append(f"蓄電池 {self._pc_batt_target_w} W")
                self._pc_reason = f"制限維持 ({', '.join(parts)} / 買電 {buy_w:,} W)"
                return

            if self._pc_headroom_since_mono is None:
                self._pc_headroom_since_mono = now_mono
            held = now_mono - self._pc_headroom_since_mono
            hold_sec = int(cfg["release_hold_sec"])
            if held < hold_sec:
                parts = []
                if self._pc_ev_limited:
                    parts.append(f"EV {self._pc_ev_target_w} W")
                if self._pc_batt_limited:
                    parts.append(f"蓄電池 {self._pc_batt_target_w} W")
                self._pc_reason = f"復帰待機 {int(held)}/{hold_sec}s ({', '.join(parts)} / 余力 {headroom_w:,} W)"
                return

            if self._pc_batt_limited:
                cur_t = self._pc_batt_target_w if self._pc_batt_target_w is not None else 0
                cur_actual = max(0, sample.get("batt_w") or 0)
                if cur_t == 0:
                    cand = min(BATT_DEFAULT_CHARGE_LIMIT_W, (headroom_w // 100) * 100)
                    next_t = cand if cand >= BATT_MIN_EFFECTIVE_CHARGE_W else None
                elif cur_actual > 150:
                    cand = min(BATT_DEFAULT_CHARGE_LIMIT_W, ((cur_actual + headroom_w) // 100) * 100)
                    next_t = cand if (cand == BATT_DEFAULT_CHARGE_LIMIT_W or cand >= cur_t + 300) else None
                else:
                    next_t = BATT_DEFAULT_CHARGE_LIMIT_W

                if next_t is not None:
                    if self._client is None:
                        ok, resp_esv = False, None
                    else:
                        with self._el_lock:
                            ok, resp_esv = self._set_eb_raw_locked(next_t)
                    is_full = next_t >= BATT_DEFAULT_CHARGE_LIMIT_W
                    detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, buy={buy_w}W, headroom={headroom_w}W"
                    if ok:
                        with self._state_lock:
                            self._batt_charge_limit_w = next_t
                            if is_full:
                                self._pc_batt_limited = False
                                self._pc_batt_target_w = None
                            else:
                                self._pc_batt_target_w = next_t
                    self.db.log_control(
                        actor="peak_cut",
                        action=f"{'restore' if is_full else 'release'}_batt:{next_t}W",
                        eoj="027D01",
                        epc="0xEB",
                        before_val=str(cur_t),
                        requested_val=str(next_t),
                        after_val=str(next_t) if ok else None,
                        ok=ok,
                        detail=detail,
                    )
                    self._pc_headroom_since_mono = now_mono

            if self._pc_ev_limited:
                cur_t = self._pc_ev_target_w if self._pc_ev_target_w is not None else 0
                cur_actual = max(0, sample.get("ev_w") or 0)
                if cur_t == 0:
                    cand = min(EV_DEFAULT_CHARGE_LIMIT_W, (headroom_w // 100) * 100)
                    next_t = cand if cand >= EV_MIN_EFFECTIVE_CHARGE_W else None
                elif cur_actual > 150:
                    cand = min(EV_DEFAULT_CHARGE_LIMIT_W, ((cur_actual + headroom_w) // 100) * 100)
                    next_t = cand if (cand == EV_DEFAULT_CHARGE_LIMIT_W or cand >= cur_t + 300) else None
                else:
                    next_t = EV_DEFAULT_CHARGE_LIMIT_W

                if next_t is not None:
                    ok, resp_esv = self._set_ev_charge_power_locked(next_t)
                    is_full = next_t >= EV_DEFAULT_CHARGE_LIMIT_W
                    detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, buy={buy_w}W, headroom={headroom_w}W"
                    if ok:
                        with self._state_lock:
                            self._ev_charge_limit_w = next_t
                            if is_full:
                                self._pc_ev_limited = False
                                self._pc_ev_target_w = None
                            else:
                                self._pc_ev_target_w = next_t
                    self.db.log_control(
                        actor="peak_cut",
                        action=f"{'restore' if is_full else 'release'}_ev:{next_t}W",
                        eoj="027E01",
                        epc="0xEB",
                        before_val=str(cur_t),
                        requested_val=str(next_t),
                        after_val=str(next_t) if ok else None,
                        ok=ok,
                        detail=detail,
                    )
                    self._pc_headroom_since_mono = now_mono

            if not self._pc_ev_limited and not self._pc_batt_limited:
                self._pc_headroom_since_mono = None
                self._pc_fast_poll = buy_w >= int(cfg["fast_poll_w"])
                self._pc_reason = f"高速監視中 ({buy_w:,} W)" if self._pc_fast_poll else f"監視中 ({buy_w:,} W)"
            else:
                parts = []
                if self._pc_ev_limited:
                    parts.append(f"EV {self._pc_ev_target_w} W")
                if self._pc_batt_limited:
                    parts.append(f"蓄電池 {self._pc_batt_target_w} W")
                self._pc_reason = f"段階復帰中 ({', '.join(parts)} / 買電 {buy_w:,} W)"
            return

        self._pc_reason = f"高速監視中 ({buy_w:,} W)" if self._pc_fast_poll else f"監視中 ({buy_w:,} W)"

    def get_peak_cut_status(self) -> dict[str, Any]:
        return {
            "config": self.db.get_peak_cut(),
            "state": {
                "active": self._pc_ev_limited or self._pc_batt_limited,
                "fast_poll": self._pc_fast_poll,
                "last_buy_w": self._pc_last_buy_w,
                "ev_limited": self._pc_ev_limited,
                "ev_target_w": self._pc_ev_target_w,
                "batt_limited": self._pc_batt_limited,
                "batt_target_w": self._pc_batt_target_w,
                "reason": self._pc_reason,
            },
        }

    def update_peak_cut(self, cfg: dict[str, Any], actor: str = "web_ui") -> dict[str, Any]:
        updated = self.db.set_peak_cut(cfg)
        self.db.log_control(
            actor=actor,
            action="update_peak_cut",
            requested_val=json.dumps(updated, ensure_ascii=False),
            ok=True,
        )
        if not updated["enabled"]:
            self._restore_peak_cut("disabled", actor=actor)
            self._pc_fast_poll = False
            self._pc_reason = "OFF"
        else:
            self._pc_reason = "待機中（次回ポーリングで評価）"
        return self.get_peak_cut_status()

    def set_ev_discharge_limit(self, watts: int, actor: str = "web_ui") -> dict[str, Any]:
        if isinstance(watts, bool) or not isinstance(watts, int) or not (0 <= watts <= EV_DEFAULT_DISCHARGE_LIMIT_W):
            raise ValueError(f"EV放電上限は 0〜{EV_DEFAULT_DISCHARGE_LIMIT_W} W の整数で指定してください")
        before_w = self._ev_discharge_limit_w
        ok, resp_esv = self._set_ev_discharge_power_locked(watts)
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}"
        if ok:
            with self._state_lock:
                self._ev_discharge_limit_w = watts
                self._ev_ec_limited = watts == 0
        self.db.log_control(
            actor=actor,
            action=f"set_ev_discharge_limit:{watts}W",
            eoj="027E01",
            epc="0xEC",
            before_val=str(before_w) if before_w is not None else None,
            requested_val=str(watts),
            after_val=str(watts) if ok else None,
            ok=ok,
            detail=detail,
        )
        return {"ok": ok, "before": before_w, "requested": watts, "after": watts if ok else None, "detail": detail}

    def _validate_queue_action(self, action: str, params: dict[str, Any]) -> None:
        if action == "update_guardrails":
            allowed_by_key = {
                "batt_charge_max_pct": {"standby", "auto"},
                "ev_charge_max_pct": {"standby", "auto"},
                "ev_discharge_min_pct": {"ec_zero", "auto", "standby"},
            }
            if not params:
                raise ValueError("update_guardrails params must be non-empty")
            for k, item in params.items():
                if k not in allowed_by_key or not isinstance(item, dict):
                    raise ValueError(f"Invalid guardrail entry: {k}")
                if "pct" in item:
                    pct = item["pct"]
                    if isinstance(pct, bool) or not isinstance(pct, int) or not (5 <= pct <= 100):
                        raise ValueError(f"{k}.pct must be an integer between 5 and 100")
                if "action" in item and str(item["action"]) not in allowed_by_key[k]:
                    raise ValueError(f"{k}.action must be one of {sorted(allowed_by_key[k])}")
        elif action == "set_battery_discharge_min":
            raw_pct = params["pct"]
            if isinstance(raw_pct, bool):
                raise ValueError("pct must be an integer")
            pct = int(raw_pct)
            if not (0 <= pct <= 100) or (pct % 10 != 0):
                raise ValueError("pct must be between 0 and 100 in steps of 10")
        elif action == "set_battery_mode":
            if params.get("mode") not in BATT_MODE_MAP:
                raise ValueError(f"mode must be one of {list(BATT_MODE_MAP)}")
        elif action == "set_ev_mode":
            mode = params.get("mode")
            if mode not in EV_MODE_MAP and mode != "auto":
                raise ValueError(f"mode must be one of {list(EV_MODE_MAP) + ['auto']}")
        elif action == "set_mode_and_schedule":
            raw_mode = params["active_mode"]
            if isinstance(raw_mode, bool) or int(raw_mode) not in (1, 2):
                raise ValueError("active_mode must be 1 (sell) or 2 (green)")
        elif action == "update_solar_batt_priority":
            int_bounds = {
                "target_soc_pct": (20, 100),
                "start_threshold_w": (100, 3000),
                "stop_threshold_w": (0, 2500),
                "margin_w": (0, 1000),
                "max_charge_w": (500, 4000),
            }
            for k, (lo, hi) in int_bounds.items():
                if k in params:
                    val = params[k]
                    if isinstance(val, bool) or not isinstance(val, int) or not (lo <= val <= hi):
                        raise ValueError(f"{k} must be an integer between {lo} and {hi}")
            cur_sbp = self.db.get_solar_batt_priority()
            start_w = params.get("start_threshold_w", cur_sbp["start_threshold_w"])
            stop_w = params.get("stop_threshold_w", cur_sbp["stop_threshold_w"])
            if stop_w >= start_w:
                raise ValueError("stop_threshold_w must be less than start_threshold_w")
        elif action == "set_ev_discharge_limit":
            raw_w = params["watts"]
            if isinstance(raw_w, bool):
                raise ValueError("watts must be an integer")
            watts = int(raw_w)
            if not (0 <= watts <= EV_DEFAULT_DISCHARGE_LIMIT_W):
                raise ValueError(f"watts must be between 0 and {EV_DEFAULT_DISCHARGE_LIMIT_W}")
        elif action == "update_peak_cut":
            int_bounds = {
                "max_grid_buy_w": (3000, 20000),
                "fast_poll_w": (2000, 19000),
                "margin_w": (0, 2000),
                "release_hold_sec": (10, 300),
            }
            for k, (lo, hi) in int_bounds.items():
                if k in params:
                    val = params[k]
                    if isinstance(val, bool) or not isinstance(val, int) or not (lo <= val <= hi):
                        raise ValueError(f"{k} must be an integer between {lo} and {hi}")
            cur_pc = self.db.get_peak_cut()
            max_w = params.get("max_grid_buy_w", cur_pc["max_grid_buy_w"])
            fast_w = params.get("fast_poll_w", cur_pc["fast_poll_w"])
            margin_w = params.get("margin_w", cur_pc["margin_w"])
            if fast_w >= max_w:
                raise ValueError("fast_poll_w must be less than max_grid_buy_w")
            if margin_w >= max_w:
                raise ValueError("margin_w must be less than max_grid_buy_w")
        else:
            raise ValueError(f"Unsupported queue action: {action}")

    def enqueue_command(self, payload: dict[str, Any], actor: str = "api") -> dict[str, Any]:
        label = str(payload.get("label", ""))
        action = str(payload.get("action", ""))
        params = payload.get("params")
        if not isinstance(params, dict):
            raise ValueError("params must be a JSON object")
        conditions = payload.get("conditions")
        if conditions is None:
            conditions = {}
        not_before = payload.get("not_before")
        expires_at = payload.get("expires_at")
        created_by = str(payload.get("created_by") or actor)

        self._validate_queue_action(action, params)
        cmd = self.db.enqueue_command(
            label=label,
            action=action,
            params=params,
            conditions=conditions,
            not_before=not_before,
            expires_at=expires_at,
            created_by=created_by,
        )
        self.db.log_control(
            actor=actor,
            action="enqueue_command",
            requested_val=f"#{cmd['id']} {cmd['label']}",
            ok=True,
            detail=f"action={cmd['action']}",
        )
        return cmd

    def cancel_command(self, cmd_id: int, actor: str = "web_ui") -> bool:
        ok = self.db.cancel_command(cmd_id)
        if ok:
            self.db.log_control(
                actor=actor,
                action="cancel_command",
                requested_val=f"#{cmd_id}",
                ok=True,
            )
        return ok

    def _conditions_met(
        self,
        conditions: dict[str, Any],
        sample: dict[str, Any],
        prev_ev_conn: str | None,
    ) -> bool:
        for key, val in conditions.items():
            if key == "ev_conn":
                if sample.get("ev_conn") != val:
                    return False
            elif key == "ev_reconnected":
                if val and not (prev_ev_conn == "30" and sample.get("ev_conn") == "43"):
                    return False
            elif key == "batt_vendor_mode":
                if sample.get("batt_vendor_mode") != val:
                    return False
            elif key == "batt_soc_gte":
                soc = sample.get("batt_soc")
                if soc is None or soc < val:
                    return False
            elif key == "batt_soc_lte":
                soc = sample.get("batt_soc")
                if soc is None or soc > val:
                    return False
            elif key == "ev_soc_gte":
                soc = sample.get("ev_soc")
                if sample.get("ev_conn") != "43" or soc is None or soc < val:
                    return False
            elif key == "ev_soc_lte":
                soc = sample.get("ev_soc")
                if sample.get("ev_conn") != "43" or soc is None or soc > val:
                    return False
            elif key == "total_pv_w_gte":
                pv = sample.get("total_pv_w")
                if pv is None or pv < val:
                    return False
            elif key == "total_pv_w_lte":
                pv = sample.get("total_pv_w")
                if pv is None or pv > val:
                    return False
            elif key in ("surplus_w_gte", "surplus_w_lte"):
                pv = sample.get("total_pv_w")
                load = sample.get("load_w")
                if pv is None or load is None:
                    return False
                surplus = pv - load
                if key == "surplus_w_gte" and surplus < val:
                    return False
                if key == "surplus_w_lte" and surplus > val:
                    return False
            else:
                return False
        return True

    def _execute_queued_command(self, cmd: dict[str, Any]) -> tuple[bool, str]:
        action = cmd["action"]
        params = cmd["params"]
        actor = f"queue:#{cmd['id']}"
        try:
            if action == "update_guardrails":
                updated = self.update_guardrails(params, actor=actor)
                return True, json.dumps(updated, ensure_ascii=False)
            if action == "set_battery_discharge_min":
                res = self.set_battery_discharge_min(int(params["pct"]), actor=actor)
                return bool(res.get("ok")), str(res.get("detail", ""))
            if action == "set_battery_mode":
                res = self.set_battery_mode(str(params["mode"]), actor=actor)
                return bool(res.get("ok")), str(res.get("detail", ""))
            if action == "set_ev_mode":
                res = self.set_ev_mode(str(params["mode"]), actor=actor)
                return bool(res.get("ok")), str(res.get("detail", ""))
            if action == "set_mode_and_schedule":
                res = self.set_mode_and_schedule(
                    int(params["active_mode"]),
                    sell=params.get("sell"),
                    green=params.get("green"),
                    actor=actor,
                )
                return bool(res.get("ok")), str(res.get("detail", ""))
            if action == "update_solar_batt_priority":
                res = self.update_solar_batt_priority(params, actor=actor)
                return True, json.dumps(res.get("config", {}), ensure_ascii=False)
            if action == "set_ev_discharge_limit":
                res = self.set_ev_discharge_limit(int(params["watts"]), actor=actor)
                return bool(res.get("ok")), str(res.get("detail", ""))
            if action == "update_peak_cut":
                res = self.update_peak_cut(params, actor=actor)
                return True, json.dumps(res.get("config", {}), ensure_ascii=False)
            return False, f"Unknown action: {action}"
        except Exception as exc:
            return False, str(exc)

    def _evaluate_command_queue(self, sample: dict[str, Any]) -> None:
        prev_ev_conn = self._prev_ev_conn
        try:
            now_epoch = sample["ts_epoch"]
            exec_iso = sample.get("ts_iso") or datetime.fromtimestamp(now_epoch, tz=JST).isoformat(timespec="seconds")
            pending = self.db.get_pending_commands()
            for cmd in pending:
                if now_epoch > cmd["expires_epoch"]:
                    self.db.update_command_status(
                        cmd["id"],
                        "expired",
                        executed_iso=exec_iso,
                        result_detail="expired before conditions matched",
                    )
                    self.db.log_control(
                        actor=f"queue:#{cmd['id']}",
                        action="command_expired",
                        requested_val=cmd["label"],
                        ok=False,
                        detail=f"expires_at={cmd['expires_iso']}",
                    )
                    continue
                if cmd["not_before_epoch"] is not None and now_epoch < cmd["not_before_epoch"]:
                    continue
                if not self._conditions_met(cmd["conditions"], sample, prev_ev_conn):
                    continue
                ok, detail = self._execute_queued_command(cmd)
                self.db.update_command_status(
                    cmd["id"],
                    "executed" if ok else "failed",
                    executed_iso=exec_iso,
                    result_detail=detail,
                )
                self.db.log_control(
                    actor=f"queue:#{cmd['id']}",
                    action=f"command_{'executed' if ok else 'failed'}:{cmd['action']}",
                    requested_val=cmd["label"],
                    ok=ok,
                    detail=detail,
                )
        finally:
            self._prev_ev_conn = sample.get("ev_conn")

    def restore_ev_discharge_limit(
        self,
        reason: str,
        actor: str = "guardrail:ev_discharge_min_pct",
    ) -> dict[str, Any] | None:
        if not self._ev_ec_limited and self._ev_discharge_limit_w != 0:
            return None
        before_w = self._ev_discharge_limit_w
        if self._client is None:
            return {"ok": False, "before": before_w, "requested": EV_DEFAULT_DISCHARGE_LIMIT_W, "detail": "no client"}
        ok, resp_esv = self._set_ev_discharge_power_locked(EV_DEFAULT_DISCHARGE_LIMIT_W)
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, reason={reason}"
        if ok:
            with self._state_lock:
                self._ev_ec_limited = False
                self._ev_discharge_limit_w = EV_DEFAULT_DISCHARGE_LIMIT_W
        self.db.log_control(
            actor=actor,
            action=f"restore_ev_discharge_limit:{EV_DEFAULT_DISCHARGE_LIMIT_W}W",
            eoj="027E01",
            epc="0xEC",
            before_val=str(before_w) if before_w is not None else None,
            requested_val=str(EV_DEFAULT_DISCHARGE_LIMIT_W),
            after_val=str(EV_DEFAULT_DISCHARGE_LIMIT_W) if ok else None,
            ok=ok,
            detail=detail,
        )
        return {"ok": ok, "before": before_w, "requested": EV_DEFAULT_DISCHARGE_LIMIT_W, "detail": detail}

    def update_guardrails(self, cfg: dict[str, Any], actor: str = "web_ui") -> dict[str, Any]:
        updated = self.db.set_guardrails(cfg)
        self.db.log_control(
            actor=actor,
            action="update_guardrails",
            requested_val=json.dumps(updated, ensure_ascii=False),
            ok=True,
        )
        ev_min = updated.get("ev_discharge_min_pct", {})
        if (not ev_min.get("enabled") or ev_min.get("action") != "ec_zero") and (
            self._ev_ec_limited or self._ev_discharge_limit_w == 0
        ):
            self.restore_ev_discharge_limit("guardrail_updated", actor=actor)
        return updated

    def _exit_sbp(self, reason: str, *, restore_auto: bool = True) -> None:
        was_active = self._sbp_active
        prev_eb = self._sbp_last_eb_w
        self._sbp_active = False
        self._sbp_last_eb_w = None
        self._sbp_high_surplus_streak = 0
        self._sbp_low_surplus_streak = 0
        self._sbp_reason = reason
        if was_active and reason.startswith("low_surplus"):
            self._sbp_last_exit_mono = time.monotonic()
        if not was_active and prev_eb in (None, 4000):
            return
        if self._client is None:
            return
        with self._el_lock:
            da_ok = True
            if restore_auto:
                da_ok, _ = self._client.set_property(self.config.target_ip, EOJ_BATT, 0xDA, bytes([0x46]))
            eb_ok, _ = self._set_eb_raw_locked(4000)
        if self._prev_settings is not None and restore_auto and da_ok:
            self._prev_settings["batt_mode_da"] = "46"
        self.db.log_control(
            actor="solar_batt_priority",
            action=f"exit:{reason}",
            eoj="027D01",
            epc="0xDA,0xEB",
            before_val=f"eb={prev_eb}W",
            requested_val=f"da=46({restore_auto}),eb=4000W",
            ok=(da_ok and eb_ok),
        )

    def _release_sbp_for_manual(self) -> None:
        if not self._sbp_active and self._sbp_last_eb_w in (None, 4000):
            return
        prev_eb = self._sbp_last_eb_w
        self._sbp_active = False
        self._sbp_last_eb_w = None
        self._sbp_high_surplus_streak = 0
        self._sbp_low_surplus_streak = 0
        self._sbp_reason = "手動操作により解除"
        if prev_eb is not None and prev_eb != 4000 and self._client is not None:
            with self._el_lock:
                self._set_eb_raw_locked(4000)

    def _evaluate_solar_batt_priority(self, sample: dict[str, Any]) -> None:
        cfg = self.db.get_solar_batt_priority()
        total_pv = sample.get("total_pv_w")
        load_w = sample.get("load_w")
        surplus_w = (total_pv - load_w) if (total_pv is not None and load_w is not None) else None
        self._sbp_last_surplus_w = surplus_w

        if not cfg.get("enabled"):
            if self._sbp_active:
                self._exit_sbp("disabled", restore_auto=True)
            else:
                self._sbp_reason = "OFF"
            return

        batt_soc = sample.get("batt_soc")
        if batt_soc is None:
            return
        if batt_soc >= cfg["target_soc_pct"]:
            self._sbp_soc_reached_lockout = True
            if self._sbp_active:
                self._exit_sbp(f"target_soc_reached ({batt_soc}%)", restore_auto=True)
            else:
                self._sbp_reason = f"目標SOC到達 ({batt_soc}%)"
            return
        if self._sbp_soc_reached_lockout and batt_soc <= cfg["target_soc_pct"] - 3:
            self._sbp_soc_reached_lockout = False
        if self._sbp_soc_reached_lockout:
            self._sbp_reason = f"目標SOC到達後待機 ({batt_soc}%)"
            return

        if cfg.get("only_when_ev_connected") and sample.get("ev_conn") != "43":
            if self._sbp_active:
                self._exit_sbp("ev_not_connected", restore_auto=True)
            else:
                self._sbp_reason = "EV未接続（標準グリーン優先）"
            return

        if not self._sbp_active:
            if sample.get("batt_mode_da") != "46" or sample.get("ev_mode_da") not in (None, "40"):
                self._sbp_high_surplus_streak = 0
                self._sbp_reason = "手動/他モード優先中"
                return
            if self._sbp_last_exit_mono > 0.0:
                since_exit = time.monotonic() - self._sbp_last_exit_mono
                if since_exit < SBP_REENTRY_COOLDOWN_SEC:
                    self._sbp_high_surplus_streak = 0
                    rem = int(SBP_REENTRY_COOLDOWN_SEC - since_exit)
                    self._sbp_reason = f"再突入クールダウン中 ({rem}s)"
                    return
            if surplus_w is not None and surplus_w >= cfg["start_threshold_w"]:
                self._sbp_high_surplus_streak += 1
                self._sbp_reason = f"余剰確認中 ({self._sbp_high_surplus_streak}/{SBP_ENTER_STREAK}: {surplus_w} W)"
            else:
                self._sbp_high_surplus_streak = 0
                self._sbp_reason = f"余剰不足 ({surplus_w} W < {cfg['start_threshold_w']} W)"
                return

            if self._sbp_high_surplus_streak >= SBP_ENTER_STREAK:
                target_w = self._compute_sbp_target_w(surplus_w, cfg)
                with self._el_lock:
                    assert self._client is not None
                    # Safety order: throttle 0xEB FIRST, then switch 0xDA=0x42
                    eb_ok, eb_esv = self._set_eb_raw_locked(target_w)
                    da_ok = False
                    da_esv = None
                    if eb_ok:
                        da_ok, da_esv = self._client.set_property(
                            self.config.target_ip, EOJ_BATT, 0xDA, bytes([0x42])
                        )
                    else:
                        log.warning("SBP failed to set 0xEB=%dW before charge; aborting entry", target_w)
                ok = eb_ok and da_ok
                detail = (
                    f"eb_esv={esv_name(eb_esv) if eb_esv is not None else 'timeout'}, "
                    f"da_esv={esv_name(da_esv) if da_esv is not None else 'skipped/timeout'}"
                )
                self.db.log_control(
                    actor="solar_batt_priority",
                    action="enter",
                    eoj="027D01",
                    epc="0xEB,0xDA",
                    requested_val=f"eb={target_w}W,da=42",
                    ok=ok,
                    detail=detail,
                )
                if ok:
                    self._sbp_active = True
                    self._sbp_entered_mono = time.monotonic()
                    self._sbp_last_eb_w = target_w
                    self._sbp_low_surplus_streak = 0
                    self._sbp_high_surplus_streak = 0
                    self._sbp_reason = f"充電制御中 (目標 {target_w} W / 余剰 {surplus_w} W)"
                    if self._prev_settings is not None:
                        self._prev_settings["batt_mode_da"] = "42"
            return

        # Currently active: detect external override
        if sample.get("batt_mode_da") != "42":
            self._exit_sbp("external_override", restore_auto=False)
            return

        if surplus_w is None or surplus_w < cfg["stop_threshold_w"]:
            self._sbp_low_surplus_streak += 1
            dwell = time.monotonic() - self._sbp_entered_mono
            if dwell >= SBP_MIN_DWELL_SEC and self._sbp_low_surplus_streak >= SBP_EXIT_STREAK:
                self._exit_sbp(f"low_surplus ({surplus_w} W)", restore_auto=True)
                return
            if self._sbp_last_eb_w is None or abs(200 - self._sbp_last_eb_w) >= 150:
                with self._el_lock:
                    eb_ok, _ = self._set_eb_raw_locked(200)
                if eb_ok:
                    self._sbp_last_eb_w = 200
            self._sbp_reason = f"低余剰待機 ({self._sbp_low_surplus_streak}/{SBP_EXIT_STREAK}, 200 W制限)"
            return

        self._sbp_low_surplus_streak = 0
        target_w = self._compute_sbp_target_w(surplus_w, cfg)
        if self._sbp_last_eb_w is None or abs(target_w - self._sbp_last_eb_w) >= 150:
            with self._el_lock:
                eb_ok, _ = self._set_eb_raw_locked(target_w)
            if eb_ok:
                self._sbp_last_eb_w = target_w
        self._sbp_reason = f"充電制御中 (目標 {self._sbp_last_eb_w} W / 余剰 {surplus_w} W)"

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                self.poll_once()
                if time.monotonic() - self._last_rollup_ts >= 60.0:
                    self.db.refresh_hourly_summary(hours_back=3, lat=self.config.lat, lon=self.config.lon)
                    self.db.refresh_daily_summary(days_back=3)
                    self._last_rollup_ts = time.monotonic()
            except Exception as exc:
                log.warning("Poll error: %s", exc)
                with self._state_lock:
                    self._last_poll_error = str(exc)
            elapsed = time.monotonic() - started
            interval = PEAK_CUT_FAST_POLL_SEC if self._pc_fast_poll else self.config.poll_interval_sec
            wait_sec = max(1.0, interval - elapsed)
            self._stop_event.wait(wait_sec)

    def _maybe_fetch_weather_on_boot(self) -> None:
        last_str = self.db.get_setting("last_weather_fetch_at")
        should_fetch = True
        if last_str:
            try:
                last_dt = datetime.fromisoformat(last_str)
                age_sec = (datetime.now(JST) - last_dt).total_seconds()
                if age_sec < 3 * 3600:
                    should_fetch = False
            except ValueError:
                pass
        if not should_fetch:
            _, latest_rows = self.db.get_latest_open_meteo_rows("open_meteo_jma")
            if latest_rows and latest_rows[0].get("humidity_pct") is None:
                should_fetch = True
        if should_fetch:
            log.info("Running initial weather forecast fetch...")
            res = fetch_and_store_weather(
                self.db,
                lat=self.config.lat,
                lon=self.config.lon,
                jma_area_code=self.config.jma_area_code,
            )
            log.info("Weather fetch result: %s", res)

    def _maybe_backup_today(self) -> None:
        today_str = datetime.now(JST).strftime("%Y-%m-%d")
        if self.db.get_setting("last_backup_date") == today_str:
            return
        try:
            dest = self.db.backup_to(self.config.backup_dir, keep_days=self.config.backup_keep_days)
            log.info("Daily SQLite backup created: %s", dest)
        except Exception as exc:
            log.warning("Daily backup failed: %s", exc)

    def _scheduler_loop(self) -> None:
        self._maybe_fetch_weather_on_boot()
        self._maybe_backup_today()
        while not self._stop_event.is_set():
            now_jst = datetime.now(JST)
            slot_key = now_jst.strftime("%Y-%m-%d-%H")
            if now_jst.hour in (0, 6, 12, 18) and now_jst.minute >= 5 and slot_key not in self._weather_slots_done:
                self._weather_slots_done.add(slot_key)
                try:
                    res = fetch_and_store_weather(
                        self.db,
                        lat=self.config.lat,
                        lon=self.config.lon,
                        jma_area_code=self.config.jma_area_code,
                    )
                    log.info("Scheduled weather fetch (%s): %s", slot_key, res)
                except Exception as exc:
                    log.warning("Scheduled weather fetch error: %s", exc)

            if now_jst.hour == 3 and now_jst.minute >= 15:
                self._maybe_backup_today()

            self._stop_event.wait(30.0)

    def get_status(self) -> dict[str, Any]:
        with self._state_lock:
            sample = dict(self._latest_sample) if self._latest_sample else None
            last_error = self._last_poll_error
            ev_discharge_limit_w = self._ev_discharge_limit_w
            ev_charge_limit_w = self._ev_charge_limit_w
            batt_charge_limit_w = self._batt_charge_limit_w
        schedule = parse_f4_schedule(sample.get("batt_schedule_f4")) if sample else None
        return {
            "online": sample is not None and last_error is None,
            "last_error": last_error,
            "telemetry": sample,
            "schedule": schedule,
            "ev_discharge_limit_w": ev_discharge_limit_w,
            "ev_charge_limit_w": ev_charge_limit_w,
            "batt_charge_limit_w": batt_charge_limit_w,
            "guardrails": self.db.get_guardrails(),
            "solar_batt_priority": self.get_solar_batt_priority_status(),
            "peak_cut": self.get_peak_cut_status(),
            "stats": self.db.get_db_stats(),
        }

    def get_solar_batt_priority_status(self) -> dict[str, Any]:
        return {
            "config": self.db.get_solar_batt_priority(),
            "state": {
                "active": self._sbp_active,
                "target_w": self._sbp_last_eb_w,
                "surplus_w": self._sbp_last_surplus_w,
                "reason": self._sbp_reason,
            },
        }

    def update_solar_batt_priority(self, cfg: dict[str, Any], actor: str = "web_ui") -> dict[str, Any]:
        updated = self.db.set_solar_batt_priority(cfg)
        self.db.log_control(
            actor=actor,
            action="update_solar_batt_priority",
            requested_val=f"enabled={updated['enabled']},target_soc={updated['target_soc_pct']}%",
            ok=True,
        )
        if not updated["enabled"]:
            self._sbp_soc_reached_lockout = False
            self._sbp_last_exit_mono = 0.0
            self._exit_sbp("disabled", restore_auto=True)
            self._sbp_reason = "OFF"
        else:
            self._sbp_soc_reached_lockout = False
            self._sbp_last_exit_mono = 0.0
            self._sbp_reason = "待機中（次回ポーリングで評価）"
        return self.get_solar_batt_priority_status()

    def set_battery_charge_power(self, watts: int, actor: str = "web_ui") -> dict[str, Any]:
        if not isinstance(watts, int) or not (0 <= watts <= 4000):
            raise ValueError("充電電力上限は 0〜4000 W で指定してください")
        with self._el_lock:
            before = _u32(self._get(EOJ_BATT, 0xEB))
            ok, resp_esv = self._set_eb_raw_locked(watts)
            time.sleep(0.5)
            after = _u32(self._get(EOJ_BATT, 0xEB))
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}"
        self.db.log_control(
            actor=actor,
            action="set_battery_charge_power",
            eoj="027D01",
            epc="0xEB",
            before_val=str(before),
            requested_val=str(watts),
            after_val=str(after),
            ok=ok,
            detail=detail,
        )
        return {"ok": ok, "before": before, "requested": watts, "after": after, "detail": detail}

    def set_battery_discharge_min(self, pct: int, actor: str = "web_ui") -> dict[str, Any]:
        if not isinstance(pct, int) or not (0 <= pct <= 100) or (pct % 10 != 0):
            raise ValueError("放電下限は 0〜100 の 10% 刻みで指定してください")
        edt = bytes([pct])
        with self._el_lock:
            assert self._client is not None
            before = _u8(self._get(EOJ_BATT, 0xF2))
            ok, resp_esv = self._client.set_property(self.config.target_ip, EOJ_BATT, 0xF2, edt)
            time.sleep(0.6)
            after = _u8(self._get(EOJ_BATT, 0xF2))
        if ok and self._prev_settings is not None:
            self._prev_settings["batt_discharge_min_pct"] = after
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}"
        self.db.log_control(
            actor=actor,
            action="set_battery_discharge_min",
            eoj="027D01",
            epc="0xF2",
            before_val=str(before),
            requested_val=str(pct),
            after_val=str(after),
            ok=ok,
            detail=detail,
        )
        return {"ok": ok, "before": before, "requested": pct, "after": after, "detail": detail}

    def set_mode_and_schedule(
        self,
        active_mode: int,
        sell: dict[str, Any] | None = None,
        green: dict[str, Any] | None = None,
        actor: str = "web_ui",
    ) -> dict[str, Any]:
        if actor == "web_ui":
            self._release_sbp_for_manual()
        with self._el_lock:
            assert self._client is not None
            before_raw = self._get(EOJ_BATT, 0xF4)
            before_hex = _hex(before_raw)
            cur_sched = parse_f4_schedule(before_hex)
            if cur_sched is None:
                raise RuntimeError("現在の 0xF4 スケジュールを読み取れませんでした")
            new_sell = sell if sell is not None else cur_sched["sell"]
            new_green = green if green is not None else cur_sched["green"]
            payload = encode_f4_schedule(active_mode, new_sell, new_green)
            ok, resp_esv = self._client.set_property(self.config.target_ip, EOJ_BATT, 0xF4, payload)
            time.sleep(0.8)
            after_hex = _hex(self._get(EOJ_BATT, 0xF4))
            after_f0 = _hex(self._get(EOJ_BATT, 0xF0))
        if ok and self._prev_settings is not None:
            self._prev_settings["batt_schedule_f4"] = after_hex
            self._prev_settings["batt_vendor_mode"] = after_f0
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, f0={after_f0}"
        self.db.log_control(
            actor=actor,
            action="set_mode_and_schedule",
            eoj="027D01",
            epc="0xF4",
            before_val=before_hex,
            requested_val=payload.hex().upper(),
            after_val=after_hex,
            ok=ok,
            detail=detail,
        )
        return {
            "ok": ok,
            "before": before_hex,
            "after": after_hex,
            "schedule": parse_f4_schedule(after_hex),
            "batt_vendor_mode": after_f0,
            "detail": detail,
        }

    def set_battery_mode(self, mode: str, actor: str = "web_ui") -> dict[str, Any]:
        if mode not in BATT_MODE_MAP:
            raise ValueError(f"mode must be one of {list(BATT_MODE_MAP)}")
        if actor == "web_ui":
            self._release_sbp_for_manual()
        code = BATT_MODE_MAP[mode]
        with self._el_lock:
            assert self._client is not None
            before = _hex(self._get(EOJ_BATT, 0xDA))
            ok, resp_esv = self._client.set_property(self.config.target_ip, EOJ_BATT, 0xDA, bytes([code]))
            time.sleep(0.8)
            after = _hex(self._get(EOJ_BATT, 0xDA))
            after_f0 = _hex(self._get(EOJ_BATT, 0xF0))
        if ok and self._prev_settings is not None:
            self._prev_settings["batt_mode_da"] = after
            self._prev_settings["batt_vendor_mode"] = after_f0
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, f0={after_f0}"
        self.db.log_control(
            actor=actor,
            action=f"set_battery_mode:{mode}",
            eoj="027D01",
            epc="0xDA",
            before_val=before,
            requested_val=f"{code:02X}",
            after_val=after,
            ok=ok,
            detail=detail,
        )
        return {"ok": ok, "mode": mode, "before": before, "after": after, "batt_vendor_mode": after_f0, "detail": detail}

    def set_ev_mode(self, mode: str, actor: str = "web_ui") -> dict[str, Any]:
        if mode == "auto":
            res = self.set_battery_mode("auto", actor=actor)
            return {**res, "ev_mode": "auto"}
        if mode not in EV_MODE_MAP:
            raise ValueError(f"mode must be one of {list(EV_MODE_MAP) + ['auto']}")
        if actor == "web_ui":
            self._release_sbp_for_manual()
        code = EV_MODE_MAP[mode]
        with self._el_lock:
            assert self._client is not None
            ev_conn = _hex(self._get(EOJ_EV, 0xC7))
            if mode in ("charge", "discharge") and ev_conn != "43":
                detail = f"EVコネクタ未接続またはロック解除中 (0xC7={ev_conn})"
                self.db.log_control(
                    actor=actor,
                    action=f"set_ev_mode:{mode}",
                    eoj="027E01",
                    epc="0xDA",
                    requested_val=f"{code:02X}",
                    ok=False,
                    detail=detail,
                )
                return {"ok": False, "mode": mode, "detail": detail}
            before = _hex(self._get(EOJ_EV, 0xDA))
            ok, resp_esv = self._client.set_property(self.config.target_ip, EOJ_EV, 0xDA, bytes([code]))
            time.sleep(0.8)
            after = _hex(self._get(EOJ_EV, 0xDA))
            after_f0 = _hex(self._get(EOJ_BATT, 0xF0))
            after_bda = _hex(self._get(EOJ_BATT, 0xDA))
        if ok and self._prev_settings is not None:
            self._prev_settings["ev_mode_da"] = after
            self._prev_settings["batt_vendor_mode"] = after_f0
            self._prev_settings["batt_mode_da"] = after_bda
        detail = f"esv={esv_name(resp_esv) if resp_esv is not None else 'timeout'}, f0={after_f0}"
        self.db.log_control(
            actor=actor,
            action=f"set_ev_mode:{mode}",
            eoj="027E01",
            epc="0xDA",
            before_val=before,
            requested_val=f"{code:02X}",
            after_val=after,
            ok=ok,
            detail=detail,
        )
        return {"ok": ok, "mode": mode, "before": before, "after": after, "batt_vendor_mode": after_f0, "detail": detail}

    def run_manual_backup(self) -> dict[str, Any]:
        dest = self.db.backup_to(self.config.backup_dir, keep_days=self.config.backup_keep_days)
        self.db.log_control(
            actor="web_ui",
            action="manual_backup",
            ok=True,
            detail=dest,
        )
        return {"ok": True, "backup_path": dest, "stats": self.db.get_db_stats()}
