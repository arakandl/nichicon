"""SQLite WAL storage, hourly ML rollups, CSV exports, and safe online backups."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from .solar_geom import solar_position

JST = timezone(timedelta(hours=9))

DEFAULT_GUARDRAILS: dict[str, Any] = {
    "batt_charge_max_pct": {"enabled": False, "pct": 90, "action": "standby"},
    "ev_charge_max_pct": {"enabled": False, "pct": 80, "action": "auto"},
    "ev_discharge_min_pct": {"enabled": False, "pct": 40, "action": "ec_zero"},
}

DEFAULT_SOLAR_BATT_PRIORITY: dict[str, Any] = {
    "enabled": False,
    "target_soc_pct": 90,
    "start_threshold_w": 500,
    "stop_threshold_w": 200,
    "margin_w": 100,
    "max_charge_w": 4000,
    "only_when_ev_connected": True,
}

DEFAULT_PEAK_CUT: dict[str, Any] = {
    "enabled": False,
    "max_grid_buy_w": 13000,
    "fast_poll_w": 10000,
    "margin_w": 300,
    "release_hold_sec": 45,
}

QUEUE_ALLOWED_ACTIONS = {
    "update_guardrails",
    "set_battery_discharge_min",
    "set_battery_mode",
    "set_ev_mode",
    "set_mode_and_schedule",
    "update_solar_batt_priority",
    "set_ev_discharge_limit",
    "update_peak_cut",
}

QUEUE_NUMERIC_CONDITIONS = {
    "batt_soc_gte",
    "batt_soc_lte",
    "ev_soc_gte",
    "ev_soc_lte",
    "total_pv_w_gte",
    "total_pv_w_lte",
    "surplus_w_gte",
    "surplus_w_lte",
}

QUEUE_ALLOWED_CONDITIONS = QUEUE_NUMERIC_CONDITIONS | {
    "ev_conn",
    "ev_reconnected",
    "batt_vendor_mode",
}

TELEMETRY_COLUMNS = (
    "ts_epoch",
    "ts_iso",
    "pv_w",
    "pv_cum_gen_wh",
    "pv_cum_sold_wh",
    "pv_restraint_b2",
    "pv_restraint_d1",
    "pv_limit_a0",
    "pv_limit_e5",
    "grid_w",
    "load_w",
    "ext_pv_w",
    "total_pv_w",
    "pcs_net_w",
    "pcs_cum_in_wh",
    "pcs_cum_out_wh",
    "batt_soc",
    "batt_rem_wh",
    "batt_soh",
    "batt_w",
    "batt_status",
    "batt_mode_da",
    "batt_vendor_mode",
    "batt_discharge_min_pct",
    "batt_schedule_f4",
    "batt_cum_chg_wh",
    "batt_cum_dis_wh",
    "ev_conn",
    "ev_soc",
    "ev_rem_wh",
    "ev_w",
    "ev_current_01a",
    "ev_voltage_v",
    "ev_mode_da",
    "ev_cum_chg_wh",
    "ev_cum_dis_wh",
)

WEATHER_COLUMNS = (
    "source",
    "issued_at",
    "issued_epoch",
    "target_time",
    "target_epoch",
    "lead_hours",
    "temp_c",
    "humidity_pct",
    "cloud_cover_pct",
    "cloud_low_pct",
    "cloud_mid_pct",
    "cloud_high_pct",
    "shortwave_wm2",
    "direct_wm2",
    "diffuse_wm2",
    "precip_mm",
    "weather_code",
    "sunshine_sec",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_epoch REAL NOT NULL,
    ts_iso TEXT NOT NULL,
    pv_w INTEGER,
    pv_cum_gen_wh INTEGER,
    pv_cum_sold_wh INTEGER,
    pv_restraint_b2 TEXT,
    pv_restraint_d1 TEXT,
    pv_limit_a0 INTEGER,
    pv_limit_e5 INTEGER,
    grid_w INTEGER,
    load_w INTEGER,
    ext_pv_w INTEGER,
    total_pv_w INTEGER,
    pcs_net_w INTEGER,
    pcs_cum_in_wh INTEGER,
    pcs_cum_out_wh INTEGER,
    batt_soc INTEGER,
    batt_rem_wh INTEGER,
    batt_soh INTEGER,
    batt_w INTEGER,
    batt_status TEXT,
    batt_mode_da TEXT,
    batt_vendor_mode TEXT,
    batt_discharge_min_pct INTEGER,
    batt_schedule_f4 TEXT,
    batt_cum_chg_wh INTEGER,
    batt_cum_dis_wh INTEGER,
    ev_conn TEXT,
    ev_soc INTEGER,
    ev_rem_wh INTEGER,
    ev_w INTEGER,
    ev_current_01a INTEGER,
    ev_voltage_v INTEGER,
    ev_mode_da TEXT,
    ev_cum_chg_wh INTEGER,
    ev_cum_dis_wh INTEGER
);
CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry(ts_epoch);

CREATE TABLE IF NOT EXISTS hourly_summary (
    hour_iso TEXT PRIMARY KEY,
    hour_epoch REAL NOT NULL,
    sample_count INTEGER NOT NULL,
    pv_avg_w REAL,
    pv_max_w INTEGER,
    ext_pv_avg_w REAL,
    ext_pv_max_w INTEGER,
    total_pv_avg_w REAL,
    pv_gen_wh REAL,
    pv_sold_wh REAL,
    ext_pv_est_wh REAL,
    load_avg_w REAL,
    load_est_wh REAL,
    grid_avg_w REAL,
    grid_buy_est_wh REAL,
    grid_sell_est_wh REAL,
    batt_soc_avg REAL,
    batt_soc_min INTEGER,
    batt_soc_max INTEGER,
    batt_chg_wh REAL,
    batt_dis_wh REAL,
    ev_soc_avg REAL,
    ev_chg_wh REAL,
    ev_dis_wh REAL,
    ev_connected_ratio REAL,
    curtailed_flag INTEGER NOT NULL DEFAULT 0,
    solar_elev_deg REAL,
    solar_azim_deg REAL
);
CREATE INDEX IF NOT EXISTS idx_hourly_epoch ON hourly_summary(hour_epoch);

CREATE TABLE IF NOT EXISTS weather_forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    issued_epoch REAL NOT NULL,
    target_time TEXT NOT NULL,
    target_epoch REAL NOT NULL,
    lead_hours INTEGER NOT NULL,
    temp_c REAL,
    humidity_pct REAL,
    cloud_cover_pct REAL,
    cloud_low_pct REAL,
    cloud_mid_pct REAL,
    cloud_high_pct REAL,
    shortwave_wm2 REAL,
    direct_wm2 REAL,
    diffuse_wm2 REAL,
    precip_mm REAL,
    weather_code INTEGER,
    sunshine_sec REAL,
    UNIQUE(source, issued_at, target_time)
);
CREATE INDEX IF NOT EXISTS idx_weather_lookup
    ON weather_forecasts(target_epoch, source, lead_hours);

CREATE TABLE IF NOT EXISTS jma_forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fetched_at TEXT NOT NULL,
    report_datetime TEXT NOT NULL UNIQUE,
    raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS control_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_epoch REAL NOT NULL,
    ts_iso TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    eoj TEXT,
    epc TEXT,
    before_val TEXT,
    requested_val TEXT,
    after_val TEXT,
    ok INTEGER NOT NULL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_control_log_ts ON control_log(ts_epoch);

CREATE TABLE IF NOT EXISTS daily_summary (
    date_jst TEXT PRIMARY KEY,
    weekday INTEGER NOT NULL,
    is_weekend INTEGER NOT NULL,
    hours_covered INTEGER NOT NULL,
    load_total_kwh REAL,
    load_day_kwh REAL,
    load_night_kwh REAL,
    pv_ess_kwh REAL,
    pv_ext_kwh REAL,
    pv_total_kwh REAL,
    grid_sell_kwh REAL,
    grid_buy_total_kwh REAL,
    grid_buy_day_kwh REAL,
    grid_buy_night_kwh REAL,
    batt_chg_kwh REAL,
    batt_dis_kwh REAL,
    ev_chg_kwh REAL,
    ev_dis_kwh REAL,
    temp_avg_c REAL,
    temp_min_c REAL,
    temp_max_c REAL,
    humidity_avg_pct REAL,
    radiation_kwh_m2 REAL,
    cloud_daytime_pct REAL,
    precip_mm REAL,
    hdd_18 REAL,
    cdd_24 REAL
);

CREATE TABLE IF NOT EXISTS ev_trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    departed_iso TEXT NOT NULL,
    departed_epoch REAL NOT NULL,
    departed_soc INTEGER,
    departed_rem_wh INTEGER,
    returned_iso TEXT NOT NULL,
    returned_epoch REAL NOT NULL,
    returned_soc INTEGER,
    returned_rem_wh INTEGER,
    used_wh INTEGER,
    away_minutes REAL
);
CREATE INDEX IF NOT EXISTS idx_ev_trips_ret ON ev_trips(returned_epoch);

CREATE TABLE IF NOT EXISTS command_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_iso TEXT NOT NULL,
    created_epoch REAL NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'assistant',
    label TEXT NOT NULL,
    not_before_iso TEXT,
    not_before_epoch REAL,
    expires_iso TEXT NOT NULL,
    expires_epoch REAL NOT NULL,
    conditions_json TEXT NOT NULL,
    action TEXT NOT NULL,
    params_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    executed_iso TEXT,
    result_detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_command_queue_status ON command_queue(status, not_before_epoch);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now_jst_iso() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


def _parse_iso_jst(text: str) -> tuple[str, float]:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Timestamp must be a non-empty ISO 8601 string")
    dt = datetime.fromisoformat(text.strip())
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=JST)
    dt_jst = dt.astimezone(JST)
    return dt_jst.isoformat(timespec="seconds"), dt_jst.timestamp()


def _counter_delta(values: list[int | None]) -> float | None:
    clean = [v for v in values if v is not None]
    if len(clean) < 2:
        return None
    total = 0
    prev = clean[0]
    for cur in clean[1:]:
        if cur >= prev:
            total += cur - prev
        prev = cur
    return float(total)


def _avg(values: list[int | float | None]) -> float | None:
    clean = [v for v in values if v is not None]
    if not clean:
        return None
    return round(sum(clean) / len(clean), 2)


def _safe_max(values: list[int | None]) -> int | None:
    clean = [v for v in values if v is not None]
    return max(clean) if clean else None


def _safe_min(values: list[int | None]) -> int | None:
    clean = [v for v in values if v is not None]
    return min(clean) if clean else None


def _integrate_wh(samples: list[tuple[float, int | None]], *, sign: str = "all") -> float | None:
    """Trapezoidal integration of instantaneous W over time (capped at 120s gap)."""
    total_ws = 0.0
    used = 0
    for i in range(1, len(samples)):
        t0, p0 = samples[i - 1]
        t1, p1 = samples[i]
        if p0 is None or p1 is None:
            continue
        dt = t1 - t0
        if dt <= 0 or dt > 120.0:
            continue
        if sign == "pos":
            v0, v1 = max(0, p0), max(0, p1)
        elif sign == "neg_abs":
            v0, v1 = max(0, -p0), max(0, -p1)
        else:
            v0, v1 = float(p0), float(p1)
        total_ws += 0.5 * (v0 + v1) * dt
        used += 1
    if used == 0:
        return None
    return round(total_ws / 3600.0, 2)


class Database:
    """Thread-safe SQLite database wrapper."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=10000;")
            self._conn.executescript(SCHEMA_SQL)
            self._migrate_schema()
            self._conn.commit()

    def _migrate_schema(self) -> None:
        cols = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(weather_forecasts)").fetchall()
        }
        if "humidity_pct" not in cols:
            self._conn.execute("ALTER TABLE weather_forecasts ADD COLUMN humidity_pct REAL")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def insert_telemetry(self, sample: dict[str, Any]) -> None:
        placeholders = ", ".join("?" for _ in TELEMETRY_COLUMNS)
        cols = ", ".join(TELEMETRY_COLUMNS)
        values = [sample.get(c) for c in TELEMETRY_COLUMNS]
        with self._lock:
            self._conn.execute(
                f"INSERT INTO telemetry ({cols}) VALUES ({placeholders})",
                values,
            )
            self._conn.commit()

    def get_latest_telemetry(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM telemetry ORDER BY ts_epoch DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row is not None else None

    def get_history(self, range_key: str = "24h") -> list[dict[str, Any]]:
        now = time.time()
        specs = {
            "1h": (3600, 0),
            "6h": (6 * 3600, 60),
            "24h": (24 * 3600, 300),
            "7d": (7 * 24 * 3600, 1800),
        }
        window_sec, bucket_sec = specs.get(range_key, specs["24h"])
        since = now - window_sec
        with self._lock:
            if bucket_sec == 0:
                rows = self._conn.execute(
                    """
                    SELECT ts_epoch, ts_iso, pv_w, ext_pv_w, total_pv_w, load_w,
                           grid_w, batt_w, batt_soc, ev_w, ev_soc, ev_conn
                    FROM telemetry
                    WHERE ts_epoch >= ?
                    ORDER BY ts_epoch ASC
                    """,
                    (since,),
                ).fetchall()
                return [dict(r) for r in rows]

            rows = self._conn.execute(
                """
                SELECT
                    CAST(ts_epoch / ? AS INTEGER) * ? AS ts_epoch,
                    MIN(ts_iso) AS ts_iso,
                    ROUND(AVG(pv_w), 1) AS pv_w,
                    ROUND(AVG(ext_pv_w), 1) AS ext_pv_w,
                    ROUND(AVG(total_pv_w), 1) AS total_pv_w,
                    ROUND(AVG(load_w), 1) AS load_w,
                    ROUND(AVG(grid_w), 1) AS grid_w,
                    ROUND(AVG(batt_w), 1) AS batt_w,
                    ROUND(AVG(batt_soc), 1) AS batt_soc,
                    ROUND(AVG(ev_w), 1) AS ev_w,
                    ROUND(AVG(ev_soc), 1) AS ev_soc
                FROM telemetry
                WHERE ts_epoch >= ?
                GROUP BY CAST(ts_epoch / ? AS INTEGER)
                ORDER BY ts_epoch ASC
                """,
                (bucket_sec, bucket_sec, since, bucket_sec),
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["ts_iso"] = datetime.fromtimestamp(d["ts_epoch"], tz=JST).isoformat(
                    timespec="seconds"
                )
                result.append(d)
            return result

    def refresh_hourly_summary(
        self,
        hours_back: int = 3,
        lat: float = 35.6812,
        lon: float = 139.7671,
    ) -> int:
        now_jst = datetime.now(JST).replace(minute=0, second=0, microsecond=0)
        start_jst = now_jst - timedelta(hours=max(1, hours_back))
        since_epoch = start_jst.timestamp()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM telemetry WHERE ts_epoch >= ? ORDER BY ts_epoch ASC",
                (since_epoch,),
            ).fetchall()

        buckets: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            dt = datetime.fromtimestamp(r["ts_epoch"], tz=JST)
            hour_dt = dt.replace(minute=0, second=0, microsecond=0)
            key = hour_dt.isoformat(timespec="seconds")
            buckets.setdefault(key, []).append(r)

        if not buckets:
            return 0

        upserted = 0
        with self._lock:
            for hour_iso, group in sorted(buckets.items()):
                hour_dt = datetime.fromisoformat(hour_iso)
                hour_epoch = hour_dt.timestamp()
                mid_utc = (hour_dt + timedelta(minutes=30)).astimezone(timezone.utc)
                elev, azim = solar_position(mid_utc, lat, lon)

                pv_vals = [g["pv_w"] for g in group]
                ext_vals = [g["ext_pv_w"] for g in group]
                tot_vals = [g["total_pv_w"] for g in group]
                load_vals = [g["load_w"] for g in group]
                grid_vals = [g["grid_w"] for g in group]
                bsoc_vals = [g["batt_soc"] for g in group]
                esoc_vals = [g["ev_soc"] for g in group]
                ev_conn_ratio = round(
                    sum(1 for g in group if g["ev_conn"] == "43") / len(group), 3
                )
                curtailed = int(
                    any(
                        (g["pv_restraint_b2"] not in (None, "", "41"))
                        or (g["pv_restraint_d1"] not in (None, "", "44"))
                        or (g["pv_limit_a0"] is not None and g["pv_limit_a0"] < 100)
                        or (g["pv_limit_e5"] is not None and g["pv_limit_e5"] < 100)
                        for g in group
                    )
                )

                params = (
                    hour_iso,
                    hour_epoch,
                    len(group),
                    _avg(pv_vals),
                    _safe_max(pv_vals),
                    _avg(ext_vals),
                    _safe_max(ext_vals),
                    _avg(tot_vals),
                    _counter_delta([g["pv_cum_gen_wh"] for g in group]),
                    _counter_delta([g["pv_cum_sold_wh"] for g in group]),
                    _integrate_wh([(g["ts_epoch"], g["ext_pv_w"]) for g in group], sign="pos"),
                    _avg(load_vals),
                    _integrate_wh([(g["ts_epoch"], g["load_w"]) for g in group], sign="pos"),
                    _avg(grid_vals),
                    _integrate_wh([(g["ts_epoch"], g["grid_w"]) for g in group], sign="neg_abs"),
                    _integrate_wh([(g["ts_epoch"], g["grid_w"]) for g in group], sign="pos"),
                    _avg(bsoc_vals),
                    _safe_min(bsoc_vals),
                    _safe_max(bsoc_vals),
                    _counter_delta([g["batt_cum_chg_wh"] for g in group]),
                    _counter_delta([g["batt_cum_dis_wh"] for g in group]),
                    _avg(esoc_vals),
                    _counter_delta([g["ev_cum_chg_wh"] for g in group]),
                    _counter_delta([g["ev_cum_dis_wh"] for g in group]),
                    ev_conn_ratio,
                    curtailed,
                    elev,
                    azim,
                )
                self._conn.execute(
                    """
                    INSERT INTO hourly_summary (
                        hour_iso, hour_epoch, sample_count,
                        pv_avg_w, pv_max_w, ext_pv_avg_w, ext_pv_max_w, total_pv_avg_w,
                        pv_gen_wh, pv_sold_wh, ext_pv_est_wh,
                        load_avg_w, load_est_wh,
                        grid_avg_w, grid_buy_est_wh, grid_sell_est_wh,
                        batt_soc_avg, batt_soc_min, batt_soc_max, batt_chg_wh, batt_dis_wh,
                        ev_soc_avg, ev_chg_wh, ev_dis_wh, ev_connected_ratio,
                        curtailed_flag, solar_elev_deg, solar_azim_deg
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    ON CONFLICT(hour_iso) DO UPDATE SET
                        hour_epoch=excluded.hour_epoch,
                        sample_count=excluded.sample_count,
                        pv_avg_w=excluded.pv_avg_w,
                        pv_max_w=excluded.pv_max_w,
                        ext_pv_avg_w=excluded.ext_pv_avg_w,
                        ext_pv_max_w=excluded.ext_pv_max_w,
                        total_pv_avg_w=excluded.total_pv_avg_w,
                        pv_gen_wh=excluded.pv_gen_wh,
                        pv_sold_wh=excluded.pv_sold_wh,
                        ext_pv_est_wh=excluded.ext_pv_est_wh,
                        load_avg_w=excluded.load_avg_w,
                        load_est_wh=excluded.load_est_wh,
                        grid_avg_w=excluded.grid_avg_w,
                        grid_buy_est_wh=excluded.grid_buy_est_wh,
                        grid_sell_est_wh=excluded.grid_sell_est_wh,
                        batt_soc_avg=excluded.batt_soc_avg,
                        batt_soc_min=excluded.batt_soc_min,
                        batt_soc_max=excluded.batt_soc_max,
                        batt_chg_wh=excluded.batt_chg_wh,
                        batt_dis_wh=excluded.batt_dis_wh,
                        ev_soc_avg=excluded.ev_soc_avg,
                        ev_chg_wh=excluded.ev_chg_wh,
                        ev_dis_wh=excluded.ev_dis_wh,
                        ev_connected_ratio=excluded.ev_connected_ratio,
                        curtailed_flag=excluded.curtailed_flag,
                        solar_elev_deg=excluded.solar_elev_deg,
                        solar_azim_deg=excluded.solar_azim_deg
                    """,
                    params,
                )
                upserted += 1
            self._conn.commit()
        return upserted

    def upsert_weather_forecasts(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        cols = ", ".join(WEATHER_COLUMNS)
        placeholders = ", ".join("?" for _ in WEATHER_COLUMNS)
        with self._lock:
            cur = self._conn.executemany(
                f"INSERT OR REPLACE INTO weather_forecasts ({cols}) VALUES ({placeholders})",
                [[r.get(c) for c in WEATHER_COLUMNS] for r in rows],
            )
            self._conn.commit()
            return cur.rowcount

    def upsert_jma_forecast(self, fetched_at: str, report_datetime: str, raw_json: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jma_forecasts (fetched_at, report_datetime, raw_json)
                VALUES (?, ?, ?)
                ON CONFLICT(report_datetime) DO UPDATE SET
                    fetched_at=excluded.fetched_at,
                    raw_json=excluded.raw_json
                """,
                (fetched_at, report_datetime, raw_json),
            )
            self._conn.commit()

    def get_latest_open_meteo_rows(self, source: str) -> tuple[str | None, list[dict[str, Any]]]:
        with self._lock:
            issued_row = self._conn.execute(
                "SELECT issued_at FROM weather_forecasts WHERE source = ? ORDER BY issued_epoch DESC LIMIT 1",
                (source,),
            ).fetchone()
            if issued_row is None:
                return None, []
            issued_at = issued_row["issued_at"]
            rows = self._conn.execute(
                """
                SELECT * FROM weather_forecasts
                WHERE source = ? AND issued_at = ?
                ORDER BY target_epoch ASC
                """,
                (source, issued_at),
            ).fetchall()
            return issued_at, [dict(r) for r in rows]

    def get_latest_jma_forecast(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT fetched_at, report_datetime, raw_json FROM jma_forecasts ORDER BY report_datetime DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row is not None else None

    def log_control(
        self,
        *,
        actor: str,
        action: str,
        eoj: str | None = None,
        epc: str | None = None,
        before_val: str | None = None,
        requested_val: str | None = None,
        after_val: str | None = None,
        ok: bool = True,
        detail: str | None = None,
    ) -> None:
        now = time.time()
        iso = datetime.fromtimestamp(now, tz=JST).isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO control_log (
                    ts_epoch, ts_iso, actor, action, eoj, epc,
                    before_val, requested_val, after_val, ok, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, iso, actor, action, eoj, epc, before_val, requested_val, after_val, int(ok), detail),
            )
            self._conn.commit()

    def get_control_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM control_log ORDER BY ts_epoch DESC LIMIT ?",
                (max(1, min(500, limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value_json FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return default
        return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json=excluded.value_json,
                    updated_at=excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), _now_jst_iso()),
            )
            self._conn.commit()

    def get_guardrails(self) -> dict[str, Any]:
        saved = self.get_setting("guardrails")
        merged = json.loads(json.dumps(DEFAULT_GUARDRAILS))
        if isinstance(saved, dict):
            for k in DEFAULT_GUARDRAILS:
                if isinstance(saved.get(k), dict):
                    merged[k].update(saved[k])
        return merged

    def set_guardrails(self, cfg: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_guardrails()
        allowed_by_key = {
            "batt_charge_max_pct": {"standby", "auto"},
            "ev_charge_max_pct": {"standby", "auto"},
            "ev_discharge_min_pct": {"ec_zero", "auto", "standby"},
        }
        for key in DEFAULT_GUARDRAILS:
            if key not in cfg or not isinstance(cfg[key], dict):
                continue
            item = cfg[key]
            if "enabled" in item:
                cur[key]["enabled"] = bool(item["enabled"])
            if "pct" in item:
                pct = int(item["pct"])
                if not (5 <= pct <= 100):
                    raise ValueError(f"{key}.pct must be between 5 and 100")
                cur[key]["pct"] = pct
            if "action" in item:
                act = str(item["action"])
                allowed_actions = allowed_by_key[key]
                if act not in allowed_actions:
                    raise ValueError(f"{key}.action must be one of {sorted(allowed_actions)}")
                cur[key]["action"] = act
        self.set_setting("guardrails", cur)
        return cur

    def get_solar_batt_priority(self) -> dict[str, Any]:
        saved = self.get_setting("solar_batt_priority")
        merged = dict(DEFAULT_SOLAR_BATT_PRIORITY)
        if isinstance(saved, dict):
            for k in DEFAULT_SOLAR_BATT_PRIORITY:
                if k in saved:
                    merged[k] = saved[k]
        return merged

    def set_solar_batt_priority(self, cfg: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_solar_batt_priority()
        if "enabled" in cfg:
            cur["enabled"] = bool(cfg["enabled"])
        if "only_when_ev_connected" in cfg:
            cur["only_when_ev_connected"] = bool(cfg["only_when_ev_connected"])
        int_bounds = {
            "target_soc_pct": (20, 100),
            "start_threshold_w": (100, 3000),
            "stop_threshold_w": (0, 2500),
            "margin_w": (0, 1000),
            "max_charge_w": (500, 4000),
        }
        for key, (lo, hi) in int_bounds.items():
            if key in cfg:
                val = int(cfg[key])
                if not (lo <= val <= hi):
                    raise ValueError(f"{key} must be between {lo} and {hi}")
                cur[key] = val
        if cur["stop_threshold_w"] >= cur["start_threshold_w"]:
            raise ValueError("stop_threshold_w must be less than start_threshold_w")
        self.set_setting("solar_batt_priority", cur)
        return cur

    def get_peak_cut(self) -> dict[str, Any]:
        saved = self.get_setting("peak_cut")
        merged = dict(DEFAULT_PEAK_CUT)
        if isinstance(saved, dict):
            for k in DEFAULT_PEAK_CUT:
                if k in saved:
                    merged[k] = saved[k]
        return merged

    def set_peak_cut(self, cfg: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_peak_cut()
        if "enabled" in cfg:
            cur["enabled"] = bool(cfg["enabled"])
        int_bounds = {
            "max_grid_buy_w": (3000, 20000),
            "fast_poll_w": (2000, 19000),
            "margin_w": (0, 2000),
            "release_hold_sec": (10, 300),
        }
        for key, (lo, hi) in int_bounds.items():
            if key in cfg:
                raw = cfg[key]
                if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                    raise ValueError(f"{key} must be an integer between {lo} and {hi}")
                val = int(raw)
                if not (lo <= val <= hi):
                    raise ValueError(f"{key} must be between {lo} and {hi}")
                cur[key] = val
        if cur["fast_poll_w"] >= cur["max_grid_buy_w"]:
            raise ValueError("fast_poll_w must be less than max_grid_buy_w")
        if cur["margin_w"] >= cur["max_grid_buy_w"]:
            raise ValueError("margin_w must be less than max_grid_buy_w")
        self.set_setting("peak_cut", cur)
        return cur

    def _find_forecast_for_hour(
        self,
        hour_epoch: float,
        target_lead_hours: int | None = None,
    ) -> dict[str, Any] | None:
        for source in ("open_meteo_jma", "open_meteo_best"):
            if target_lead_hours is None:
                row = self._conn.execute(
                    """
                    SELECT temp_c, humidity_pct, cloud_cover_pct, cloud_low_pct, cloud_mid_pct, cloud_high_pct,
                           shortwave_wm2, direct_wm2, diffuse_wm2, precip_mm, weather_code,
                           sunshine_sec, lead_hours, source
                    FROM weather_forecasts
                    WHERE source = ? AND ABS(target_epoch - ?) <= 60
                    ORDER BY issued_epoch DESC
                    LIMIT 1
                    """,
                    (source, hour_epoch),
                ).fetchone()
            else:
                row = self._conn.execute(
                    """
                    SELECT temp_c, cloud_cover_pct, shortwave_wm2, lead_hours, source
                    FROM weather_forecasts
                    WHERE source = ? AND ABS(target_epoch - ?) <= 60 AND lead_hours >= 0
                    ORDER BY ABS(lead_hours - ?) ASC, issued_epoch DESC
                    LIMIT 1
                    """,
                    (source, hour_epoch, target_lead_hours),
                ).fetchone()
            if row is not None:
                return dict(row)
        return None

    def export_hourly_csv(self, days: int = 365) -> str:
        since = time.time() - max(1, days) * 86400
        headers = [
            "hour_iso",
            "sample_count",
            "pv_avg_w",
            "pv_max_w",
            "ext_pv_avg_w",
            "ext_pv_max_w",
            "total_pv_avg_w",
            "pv_gen_wh",
            "pv_sold_wh",
            "ext_pv_est_wh",
            "load_avg_w",
            "load_est_wh",
            "grid_avg_w",
            "grid_buy_est_wh",
            "grid_sell_est_wh",
            "batt_soc_avg",
            "batt_soc_min",
            "batt_soc_max",
            "batt_chg_wh",
            "batt_dis_wh",
            "ev_soc_avg",
            "ev_chg_wh",
            "ev_dis_wh",
            "ev_connected_ratio",
            "curtailed_flag",
            "solar_elev_deg",
            "solar_azim_deg",
            "fc_source",
            "fc_lead_hours",
            "fc_temp_c",
            "fc_humidity_pct",
            "fc_cloud_pct",
            "fc_cloud_low_pct",
            "fc_cloud_mid_pct",
            "fc_cloud_high_pct",
            "fc_shortwave_wm2",
            "fc_direct_wm2",
            "fc_diffuse_wm2",
            "fc_precip_mm",
            "fc_weather_code",
            "fc_sunshine_sec",
            "fc24_lead_hours",
            "fc24_temp_c",
            "fc24_cloud_pct",
            "fc24_shortwave_wm2",
        ]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM hourly_summary WHERE hour_epoch >= ? ORDER BY hour_epoch ASC",
                (since,),
            ).fetchall()
            for r in rows:
                fc_latest = self._find_forecast_for_hour(r["hour_epoch"], target_lead_hours=None) or {}
                fc_24 = self._find_forecast_for_hour(r["hour_epoch"], target_lead_hours=24) or {}
                writer.writerow([
                    r["hour_iso"],
                    r["sample_count"],
                    r["pv_avg_w"],
                    r["pv_max_w"],
                    r["ext_pv_avg_w"],
                    r["ext_pv_max_w"],
                    r["total_pv_avg_w"],
                    r["pv_gen_wh"],
                    r["pv_sold_wh"],
                    r["ext_pv_est_wh"],
                    r["load_avg_w"],
                    r["load_est_wh"],
                    r["grid_avg_w"],
                    r["grid_buy_est_wh"],
                    r["grid_sell_est_wh"],
                    r["batt_soc_avg"],
                    r["batt_soc_min"],
                    r["batt_soc_max"],
                    r["batt_chg_wh"],
                    r["batt_dis_wh"],
                    r["ev_soc_avg"],
                    r["ev_chg_wh"],
                    r["ev_dis_wh"],
                    r["ev_connected_ratio"],
                    r["curtailed_flag"],
                    r["solar_elev_deg"],
                    r["solar_azim_deg"],
                    fc_latest.get("source"),
                    fc_latest.get("lead_hours"),
                    fc_latest.get("temp_c"),
                    fc_latest.get("humidity_pct"),
                    fc_latest.get("cloud_cover_pct"),
                    fc_latest.get("cloud_low_pct"),
                    fc_latest.get("cloud_mid_pct"),
                    fc_latest.get("cloud_high_pct"),
                    fc_latest.get("shortwave_wm2"),
                    fc_latest.get("direct_wm2"),
                    fc_latest.get("diffuse_wm2"),
                    fc_latest.get("precip_mm"),
                    fc_latest.get("weather_code"),
                    fc_latest.get("sunshine_sec"),
                    fc_24.get("lead_hours"),
                    fc_24.get("temp_c"),
                    fc_24.get("cloud_cover_pct"),
                    fc_24.get("shortwave_wm2"),
                ])
        return buf.getvalue()

    def export_forecasts_csv(self, days: int = 30) -> str:
        since = time.time() - max(1, days) * 86400
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(WEATHER_COLUMNS)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM weather_forecasts
                WHERE issued_epoch >= ?
                ORDER BY issued_epoch ASC, source ASC, target_epoch ASC
                """,
                (since,),
            ).fetchall()
            for r in rows:
                writer.writerow([r[c] for c in WEATHER_COLUMNS])
        return buf.getvalue()

    def backup_to(self, backup_dir: str, keep_days: int = 90) -> str:
        out_dir = Path(backup_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        today_str = datetime.now(JST).strftime("%Y-%m-%d")
        dest_path = out_dir / f"nichicon-{today_str}.db"
        tmp_path = out_dir / f".nichicon-{today_str}.db.tmp"

        with self._lock:
            dst = sqlite3.connect(str(tmp_path))
            try:
                self._conn.backup(dst)
                dst.commit()
            finally:
                dst.close()
        tmp_path.replace(dest_path)

        # Prune backups older than keep_days
        cutoff = time.time() - max(1, keep_days) * 86400
        for p in out_dir.glob("nichicon-*.db"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass

        now_iso = _now_jst_iso()
        self.set_setting("last_backup_at", now_iso)
        self.set_setting("last_backup_path", str(dest_path))
        self.set_setting("last_backup_date", today_str)
        return str(dest_path)

    def _latest_weather_for_date(self, date_jst: str) -> list[dict[str, Any]]:
        prefix = f"{date_jst}T%"
        for source in ("open_meteo_jma", "open_meteo_best"):
            # Pick the most recent forecast value available for each target hour of date_jst
            rows = self._conn.execute(
                """
                SELECT w.target_time, w.temp_c, w.humidity_pct, w.cloud_cover_pct,
                       w.shortwave_wm2, w.precip_mm
                FROM weather_forecasts w
                JOIN (
                    SELECT target_time, MAX(issued_epoch) AS max_issued
                    FROM weather_forecasts
                    WHERE source = ? AND target_time LIKE ?
                    GROUP BY target_time
                ) latest
                  ON w.target_time = latest.target_time
                 AND w.issued_epoch = latest.max_issued
                WHERE w.source = ?
                ORDER BY w.target_time ASC
                """,
                (source, prefix, source),
            ).fetchall()
            if rows:
                return [dict(r) for r in rows]
        return []

    def refresh_daily_summary(self, days_back: int = 3) -> int:
        today_jst = datetime.now(JST).date()
        start_date = (today_jst - timedelta(days=max(0, days_back))).isoformat()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM hourly_summary
                WHERE substr(hour_iso, 1, 10) >= ?
                ORDER BY hour_iso ASC
                """,
                (start_date,),
            ).fetchall()

        by_date: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            dkey = r["hour_iso"][:10]
            by_date.setdefault(dkey, []).append(r)

        if not by_date:
            return 0

        def _sum_kwh(vals: list[float | None]) -> float | None:
            clean = [v for v in vals if v is not None]
            return round(sum(clean) / 1000.0, 3) if clean else None

        upserted = 0
        with self._lock:
            for dkey, group in sorted(by_date.items()):
                dt_date = datetime.fromisoformat(dkey).date()
                weekday = dt_date.weekday()
                is_weekend = int(weekday >= 5)

                night_rows = [g for g in group if int(g["hour_iso"][11:13]) in (1, 2, 3, 4, 5)]
                day_rows = [g for g in group if int(g["hour_iso"][11:13]) not in (1, 2, 3, 4, 5)]

                load_total_kwh = _sum_kwh([g["load_est_wh"] for g in group])
                load_day_kwh = _sum_kwh([g["load_est_wh"] for g in day_rows])
                load_night_kwh = _sum_kwh([g["load_est_wh"] for g in night_rows])

                pv_ess_kwh = _sum_kwh([g["pv_gen_wh"] for g in group])
                pv_ext_kwh = _sum_kwh([g["ext_pv_est_wh"] for g in group])
                pv_total_kwh = (
                    round((pv_ess_kwh or 0.0) + (pv_ext_kwh or 0.0), 3)
                    if (pv_ess_kwh is not None or pv_ext_kwh is not None)
                    else None
                )

                grid_sell_kwh = _sum_kwh([g["pv_sold_wh"] for g in group])
                if grid_sell_kwh is None:
                    grid_sell_kwh = _sum_kwh([g["grid_sell_est_wh"] for g in group])
                grid_buy_total_kwh = _sum_kwh([g["grid_buy_est_wh"] for g in group])
                grid_buy_day_kwh = _sum_kwh([g["grid_buy_est_wh"] for g in day_rows])
                grid_buy_night_kwh = _sum_kwh([g["grid_buy_est_wh"] for g in night_rows])

                batt_chg_kwh = _sum_kwh([g["batt_chg_wh"] for g in group])
                batt_dis_kwh = _sum_kwh([g["batt_dis_wh"] for g in group])
                ev_chg_kwh = _sum_kwh([g["ev_chg_wh"] for g in group])
                ev_dis_kwh = _sum_kwh([g["ev_dis_wh"] for g in group])

                wrows = self._latest_weather_for_date(dkey)
                temps = [w["temp_c"] for w in wrows if w["temp_c"] is not None]
                hums = [w["humidity_pct"] for w in wrows if w["humidity_pct"] is not None]
                day_clouds = [
                    w["cloud_cover_pct"]
                    for w in wrows
                    if w["cloud_cover_pct"] is not None and 7 <= int(w["target_time"][11:13]) <= 16
                ]
                temp_avg_c = round(sum(temps) / len(temps), 2) if temps else None
                temp_min_c = round(min(temps), 1) if temps else None
                temp_max_c = round(max(temps), 1) if temps else None
                humidity_avg_pct = round(sum(hums) / len(hums), 1) if hums else None
                radiation_kwh_m2 = (
                    round(sum((w["shortwave_wm2"] or 0.0) for w in wrows) / 1000.0, 2)
                    if wrows
                    else None
                )
                cloud_daytime_pct = (
                    round(sum(day_clouds) / len(day_clouds), 1) if day_clouds else None
                )
                precip_mm = (
                    round(sum((w["precip_mm"] or 0.0) for w in wrows), 1) if wrows else None
                )
                hdd_18 = round(max(0.0, 18.0 - temp_avg_c), 2) if temp_avg_c is not None else None
                cdd_24 = round(max(0.0, temp_avg_c - 24.0), 2) if temp_avg_c is not None else None

                self._conn.execute(
                    """
                    INSERT INTO daily_summary (
                        date_jst, weekday, is_weekend, hours_covered,
                        load_total_kwh, load_day_kwh, load_night_kwh,
                        pv_ess_kwh, pv_ext_kwh, pv_total_kwh,
                        grid_sell_kwh, grid_buy_total_kwh, grid_buy_day_kwh, grid_buy_night_kwh,
                        batt_chg_kwh, batt_dis_kwh, ev_chg_kwh, ev_dis_kwh,
                        temp_avg_c, temp_min_c, temp_max_c, humidity_avg_pct,
                        radiation_kwh_m2, cloud_daytime_pct, precip_mm, hdd_18, cdd_24
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    ON CONFLICT(date_jst) DO UPDATE SET
                        weekday=excluded.weekday,
                        is_weekend=excluded.is_weekend,
                        hours_covered=excluded.hours_covered,
                        load_total_kwh=excluded.load_total_kwh,
                        load_day_kwh=excluded.load_day_kwh,
                        load_night_kwh=excluded.load_night_kwh,
                        pv_ess_kwh=excluded.pv_ess_kwh,
                        pv_ext_kwh=excluded.pv_ext_kwh,
                        pv_total_kwh=excluded.pv_total_kwh,
                        grid_sell_kwh=excluded.grid_sell_kwh,
                        grid_buy_total_kwh=excluded.grid_buy_total_kwh,
                        grid_buy_day_kwh=excluded.grid_buy_day_kwh,
                        grid_buy_night_kwh=excluded.grid_buy_night_kwh,
                        batt_chg_kwh=excluded.batt_chg_kwh,
                        batt_dis_kwh=excluded.batt_dis_kwh,
                        ev_chg_kwh=excluded.ev_chg_kwh,
                        ev_dis_kwh=excluded.ev_dis_kwh,
                        temp_avg_c=excluded.temp_avg_c,
                        temp_min_c=excluded.temp_min_c,
                        temp_max_c=excluded.temp_max_c,
                        humidity_avg_pct=excluded.humidity_avg_pct,
                        radiation_kwh_m2=excluded.radiation_kwh_m2,
                        cloud_daytime_pct=excluded.cloud_daytime_pct,
                        precip_mm=excluded.precip_mm,
                        hdd_18=excluded.hdd_18,
                        cdd_24=excluded.cdd_24
                    """,
                    (
                        dkey, weekday, is_weekend, len(group),
                        load_total_kwh, load_day_kwh, load_night_kwh,
                        pv_ess_kwh, pv_ext_kwh, pv_total_kwh,
                        grid_sell_kwh, grid_buy_total_kwh, grid_buy_day_kwh, grid_buy_night_kwh,
                        batt_chg_kwh, batt_dis_kwh, ev_chg_kwh, ev_dis_kwh,
                        temp_avg_c, temp_min_c, temp_max_c, humidity_avg_pct,
                        radiation_kwh_m2, cloud_daytime_pct, precip_mm, hdd_18, cdd_24,
                    ),
                )
                upserted += 1
            self._conn.commit()
        return upserted

    def get_daily_summary(self, days: int = 90) -> list[dict[str, Any]]:
        since_date = (datetime.now(JST).date() - timedelta(days=max(1, days))).isoformat()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM daily_summary WHERE date_jst >= ? ORDER BY date_jst DESC",
                (since_date,),
            ).fetchall()
        return [dict(r) for r in rows]

    def export_daily_csv(self, days: int = 365) -> str:
        since_date = (datetime.now(JST).date() - timedelta(days=max(1, days))).isoformat()
        headers = [
            "date_jst", "weekday", "is_weekend", "hours_covered",
            "load_total_kwh", "load_day_kwh", "load_night_kwh",
            "pv_ess_kwh", "pv_ext_kwh", "pv_total_kwh",
            "grid_sell_kwh", "grid_buy_total_kwh", "grid_buy_day_kwh", "grid_buy_night_kwh",
            "batt_chg_kwh", "batt_dis_kwh", "ev_chg_kwh", "ev_dis_kwh",
            "temp_avg_c", "temp_min_c", "temp_max_c", "humidity_avg_pct",
            "radiation_kwh_m2", "cloud_daytime_pct", "precip_mm", "hdd_18", "cdd_24",
        ]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM daily_summary WHERE date_jst >= ? ORDER BY date_jst ASC",
                (since_date,),
            ).fetchall()
            for r in rows:
                writer.writerow([r[h] for h in headers])
        return buf.getvalue()

    def record_ev_trip(
        self,
        *,
        departed_iso: str,
        departed_epoch: float,
        departed_soc: int | None,
        departed_rem_wh: int | None,
        returned_iso: str,
        returned_epoch: float,
        returned_soc: int | None,
        returned_rem_wh: int | None,
        used_wh: int | None,
        away_minutes: float,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO ev_trips (
                    departed_iso, departed_epoch, departed_soc, departed_rem_wh,
                    returned_iso, returned_epoch, returned_soc, returned_rem_wh,
                    used_wh, away_minutes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    departed_iso, departed_epoch, departed_soc, departed_rem_wh,
                    returned_iso, returned_epoch, returned_soc, returned_rem_wh,
                    used_wh, round(away_minutes, 1),
                ),
            )
            self._conn.commit()

    def get_ev_trips(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM ev_trips ORDER BY returned_epoch DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _deserialize_command_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["conditions"] = json.loads(d.pop("conditions_json", "{}"))
        d["params"] = json.loads(d.pop("params_json", "{}"))
        return d

    def enqueue_command(
        self,
        *,
        label: str,
        action: str,
        params: dict[str, Any],
        conditions: dict[str, Any] | None = None,
        not_before: str | None = None,
        expires_at: str | None = None,
        created_by: str = "assistant",
    ) -> dict[str, Any]:
        if not isinstance(label, str) or not label.strip():
            raise ValueError("label must be a non-empty string")
        label = label.strip()
        if action not in QUEUE_ALLOWED_ACTIONS:
            raise ValueError(f"action must be one of {sorted(QUEUE_ALLOWED_ACTIONS)}")
        if not isinstance(params, dict):
            raise ValueError("params must be a JSON object")

        norm_cond: dict[str, Any] = {}
        if conditions is not None:
            if not isinstance(conditions, dict):
                raise ValueError("conditions must be a JSON object")
            for k, v in conditions.items():
                if k not in QUEUE_ALLOWED_CONDITIONS:
                    raise ValueError(f"Unknown condition key: {k}")
                if k == "ev_conn":
                    if v not in ("43", "30"):
                        raise ValueError("ev_conn must be '43' or '30'")
                    norm_cond[k] = v
                elif k == "ev_reconnected":
                    if not isinstance(v, bool):
                        raise ValueError("ev_reconnected must be a boolean")
                    norm_cond[k] = v
                elif k == "batt_vendor_mode":
                    if not isinstance(v, str) or not v.strip():
                        raise ValueError("batt_vendor_mode must be a non-empty string")
                    norm_cond[k] = v.strip().upper()
                elif k in QUEUE_NUMERIC_CONDITIONS:
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        raise ValueError(f"{k} must be a number")
                    norm_cond[k] = int(v)

        now_epoch = time.time()
        created_iso = datetime.fromtimestamp(now_epoch, tz=JST).isoformat(timespec="seconds")

        nb_iso: str | None = None
        nb_epoch: float | None = None
        if not_before is not None and str(not_before).strip():
            nb_iso, nb_epoch = _parse_iso_jst(str(not_before))

        if expires_at is not None and str(expires_at).strip():
            exp_iso, exp_epoch = _parse_iso_jst(str(expires_at))
        else:
            exp_epoch = (nb_epoch if nb_epoch is not None else now_epoch) + 86400.0
            exp_iso = datetime.fromtimestamp(exp_epoch, tz=JST).isoformat(timespec="seconds")

        floor_epoch = nb_epoch if nb_epoch is not None else now_epoch
        if exp_epoch <= floor_epoch:
            raise ValueError("expires_at must be later than not_before (or current time)")

        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO command_queue (
                    created_iso, created_epoch, created_by, label,
                    not_before_iso, not_before_epoch, expires_iso, expires_epoch,
                    conditions_json, action, params_json, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                (
                    created_iso,
                    now_epoch,
                    str(created_by or "assistant"),
                    label,
                    nb_iso,
                    nb_epoch,
                    exp_iso,
                    exp_epoch,
                    json.dumps(norm_cond, ensure_ascii=False),
                    action,
                    json.dumps(params, ensure_ascii=False),
                ),
            )
            cmd_id = cur.lastrowid
            row = self._conn.execute("SELECT * FROM command_queue WHERE id = ?", (cmd_id,)).fetchone()
            self._conn.commit()
        assert row is not None
        return self._deserialize_command_row(row)

    def list_commands(self, status: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        lim = max(1, min(200, limit))
        with self._lock:
            if status:
                rows = self._conn.execute(
                    """
                    SELECT * FROM command_queue
                    WHERE status = ?
                    ORDER BY COALESCE(not_before_epoch, created_epoch) ASC, id DESC
                    LIMIT ?
                    """,
                    (status, lim),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM command_queue
                    ORDER BY
                        CASE WHEN status = 'pending' THEN 0 ELSE 1 END,
                        COALESCE(not_before_epoch, created_epoch) ASC,
                        id DESC
                    LIMIT ?
                    """,
                    (lim,),
                ).fetchall()
        return [self._deserialize_command_row(r) for r in rows]

    def get_pending_commands(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM command_queue WHERE status = 'pending' ORDER BY id ASC"
            ).fetchall()
        return [self._deserialize_command_row(r) for r in rows]

    def update_command_status(
        self,
        cmd_id: int,
        status: str,
        *,
        executed_iso: str | None = None,
        result_detail: str | None = None,
    ) -> bool:
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE command_queue
                SET status = ?, executed_iso = ?, result_detail = ?
                WHERE id = ?
                """,
                (status, executed_iso, result_detail, cmd_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def cancel_command(self, cmd_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE command_queue
                SET status = 'cancelled', executed_iso = ?, result_detail = 'cancelled'
                WHERE id = ? AND status = 'pending'
                """,
                (_now_jst_iso(), cmd_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_db_stats(self) -> dict[str, Any]:
        with self._lock:
            counts = {}
            for tbl in (
                "telemetry",
                "hourly_summary",
                "daily_summary",
                "ev_trips",
                "command_queue",
                "weather_forecasts",
                "jma_forecasts",
                "control_log",
            ):
                counts[tbl] = self._conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        db_file = Path(self.db_path)
        size_bytes = db_file.stat().st_size if db_file.exists() else 0
        return {
            "db_path": self.db_path,
            "db_size_bytes": size_bytes,
            "row_counts": counts,
            "last_backup_at": self.get_setting("last_backup_at"),
            "last_backup_path": self.get_setting("last_backup_path"),
            "last_weather_fetch_at": self.get_setting("last_weather_fetch_at"),
        }
