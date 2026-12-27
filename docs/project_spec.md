# Nichicon ESS-T3 Monitoring & Control Project Specification

## 1. Target System & Network Environment
- **Target hardware**: Nichicon ESS-T3 tribrid energy system (Solar PV + Storage Battery + V2H)
- **Target IP**: Configured via `NICHICON_TARGET_IP` in `.env` (UDP port `3610`, ECHONET Lite)
- **Resident server**: Linux host configured via `NICHICON_LOCAL_IP` in `.env`
  - Remote PC/smartphone access via Tailscale (`NICHICON_HTTP_PORT`, default `8100`)
- **Existing HEMS**: A Panasonic HEMS controller already exists on the network. It is out of scope for management, but any related observations/traffic must be logged in [hems_notes.md](hems_notes.md).
- **Safety policy**: All automated write features (guardrails and solar-surplus battery-priority charging) default to disabled (`enabled: false`).

## 2. Phased Roadmap

### Phase 1: Real-Time Monitoring & Visualization
- Collect ESS-T3 operational data in real time via ECHONET Lite (10-second interval).
- Persist raw telemetry, hourly ML rollups (with solar geometry), and weather forecast snapshots in SQLite.
- Provide a custom lightweight Web dashboard accessible via Tailscale.
- Keep architecture decoupled (collector, storage, structured JSON API) so future Home Assistant integration (REST/MQTT) is straightforward.

### Phase 2: Remote Control
- Battery operation mode switching & charge/discharge schedule timers (`027D01:0xF4`).
- Battery discharge lower limit in 10% steps (`027D01:0xF2`).
- Battery force charge / discharge / standby / auto (`027D01:0xDA`) and dynamic charge power throttling (`027D01:0xEB`).
- EV charge / discharge start & stop (`027E01:0xDA`) and connector lock state monitoring (`027E01:0xC7`).
- Software SOC guardrails (battery charge upper limit, EV charge upper limit, EV discharge lower limit).
- Software solar-surplus battery-priority charging mode using dynamic `027D01:0xEB` throttling.

### Phase 3: Weather-Aware Automated Control
- **Core principles**: Maximize solar PV self-consumption for home loads and EV operation, and minimize grid export. Decide whether and how much to charge the storage battery and EV during cheaper night hours based on forecasted solar generation, expected daytime home consumption, and EV demand.
- **Load & demand correlation tracking**: Track daily total, daytime (06:00–01:00), and night (01:00–06:00) home consumption alongside temperature (avg/min/max, HDD/CDD), humidity (`relative_humidity_2m`), weekday/weekend flags, and EV away-trip consumption (`ev_trips`).
- **Schedule & rest-time constraint**: `027D01:0xF4` requires total charge + discharge duration ≤ **23h 50m** (≥ 10 min unassigned gap per day, no overlap). In the tribrid setup, battery and EV have independent batteries/BMSs so separate rest windows are fine electrochemically; Phase 3 automated control (`0xDA`/`0xEB`) should still ensure the storage battery gets at least one 10–15 min idle (`0 A`) window per day for OCV/SOC calibration, cell balancing, and shared PCS health.
- **Contract / Tariff context**:
  - Currently under **FIT** (Feed-in Tariff).
  - Electricity plan: **TEPCO Smart Life L** (lower night rate **01:00–06:00**).
- **Location**: Configured via `NICHICON_LAT`, `NICHICON_LON`, `NICHICON_LOCATION_NAME`, `NICHICON_JMA_AREA_CODE`, and `NICHICON_JMA_SUBAREA_CODE` in `.env`.

## 3. Deployed Phase 1 + Phase 2 Service
- **systemd unit**: `nichicon-ess.service` (`enabled`, `active (running)`, reads `.env` via `EnvironmentFile`)
- **Web Dashboard URL**: `http://<HOST_OR_TAILSCALE_IP>:8100/`
- **Database & Backup**:
  - Active SQLite DB (WAL mode): `NICHICON_DB_PATH` (configured in `.env`)
  - Daily online backups (`NICHICON_BACKUP_KEEP_DAYS` retention): `NICHICON_BACKUP_DIR` (configured in `.env`)
- **Weather Forecast Collection** (4×/day at 00:05/06:05/12:05/18:05 JST):
  - Open-Meteo `jma_seamless` & `best_match` (7-day hourly irradiance, cloud layers, temp, humidity `relative_humidity_2m`, precip, sunshine)
  - JMA official JSON (`NICHICON_JMA_AREA_CODE` / `NICHICON_JMA_SUBAREA_CODE`)
- **REST API (Home Assistant / ML export friendly)**:
  - `GET /api/status` — live telemetry, parsed `0xF4` schedule, guardrails, solar-priority state, DB stats
  - `GET /api/history?range=1h|6h|24h|7d` — time-series data
  - `GET /api/daily?days=90` — daily summaries (Smart Life L day/night split, weather, HDD/CDD) & EV trips
  - `GET /api/weather` — 7-day daily & hourly forecast summary
  - `GET /api/logs?limit=50` — control & external state-change audit log
  - `GET /api/export/daily.csv?days=365` — ML-ready daily summary (temp/humidity vs load)
  - `GET /api/export/hourly.csv?days=365` — ML-ready hourly rollup joined with weather forecasts & solar geometry
  - `GET /api/export/forecasts.csv?days=30` — raw forecast snapshots with `lead_hours`
  - `POST /api/control/mode_schedule`, `/battery_discharge_min`, `/battery_mode`, `/ev_mode`
  - `POST /api/guardrails`, `/api/solar_batt_priority`, `/api/admin/backup`
- **Key Reference Docs**:
  - [discovery_report.md](discovery_report.md)
  - [epc_experiments.md](epc_experiments.md)
  - [set_experiments.md](set_experiments.md)
  - [hems_notes.md](hems_notes.md)

## 4. References
- Hirolog: *Programmatically set recharge and discharge times for Nichicon storage batteries*
  https://blog.hiroaki.jp/blog/2023/02/26/programmatically-set-recharge-and-discharge-times-for-nichicon-storage-batteries/
- ECHONET Consortium: *Storage Battery / HEMS Controller AIF Specification Ver. 1.10*
  https://echonet.jp/wp/wp-content/uploads/pdf/General/Standard/AIF/sb/sb_aif_ver1.10.pdf
