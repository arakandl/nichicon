"""Unit tests for nichicon_app (solar geometry, schedule codec, DB, rollups, guardrails)."""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock

from nichicon_app.config import AppConfig, load_dotenv
from nichicon_app.controller import EssController, encode_f4_schedule, parse_f4_schedule
from nichicon_app.db import JST, Database
from nichicon_app.solar_geom import solar_position


class TestSolarGeom(unittest.TestCase):
    def test_tokyo_solstices_and_midnight(self):
        lat, lon = 35.6812, 139.7671
        # Winter solstice solar noon (~11:40 JST = 02:40 UTC) -> ~31 deg
        elev_win, az_win = solar_position(datetime(2026, 12, 22, 2, 40, tzinfo=timezone.utc), lat, lon)
        self.assertGreater(elev_win, 28.0)
        self.assertLess(elev_win, 34.0)
        self.assertGreater(az_win, 165.0)
        self.assertLess(az_win, 195.0)

        # Summer solstice solar noon (~11:42 JST = 02:42 UTC) -> ~78 deg
        elev_sum, _ = solar_position(datetime(2026, 6, 21, 2, 42, tzinfo=timezone.utc), lat, lon)
        self.assertGreater(elev_sum, 75.0)
        self.assertLess(elev_sum, 81.0)

        # Midnight JST (15:00 UTC) -> negative elevation
        elev_night, _ = solar_position(datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc), lat, lon)
        self.assertLess(elev_night, -30.0)


class TestF4Schedule(unittest.TestCase):
    def test_round_trip(self):
        raw_hex = "000202010100053B06000032020109053B06000100"
        parsed = parse_f4_schedule(raw_hex)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["active_mode"], 2)
        self.assertEqual(parsed["sell"]["ch_start"], "01:00")
        self.assertEqual(parsed["sell"]["ch_end"], "05:59")
        self.assertEqual(parsed["green"]["ch_start"], "01:09")
        reencoded = encode_f4_schedule(parsed["active_mode"], parsed["sell"], parsed["green"])
        self.assertEqual(reencoded.hex().upper(), raw_hex)

    def test_validation_errors(self):
        good = {"ch_start": "01:00", "ch_end": "05:59", "di_start": "06:00", "di_end": "00:50"}
        with self.assertRaises(ValueError):
            encode_f4_schedule(3, good, good)
        bad = {"ch_start": "24:00", "ch_end": "05:59", "di_start": "06:00", "di_end": "00:50"}
        with self.assertRaises(ValueError):
            encode_f4_schedule(1, bad, good)


class TestDatabaseAndGuardrails(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "test.db")
        self.backup_dir = str(Path(self._tmp.name) / "backups")
        self.db = Database(self.db_path)

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_hourly_rollup_weather_join_and_backup(self):
        now_jst = datetime.now(JST).replace(minute=10, second=0, microsecond=0)
        t0 = now_jst.timestamp()
        t1 = t0 + 60.0
        for ts, pv_gen, pv_sold, curtailed_b2, soc in (
            (t0, 10000, 2000, "41", 50),
            (t1, 10050, 2020, "42", 52),
        ):
            self.db.insert_telemetry({
                "ts_epoch": ts,
                "ts_iso": datetime.fromtimestamp(ts, tz=JST).isoformat(timespec="seconds"),
                "pv_w": 3000,
                "ext_pv_w": 1800,
                "total_pv_w": 4800,
                "load_w": 2000,
                "grid_w": 1000,
                "pv_cum_gen_wh": pv_gen,
                "pv_cum_sold_wh": pv_sold,
                "pv_restraint_b2": curtailed_b2,
                "pv_restraint_d1": "44",
                "pv_limit_a0": 100,
                "pv_limit_e5": 100,
                "batt_soc": soc,
                "batt_w": 500,
                "ev_conn": "43",
                "ev_soc": 70,
            })

        upserted = self.db.refresh_hourly_summary(hours_back=2)
        self.assertEqual(upserted, 1)

        hour_dt = now_jst.replace(minute=0)
        self.db.upsert_weather_forecasts([{
            "source": "open_meteo_jma",
            "issued_at": hour_dt.isoformat(timespec="seconds"),
            "issued_epoch": hour_dt.timestamp(),
            "target_time": hour_dt.isoformat(timespec="seconds"),
            "target_epoch": hour_dt.timestamp(),
            "lead_hours": 0,
            "temp_c": 10.5,
            "cloud_cover_pct": 25.0,
            "cloud_low_pct": 10.0,
            "cloud_mid_pct": 15.0,
            "cloud_high_pct": 0.0,
            "shortwave_wm2": 450.0,
            "direct_wm2": 320.0,
            "diffuse_wm2": 130.0,
            "precip_mm": 0.0,
            "weather_code": 1,
            "sunshine_sec": 3000.0,
        }])

        csv_text = self.db.export_hourly_csv(days=7)
        lines = csv_text.strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("pv_gen_wh", lines[0])
        self.assertIn("50.0", lines[1])   # pv_gen_wh delta
        self.assertIn("30.0", lines[1])   # ext_pv_est_wh (1800 W * 60s / 3600)
        self.assertIn("450.0", lines[1])  # joined shortwave_wm2
        self.assertIn(",1,", lines[1])    # curtailed_flag == 1

        dest = self.db.backup_to(self.backup_dir, keep_days=30)
        self.assertTrue(Path(dest).exists())
        check_conn = sqlite3.connect(dest)
        try:
            res = check_conn.execute("PRAGMA integrity_check").fetchone()[0]
            self.assertEqual(res, "ok")
        finally:
            check_conn.close()

    def test_guardrail_triggers_only_when_enabled(self):
        cfg = AppConfig(db_path=self.db_path, backup_dir=self.backup_dir)
        ctrl = EssController(cfg, self.db)
        ctrl.set_ev_mode = MagicMock(return_value={"ok": True})  # type: ignore[method-assign]

        sample = {
            "batt_soc": 50,
            "batt_w": 0,
            "ev_conn": "43",
            "ev_soc": 82,
            "ev_w": 3000,
        }
        # Default guardrails are all disabled -> should NOT fire
        ctrl._evaluate_guardrails(sample)
        ctrl.set_ev_mode.assert_not_called()

        # Enable ev_charge_max_pct at 80% -> should fire once and then cooldown
        self.db.set_guardrails({"ev_charge_max_pct": {"enabled": True, "pct": 80, "action": "auto"}})
        ctrl._evaluate_guardrails(sample)
        ctrl.set_ev_mode.assert_called_once_with("auto", actor="guardrail:ev_charge_max_pct")
        ctrl._evaluate_guardrails(sample)
        self.assertEqual(ctrl.set_ev_mode.call_count, 1)

    def test_guardrail_ec_zero_validation_and_hysteresis(self):
        # Default ev_discharge_min_pct action is ec_zero
        defaults = self.db.get_guardrails()
        self.assertEqual(defaults["ev_discharge_min_pct"]["action"], "ec_zero")
        # ec_zero rejected for charge max guardrails
        with self.assertRaises(ValueError):
            self.db.set_guardrails({"batt_charge_max_pct": {"action": "ec_zero"}})
        with self.assertRaises(ValueError):
            self.db.set_guardrails({"ev_charge_max_pct": {"action": "ec_zero"}})

        cfg = AppConfig(db_path=self.db_path, backup_dir=self.backup_dir)
        ctrl = EssController(cfg, self.db)
        calls: list[tuple[tuple[int, int, int], int, bytes]] = []

        def fake_set(target_ip, eoj, epc, edt, **kwargs):
            calls.append((eoj, epc, edt))
            return (True, 0x71)

        fake_client = MagicMock()
        fake_client.set_property.side_effect = fake_set
        ctrl._client = fake_client

        # Enable ec_zero at 70%
        ctrl.update_guardrails({"ev_discharge_min_pct": {"enabled": True, "pct": 70, "action": "ec_zero"}})
        self.assertEqual(calls, [])

        # Preemptive 0W set when ev_soc <= pct even with ev_w == 0
        ctrl._ev_discharge_limit_w = 5900
        ctrl._evaluate_guardrails({"batt_soc": 20, "batt_w": 0, "ev_conn": "43", "ev_soc": 70, "ev_w": 0})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEC, (0).to_bytes(4, "big"))])
        self.assertTrue(ctrl._ev_ec_limited)
        self.assertEqual(ctrl._ev_discharge_limit_w, 0)

        # No duplicate write while already at 0W, and NO restore at pct + 1 (71%)
        calls.clear()
        ctrl._evaluate_guardrails({"batt_soc": 20, "batt_w": 0, "ev_conn": "43", "ev_soc": 69, "ev_w": 0})
        ctrl._evaluate_guardrails({"batt_soc": 20, "batt_w": 0, "ev_conn": "43", "ev_soc": 71, "ev_w": 0})
        self.assertEqual(calls, [])

        # Restores 5900W at pct + 2 (72%)
        ctrl._evaluate_guardrails({"batt_soc": 20, "batt_w": 0, "ev_conn": "43", "ev_soc": 72, "ev_w": 0})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEC, (5900).to_bytes(4, "big"))])
        self.assertFalse(ctrl._ev_ec_limited)
        self.assertEqual(ctrl._ev_discharge_limit_w, 5900)

        # Re-trigger (reset cooldown), then disabling via update_guardrails immediately restores 5900W
        ctrl._guardrail_cooldowns.clear()
        calls.clear()
        ctrl._evaluate_guardrails({"batt_soc": 20, "batt_w": 0, "ev_conn": "43", "ev_soc": 68, "ev_w": -2000})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEC, (0).to_bytes(4, "big"))])
        calls.clear()
        ctrl.update_guardrails({"ev_discharge_min_pct": {"enabled": False, "pct": 70, "action": "ec_zero"}})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEC, (5900).to_bytes(4, "big"))])
        self.assertFalse(ctrl._ev_ec_limited)
        self.assertEqual(ctrl._ev_discharge_limit_w, 5900)

        # Switching action away from ec_zero while limited also immediately restores 5900W
        ctrl._guardrail_cooldowns.clear()
        ctrl.update_guardrails({"ev_discharge_min_pct": {"enabled": True, "pct": 70, "action": "ec_zero"}})
        calls.clear()
        ctrl._evaluate_guardrails({"batt_soc": 20, "batt_w": 0, "ev_conn": "43", "ev_soc": 68, "ev_w": -1000})
        self.assertEqual(len(calls), 1)
        calls.clear()
        ctrl.update_guardrails({"ev_discharge_min_pct": {"enabled": True, "pct": 70, "action": "standby"}})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEC, (5900).to_bytes(4, "big"))])
        self.assertFalse(ctrl._ev_ec_limited)

    def test_solar_batt_priority_config_and_validation(self):
        cfg = self.db.get_solar_batt_priority()
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["target_soc_pct"], 90)
        updated = self.db.set_solar_batt_priority({
            "enabled": True,
            "target_soc_pct": 80,
            "start_threshold_w": 600,
            "stop_threshold_w": 250,
        })
        self.assertTrue(updated["enabled"])
        self.assertEqual(updated["target_soc_pct"], 80)
        with self.assertRaises(ValueError):
            self.db.set_solar_batt_priority({"stop_threshold_w": 700, "start_threshold_w": 600})
        with self.assertRaises(ValueError):
            self.db.set_solar_batt_priority({"max_charge_w": 5000})

    def test_solar_batt_priority_state_machine(self):
        cfg = AppConfig(db_path=self.db_path, backup_dir=self.backup_dir)
        ctrl = EssController(cfg, self.db)
        calls: list[tuple[int, bytes]] = []

        def fake_set(target_ip, eoj, epc, edt, **kwargs):
            calls.append((epc, edt))
            return (True, 0x71)

        fake_client = MagicMock()
        fake_client.set_property.side_effect = fake_set
        ctrl._client = fake_client

        def sample(pv=3000, load=1500, batt_soc=50, batt_da="46", ev_conn="43", ev_da="40"):
            return {
                "total_pv_w": pv,
                "load_w": load,
                "batt_soc": batt_soc,
                "batt_mode_da": batt_da,
                "ev_conn": ev_conn,
                "ev_mode_da": ev_da,
            }

        # Disabled -> no writes
        ctrl._evaluate_solar_batt_priority(sample())
        ctrl._evaluate_solar_batt_priority(sample())
        self.assertEqual(calls, [])

        self.db.set_solar_batt_priority({"enabled": True, "target_soc_pct": 80, "start_threshold_w": 500, "stop_threshold_w": 200, "margin_w": 100})

        # EV unlocked -> skipped
        ctrl._evaluate_solar_batt_priority(sample(ev_conn="30"))
        ctrl._evaluate_solar_batt_priority(sample(ev_conn="30"))
        self.assertEqual(calls, [])

        # Manual EV charging -> never hijacked
        ctrl._evaluate_solar_batt_priority(sample(ev_da="42"))
        ctrl._evaluate_solar_batt_priority(sample(ev_da="42"))
        self.assertEqual(calls, [])

        # SBP_ENTER_STREAK (6) consecutive high-surplus polls -> sets 0xEB FIRST, then 0xDA=0x42
        for _ in range(5):
            ctrl._evaluate_solar_batt_priority(sample(pv=3000, load=1500))  # surplus 1500 -> target 1400
            self.assertEqual(calls, [])
        ctrl._evaluate_solar_batt_priority(sample(pv=3000, load=1500))
        self.assertEqual(calls, [
            (0xEB, (1400).to_bytes(4, "big")),
            (0xDA, b"\x42"),
        ])
        self.assertTrue(ctrl._sbp_active)

        # Deadband: small change (surplus 1540 -> target 1400) -> no write
        calls.clear()
        ctrl._evaluate_solar_batt_priority(sample(pv=3040, load=1500, batt_da="42"))
        self.assertEqual(calls, [])

        # Large change (surplus 2500 -> target 2400) -> updates 0xEB
        ctrl._evaluate_solar_batt_priority(sample(pv=4000, load=1500, batt_da="42"))
        self.assertEqual(calls, [(0xEB, (2400).to_bytes(4, "big"))])

        # Low-surplus exit sets re-entry cooldown (no immediate re-entry)
        import time as _time
        ctrl._sbp_entered_mono = _time.monotonic() - 200.0
        calls.clear()
        for _ in range(6):
            ctrl._evaluate_solar_batt_priority(sample(pv=1500, load=1500, batt_da="42"))
        self.assertFalse(ctrl._sbp_active)
        self.assertIn((0xDA, b"\x46"), calls)
        self.assertIn((0xEB, (4000).to_bytes(4, "big")), calls)

        calls.clear()
        for _ in range(6):
            ctrl._evaluate_solar_batt_priority(sample(pv=3000, load=1500))
        self.assertEqual(calls, [])
        self.assertFalse(ctrl._sbp_active)

        # After cooldown elapses -> can re-enter after 6 consecutive high-surplus polls
        ctrl._sbp_last_exit_mono = _time.monotonic() - 200.0
        for _ in range(6):
            ctrl._evaluate_solar_batt_priority(sample(pv=3000, load=1500))
        self.assertTrue(ctrl._sbp_active)

        # Target SOC reached -> restores 0xDA=0x46 and 0xEB=4000
        calls.clear()
        ctrl._evaluate_solar_batt_priority(sample(pv=4000, load=1500, batt_soc=80, batt_da="42"))
        self.assertEqual(calls, [
            (0xDA, b"\x46"),
            (0xEB, (4000).to_bytes(4, "big")),
        ])
        self.assertFalse(ctrl._sbp_active)

    def test_weather_migration_adds_humidity_column(self):
        legacy_path = str(Path(self._tmp.name) / "legacy.db")
        conn = sqlite3.connect(legacy_path)
        conn.execute("""
            CREATE TABLE weather_forecasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                issued_at TEXT NOT NULL,
                issued_epoch REAL NOT NULL,
                target_time TEXT NOT NULL,
                target_epoch REAL NOT NULL,
                lead_hours INTEGER NOT NULL,
                temp_c REAL,
                cloud_cover_pct REAL,
                UNIQUE(source, issued_at, target_time)
            )
        """)
        conn.execute(
            "INSERT INTO weather_forecasts (source, issued_at, issued_epoch, target_time, target_epoch, lead_hours, temp_c) "
            "VALUES ('open_meteo_jma', '2026-12-27T00:00:00+09:00', 1.0, '2026-12-27T01:00:00+09:00', 2.0, 1, 5.0)"
        )
        conn.commit()
        conn.close()

        migrated = Database(legacy_path)
        try:
            _, rows = migrated.get_latest_open_meteo_rows("open_meteo_jma")
            self.assertEqual(len(rows), 1)
            self.assertIn("humidity_pct", rows[0])
            self.assertIsNone(rows[0]["humidity_pct"])
            self.assertEqual(rows[0]["temp_c"], 5.0)
        finally:
            migrated.close()

    def test_daily_summary_day_night_split_and_csv(self):
        today = datetime.now(JST).date()
        night_dt = datetime(today.year, today.month, today.day, 2, 0, tzinfo=JST)
        day_dt = datetime(today.year, today.month, today.day, 13, 0, tzinfo=JST)

        for base_dt, load_w, grid_w, pv_w in (
            (night_dt, 1800, -1800, 0),
            (day_dt, 3600, -600, 3000),
        ):
            for offset_s in (0, 60):
                ts = base_dt.timestamp() + offset_s
                self.db.insert_telemetry({
                    "ts_epoch": ts,
                    "ts_iso": datetime.fromtimestamp(ts, tz=JST).isoformat(timespec="seconds"),
                    "pv_w": pv_w,
                    "ext_pv_w": 0,
                    "total_pv_w": pv_w,
                    "load_w": load_w,
                    "grid_w": grid_w,
                    "pv_cum_gen_wh": int(pv_w * (offset_s / 3600.0)),
                    "batt_soc": 50,
                    "ev_conn": "43",
                })

        self.db.refresh_hourly_summary(hours_back=48)
        self.db.upsert_weather_forecasts([
            {
                "source": "open_meteo_jma",
                "issued_at": night_dt.isoformat(timespec="seconds"),
                "issued_epoch": night_dt.timestamp(),
                "target_time": night_dt.isoformat(timespec="seconds"),
                "target_epoch": night_dt.timestamp(),
                "lead_hours": 0,
                "temp_c": 4.0,
                "humidity_pct": 50.0,
                "cloud_cover_pct": 0.0,
                "shortwave_wm2": 0.0,
                "precip_mm": 0.0,
            },
            {
                "source": "open_meteo_jma",
                "issued_at": night_dt.isoformat(timespec="seconds"),
                "issued_epoch": night_dt.timestamp(),
                "target_time": day_dt.isoformat(timespec="seconds"),
                "target_epoch": day_dt.timestamp(),
                "lead_hours": 11,
                "temp_c": 12.0,
                "humidity_pct": 40.0,
                "cloud_cover_pct": 20.0,
                "shortwave_wm2": 500.0,
                "precip_mm": 0.0,
            },
        ])
        self.assertEqual(self.db.refresh_daily_summary(days_back=2), 1)
        daily = self.db.get_daily_summary(days=7)
        self.assertEqual(len(daily), 1)
        row = daily[0]
        self.assertEqual(row["hours_covered"], 2)
        self.assertAlmostEqual(row["load_night_kwh"], 0.03, places=3)   # 1800W * 60s
        self.assertAlmostEqual(row["load_day_kwh"], 0.06, places=3)     # 3600W * 60s
        self.assertAlmostEqual(row["load_total_kwh"], 0.09, places=3)
        self.assertAlmostEqual(row["temp_avg_c"], 8.0, places=2)
        self.assertAlmostEqual(row["humidity_avg_pct"], 45.0, places=1)
        self.assertAlmostEqual(row["hdd_18"], 10.0, places=2)
        self.assertEqual(row["cdd_24"], 0.0)

        csv_text = self.db.export_daily_csv(days=7)
        lines = csv_text.strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("humidity_avg_pct", lines[0])
        self.assertIn("hdd_18", lines[0])

    def test_ev_trip_tracker(self):
        cfg = AppConfig(db_path=self.db_path, backup_dir=self.backup_dir)
        ctrl = EssController(cfg, self.db)
        t0 = 1700000000.0

        def s(ts, conn, soc=None, rem=None):
            return {
                "ts_epoch": ts,
                "ts_iso": datetime.fromtimestamp(ts, tz=JST).isoformat(timespec="seconds"),
                "ev_conn": conn,
                "ev_soc": soc,
                "ev_rem_wh": rem,
            }

        # Connected baseline
        ctrl._track_ev_trip(s(t0, "43", 80, 69600))
        # Short unlock/relock (< 5 min), settled after +30s -> no trip
        ctrl._track_ev_trip(s(t0 + 60, "30"))
        ctrl._track_ev_trip(s(t0 + 150, "43", 80, 69600))
        ctrl._track_ev_trip(s(t0 + 180, "43", 80, 69600))
        self.assertEqual(len(self.db.get_ev_trips()), 0)

        # Real away trip (departed after t0 + 180, spike & stale 0xE2 ignored until +30s settle at t0 + 3930)
        ctrl._track_ev_trip(s(t0 + 300, "30"))
        ctrl._track_ev_trip(s(t0 + 3880, "43", 70, 4587450))
        self.assertEqual(len(self.db.get_ev_trips()), 0)
        ctrl._track_ev_trip(s(t0 + 3900, "43", 70, 69600))  # stale pre-departure value
        self.assertEqual(len(self.db.get_ev_trips()), 0)
        ctrl._track_ev_trip(s(t0 + 3915, "43", 70, 69600))  # still within 30s settle window
        self.assertEqual(len(self.db.get_ev_trips()), 0)
        ctrl._track_ev_trip(s(t0 + 3930, "43", 70, 60900))  # settled valid value
        trips = self.db.get_ev_trips()
        self.assertEqual(len(trips), 1)
        self.assertEqual(trips[0]["used_wh"], 8700)
        self.assertAlmostEqual(trips[0]["away_minutes"], 62.0, places=1)

        # Transient ev_conn == "FF" should not log a state_changed event or clobber prev ev_conn
        ctrl._detect_external_changes({"ev_conn": "43"})
        before_logs = len(self.db.get_control_logs(50))
        ctrl._detect_external_changes({"ev_conn": "FF"})
        ctrl._detect_external_changes({"ev_conn": "43"})
        self.assertEqual(len(self.db.get_control_logs(50)), before_logs)

    def test_command_queue_validation_execution_expiry_cancel(self):
        cfg = AppConfig(db_path=self.db_path, backup_dir=self.backup_dir)
        ctrl = EssController(cfg, self.db)

        # Validation failures
        with self.assertRaises(ValueError):
            ctrl.enqueue_command({"label": "bad", "action": "unknown_action", "params": {}})
        with self.assertRaises(ValueError):
            ctrl.enqueue_command({
                "label": "bad cond",
                "action": "set_battery_mode",
                "params": {"mode": "auto"},
                "conditions": {"bogus": 1},
            })
        with self.assertRaises(ValueError):
            ctrl.enqueue_command({
                "label": "bool threshold",
                "action": "set_battery_mode",
                "params": {"mode": "auto"},
                "conditions": {"batt_soc_gte": True},
            })
        with self.assertRaises(ValueError):
            ctrl.enqueue_command({
                "label": "bad window",
                "action": "set_battery_mode",
                "params": {"mode": "auto"},
                "not_before": "2026-12-29T18:00:00+09:00",
                "expires_at": "2026-12-29T17:00:00+09:00",
            })
        with self.assertRaises(ValueError):
            ctrl.enqueue_command({
                "label": "bad step",
                "action": "set_battery_discharge_min",
                "params": {"pct": 25},
            })

        def sample(ts_iso: str, ev_conn: str, ev_soc: int | None = 60, batt_soc: int = 50):
            dt = datetime.fromisoformat(ts_iso)
            return {
                "ts_iso": ts_iso,
                "ts_epoch": dt.timestamp(),
                "ev_conn": ev_conn,
                "ev_soc": ev_soc,
                "batt_soc": batt_soc,
                "total_pv_w": 0,
                "load_w": 1000,
                "batt_vendor_mode": "02",
            }

        # Exact user scenario: after 18:00, when EV connects, set EV discharge min guardrail to 40% ec_zero
        cmd = ctrl.enqueue_command({
            "label": "18時以降EV接続でEV放電下限40%",
            "not_before": "2026-12-29T18:00:00+09:00",
            "expires_at": "2026-12-30T06:00:00+09:00",
            "conditions": {"ev_conn": "43"},
            "action": "update_guardrails",
            "params": {"ev_discharge_min_pct": {"enabled": True, "pct": 40, "action": "ec_zero"}},
        })
        self.assertEqual(cmd["status"], "pending")

        # Before 18:00 even with EV connected -> does NOT fire
        ctrl._evaluate_command_queue(sample("2026-12-29T17:59:00+09:00", "43"))
        self.assertEqual(self.db.list_commands()[0]["status"], "pending")
        self.assertFalse(self.db.get_guardrails()["ev_discharge_min_pct"]["enabled"])

        # After 18:00 with EV disconnected -> does NOT fire
        ctrl._evaluate_command_queue(sample("2026-12-29T18:05:00+09:00", "30"))
        self.assertEqual(self.db.list_commands()[0]["status"], "pending")

        # After 18:00 with EV connected -> fires once and updates DB guardrails
        ctrl._evaluate_command_queue(sample("2026-12-29T18:10:00+09:00", "43"))
        gr = self.db.get_guardrails()["ev_discharge_min_pct"]
        self.assertEqual(gr, {"enabled": True, "pct": 40, "action": "ec_zero"})
        done = [c for c in self.db.list_commands() if c["id"] == cmd["id"]][0]
        self.assertEqual(done["status"], "executed")

        # Edge-triggered ev_reconnected: does NOT fire while staying connected, fires on 30 -> 43
        ctrl.set_battery_mode = MagicMock(return_value={"ok": True, "detail": "ok"})  # type: ignore[method-assign]
        rec_cmd = ctrl.enqueue_command({
            "label": "EV再接続で自動復帰",
            "not_before": "2026-12-29T18:00:00+09:00",
            "expires_at": "2026-12-30T06:00:00+09:00",
            "conditions": {"ev_reconnected": True},
            "action": "set_battery_mode",
            "params": {"mode": "auto"},
        })
        ctrl._evaluate_command_queue(sample("2026-12-29T18:11:00+09:00", "43"))
        ctrl.set_battery_mode.assert_not_called()
        ctrl._evaluate_command_queue(sample("2026-12-29T18:12:00+09:00", "30"))
        ctrl.set_battery_mode.assert_not_called()
        ctrl._evaluate_command_queue(sample("2026-12-29T18:15:00+09:00", "43"))
        ctrl.set_battery_mode.assert_called_once_with("auto", actor=f"queue:#{rec_cmd['id']}")

        # Expiration
        exp_cmd = ctrl.enqueue_command({
            "label": "expired test",
            "not_before": "2026-12-29T18:00:00+09:00",
            "expires_at": "2026-12-29T19:00:00+09:00",
            "conditions": {"ev_conn": "43"},
            "action": "set_battery_mode",
            "params": {"mode": "standby"},
        })
        ctrl.set_battery_mode.reset_mock()
        ctrl._evaluate_command_queue(sample("2026-12-29T19:05:00+09:00", "43"))
        ctrl.set_battery_mode.assert_not_called()
        exp_row = [c for c in self.db.list_commands() if c["id"] == exp_cmd["id"]][0]
        self.assertEqual(exp_row["status"], "expired")

        # Cancellation
        can_cmd = ctrl.enqueue_command({
            "label": "cancel test",
            "not_before": "2026-12-29T18:00:00+09:00",
            "expires_at": "2026-12-30T06:00:00+09:00",
            "conditions": {"ev_conn": "43"},
            "action": "set_battery_mode",
            "params": {"mode": "standby"},
        })
        self.assertTrue(ctrl.cancel_command(can_cmd["id"]))
        self.assertFalse(ctrl.cancel_command(can_cmd["id"]))
        ctrl._evaluate_command_queue(sample("2026-12-29T19:10:00+09:00", "43"))
        ctrl.set_battery_mode.assert_not_called()
        can_row = [c for c in self.db.list_commands() if c["id"] == can_cmd["id"]][0]
        self.assertEqual(can_row["status"], "cancelled")

    def test_command_queue_http_api(self):
        import json
        import threading
        from urllib.request import Request, urlopen
        from nichicon_app.server import make_server

        cfg = AppConfig(
            http_host="127.0.0.1",
            http_port=0,
            db_path=self.db_path,
            backup_dir=self.backup_dir,
        )
        ctrl = EssController(cfg, self.db)
        srv = make_server(cfg, self.db, ctrl)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{port}"
            req = Request(
                f"{base}/api/queue",
                data=json.dumps({
                    "label": "HTTPテスト予約",
                    "not_before": "2026-12-29T18:00:00+09:00",
                    "expires_at": "2026-12-30T06:00:00+09:00",
                    "conditions": {"ev_conn": "43"},
                    "action": "update_guardrails",
                    "params": {"ev_discharge_min_pct": {"enabled": True, "pct": 40, "action": "ec_zero"}},
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 201)
                created = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(created["ok"])
                cid = created["command"]["id"]

            with urlopen(f"{base}/api/queue") as resp:
                self.assertEqual(resp.status, 200)
                listed = json.loads(resp.read().decode("utf-8"))["commands"]
                self.assertEqual(len(listed), 1)
                self.assertEqual(listed[0]["status"], "pending")

            cancel_req = Request(
                f"{base}/api/queue/cancel",
                data=json.dumps({"id": cid}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(cancel_req) as resp:
                self.assertEqual(resp.status, 200)
                self.assertTrue(json.loads(resp.read().decode("utf-8"))["ok"])

            with urlopen(f"{base}/api/queue") as resp:
                listed2 = json.loads(resp.read().decode("utf-8"))["commands"]
                self.assertEqual(listed2[0]["status"], "cancelled")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_nichicon_cmd_cli(self):
        import json
        import subprocess
        import sys
        import threading
        from nichicon_app.server import make_server

        cfg = AppConfig(
            http_host="127.0.0.1",
            http_port=0,
            db_path=self.db_path,
            backup_dir=self.backup_dir,
        )
        ctrl = EssController(cfg, self.db)
        srv = make_server(cfg, self.db, ctrl)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        script = str(Path(__file__).resolve().parent.parent / "scripts" / "nichicon_cmd.py")
        base = f"http://127.0.0.1:{port}"

        def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, script, "--api-url", base, *args],
                cwd="/tmp",
                capture_output=True,
                text=True,
                check=False,
            )

        try:
            res = run_cli("status")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("ガードレール:", res.stdout)

            res = run_cli(
                "queue", "add",
                "--label", "CLIテスト予約",
                "--action", "update_guardrails",
                "--params", json.dumps({"ev_discharge_min_pct": {"enabled": True, "pct": 40, "action": "ec_zero"}}),
                "--conditions", json.dumps({"ev_conn": "43"}),
                "--not-before", "2026-12-29T18:00:00+09:00",
                "--expires-at", "2026-12-30T06:00:00+09:00",
                "--json",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            cid = json.loads(res.stdout)["command"]["id"]

            res = run_cli("queue", "list", "--status", "pending")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn(f"#{cid}", res.stdout)
            self.assertIn("CLIテスト予約", res.stdout)

            res = run_cli("queue", "cancel", str(cid))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn(f"#{cid}", res.stdout)

            res = run_cli("guardrail", "set", "--key", "ev_discharge_min_pct", "--enabled", "true", "--pct", "50", "--action", "ec_zero")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(self.db.get_guardrails()["ev_discharge_min_pct"], {"enabled": True, "pct": 50, "action": "ec_zero"})

            res = run_cli("peak-cut", "on", "--max-buy-w", "13000")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(self.db.get_peak_cut()["enabled"])
            self.assertEqual(self.db.get_peak_cut()["max_grid_buy_w"], 13000)

            res = run_cli("peak-cut", "off")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(self.db.get_peak_cut()["enabled"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_peak_cut_config_and_validation(self):
        cfg = self.db.get_peak_cut()
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["max_grid_buy_w"], 13000)
        self.assertEqual(cfg["fast_poll_w"], 10000)
        updated = self.db.set_peak_cut({
            "enabled": True,
            "max_grid_buy_w": 12500,
            "fast_poll_w": 9500,
            "margin_w": 400,
            "release_hold_sec": 30,
        })
        self.assertTrue(updated["enabled"])
        self.assertEqual(updated["max_grid_buy_w"], 12500)
        with self.assertRaises(ValueError):
            self.db.set_peak_cut({"fast_poll_w": 12500, "max_grid_buy_w": 12500})
        with self.assertRaises(ValueError):
            self.db.set_peak_cut({"max_grid_buy_w": True})
        with self.assertRaises(ValueError):
            self.db.set_peak_cut({"max_grid_buy_w": 25000})

    def test_peak_cut_state_machine(self):
        import time as _time

        cfg = AppConfig(db_path=self.db_path, backup_dir=self.backup_dir)
        ctrl = EssController(cfg, self.db)
        calls: list[tuple[tuple[int, int, int], int, int]] = []

        def fake_set(target_ip, eoj, epc, edt, **kwargs):
            calls.append((eoj, epc, int.from_bytes(edt, "big")))
            return (True, 0x71)

        fake_client = MagicMock()
        fake_client.set_property.side_effect = fake_set
        ctrl._client = fake_client

        ctrl.update_peak_cut({
            "enabled": True,
            "max_grid_buy_w": 13000,
            "fast_poll_w": 10000,
            "margin_w": 300,
            "release_hold_sec": 45,
        })
        ctrl._ev_charge_limit_w = 5900
        ctrl._batt_charge_limit_w = 4000

        # 12,400 W buy -> fast poll enabled, NO writes
        ctrl._evaluate_peak_cut({"grid_w": -12400, "ev_conn": "43", "ev_w": 5750, "batt_w": 0})
        self.assertTrue(ctrl._pc_fast_poll)
        self.assertEqual(calls, [])

        # Overload: buy 13,800 W, safe_ceiling=12,700 -> excess=1,100 -> EV target = 5750 - 1100 = 4650 -> 4600 W
        ctrl._evaluate_peak_cut({"grid_w": -13800, "ev_conn": "43", "ev_w": 5750, "batt_w": 0})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEB, 4600)])
        self.assertTrue(ctrl._pc_ev_limited)
        self.assertEqual(ctrl._pc_ev_target_w, 4600)

        # Severe overload: buy 18,000 W, ev_w 4,600 W -> clamps EV 0xEB to 0 W
        calls.clear()
        ctrl._evaluate_peak_cut({"grid_w": -18000, "ev_conn": "43", "ev_w": 4600, "batt_w": 0})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEB, 0)])
        self.assertEqual(ctrl._pc_ev_target_w, 0)

        # Recovery: headroom = 12700 - 6500 = 6200 W; first poll starts hold timer (no write yet)
        calls.clear()
        ctrl._evaluate_peak_cut({"grid_w": -6500, "ev_conn": "43", "ev_w": 0, "batt_w": 0})
        self.assertEqual(calls, [])
        self.assertIsNotNone(ctrl._pc_headroom_since_mono)

        # After release_hold_sec -> restores EV 0xEB to 5900 W
        ctrl._pc_headroom_since_mono = _time.monotonic() - 50.0
        ctrl._evaluate_peak_cut({"grid_w": -6500, "ev_conn": "43", "ev_w": 0, "batt_w": 0})
        self.assertEqual(calls, [((0x02, 0x7E, 0x01), 0xEB, 5900)])
        self.assertFalse(ctrl._pc_ev_limited)
        self.assertFalse(ctrl._pc_fast_poll)

        # Battery charging overload -> throttles 027D01:0xEB, disable restores 4000 W immediately
        calls.clear()
        ctrl._evaluate_peak_cut({"grid_w": -13900, "ev_conn": "43", "ev_w": 0, "batt_w": 4000})
        self.assertEqual(calls, [((0x02, 0x7D, 0x01), 0xEB, 2800)])
        self.assertTrue(ctrl._pc_batt_limited)
        calls.clear()
        ctrl.update_peak_cut({"enabled": False})
        self.assertEqual(calls, [((0x02, 0x7D, 0x01), 0xEB, 4000)])
        self.assertFalse(ctrl._pc_batt_limited)

    def test_weather_jma_fallback_to_best_match(self):
        from nichicon_app.weather import build_weather_api_response

        issued = "2026-12-29T06:00:00+09:00"
        issued_ep = datetime.fromisoformat(issued).timestamp()
        d1_t = "2026-12-29T12:00:00+09:00"
        d4_t = "2027-01-01T12:00:00+09:00"
        self.db.upsert_weather_forecasts([
            # Day 1: JMA has valid solar radiation -> prefer JMA
            {
                "source": "open_meteo_jma",
                "issued_at": issued,
                "issued_epoch": issued_ep,
                "target_time": d1_t,
                "target_epoch": datetime.fromisoformat(d1_t).timestamp(),
                "lead_hours": 6,
                "temp_c": 12.0,
                "humidity_pct": 45.0,
                "cloud_cover_pct": 10.0,
                "shortwave_wm2": 500.0,
                "direct_wm2": 400.0,
                "diffuse_wm2": 100.0,
                "precip_mm": 0.0,
                "sunshine_sec": 3600.0,
            },
            {
                "source": "open_meteo_best",
                "issued_at": issued,
                "issued_epoch": issued_ep,
                "target_time": d1_t,
                "target_epoch": datetime.fromisoformat(d1_t).timestamp(),
                "lead_hours": 6,
                "temp_c": 99.0,
                "humidity_pct": 99.0,
                "cloud_cover_pct": 99.0,
                "shortwave_wm2": 100.0,
                "direct_wm2": 50.0,
                "diffuse_wm2": 50.0,
                "precip_mm": 5.0,
                "sunshine_sec": 600.0,
            },
            # Day 4: JMA has shortwave_wm2=None and stale cloud_cover_pct=0.0 -> fall back to best
            {
                "source": "open_meteo_jma",
                "issued_at": issued,
                "issued_epoch": issued_ep,
                "target_time": d4_t,
                "target_epoch": datetime.fromisoformat(d4_t).timestamp(),
                "lead_hours": 78,
                "temp_c": 15.0,
                "humidity_pct": 50.0,
                "cloud_cover_pct": 0.0,
                "shortwave_wm2": None,
                "direct_wm2": None,
                "diffuse_wm2": None,
                "precip_mm": 0.0,
                "sunshine_sec": None,
            },
            {
                "source": "open_meteo_best",
                "issued_at": issued,
                "issued_epoch": issued_ep,
                "target_time": d4_t,
                "target_epoch": datetime.fromisoformat(d4_t).timestamp(),
                "lead_hours": 78,
                "temp_c": 11.5,
                "humidity_pct": 60.0,
                "cloud_cover_pct": 48.0,
                "shortwave_wm2": 420.0,
                "direct_wm2": 280.0,
                "diffuse_wm2": 140.0,
                "precip_mm": 0.2,
                "sunshine_sec": 3000.0,
            },
        ])

        res = build_weather_api_response(self.db, location_name="test")
        self.assertEqual(res["primary_source"], "open_meteo_jma+best")
        by_day = {d["date"]: d for d in res["daily"]}

        d1 = by_day["2026-12-29"]
        self.assertEqual(d1["source"], "open_meteo_jma")
        self.assertEqual(d1["radiation_kwh_m2"], 0.5)
        self.assertEqual(d1["cloud_daytime_pct"], 10.0)

        d4 = by_day["2027-01-01"]
        self.assertEqual(d4["source"], "open_meteo_best")
        self.assertGreater(d4["radiation_kwh_m2"], 0.0)
        self.assertEqual(d4["radiation_kwh_m2"], 0.42)
        self.assertEqual(d4["cloud_daytime_pct"], 48.0)
        self.assertGreater(d4["sunshine_hours"], 0.0)
        self.assertEqual(d4["temp_max_c"], 11.5)


class TestConfig(unittest.TestCase):
    def test_load_dotenv_and_from_env(self):
        import os

        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env"
            env_file.write_text(
                "# comment\n"
                "NICHICON_TARGET_IP=192.0.2.55\n"
                "NICHICON_LOCATION_NAME=\"テスト市\"\n"
                "NICHICON_HTTP_PORT=9123\n",
                encoding="utf-8",
            )
            keys = ("NICHICON_TARGET_IP", "NICHICON_LOCATION_NAME", "NICHICON_HTTP_PORT")
            saved = {k: os.environ.pop(k, None) for k in keys}
            try:
                load_dotenv(env_file)
                cfg = AppConfig.from_env(env_file)
                self.assertEqual(cfg.target_ip, "192.0.2.55")
                self.assertEqual(cfg.location_name, "テスト市")
                self.assertEqual(cfg.http_port, 9123)
            finally:
                for k in keys:
                    os.environ.pop(k, None)
                    if saved[k] is not None:
                        os.environ[k] = saved[k]


if __name__ == "__main__":
    unittest.main()
