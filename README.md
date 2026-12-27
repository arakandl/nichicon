# Nichicon ESS-T3 Monitoring & Control

Zero-dependency Python 3 server for monitoring, logging, weather-forecast snapshotting, and controlling a Nichicon ESS-T3 tribrid energy system (Solar PV + Storage Battery + V2H) via ECHONET Lite.

## Features
- **Zero-dependency ECHONET Lite client** (`src/nichicon_el/`): Supports `Get`, `SetC`, `SetI`, property maps, passive multicast listening, and verified ESS-T3X1V / ES-T3V1 vendor EPC decoders (`0xF0`, `0xF2`, `0xF4`, `0xF5`, `0xF6`).
- **Real-time telemetry & ML-ready storage** (`src/nichicon_app/`):
  - Polls ESS-T3 every 10 seconds into SQLite (WAL mode).
  - Maintains `hourly_summary` rollups with separate ESS-T3 PV / external PV energy, curtailment flags, and NOAA solar elevation/azimuth.
  - Captures 7-day hourly forecast snapshots 4×/day from Open-Meteo (`jma_seamless`, `best_match`) and JMA official JSON with `issued_at`, `target_time`, and `lead_hours`.
  - Runs daily online SQLite backups (`sqlite3.backup`) to a configurable backup directory.
- **Remote control & Web dashboard** (`http://<HOST>:8100/`):
  - Self-contained responsive dark UI (PC & smartphone friendly, no external CDNs).
  - Operating mode & schedule control (`027D01:0xF4`), discharge lower limit in 10% steps (`027D01:0xF2`), battery direct control (`027D01:0xDA`), EV charge/discharge/stop (`027E01:0xDA`), and connector lock status (`027E01:0xC7`).
  - Toggleable software SOC guardrails and solar-surplus battery-priority charging mode using dynamic `027D01:0xEB` throttling (all disabled by default).
  - Home-Assistant-friendly REST JSON APIs and CSV exports (`/api/export/hourly.csv`, `/api/export/forecasts.csv`).

## Setup
```bash
cp .env.example .env
# Edit .env with your local ESS-T3 IP, host VLAN IP, coordinates, and backup path.
```

`.env` and `data/` are gitignored so local IPs, location, device serial numbers, and runtime databases are never committed.

## Run
```bash
PYTHONPATH=src python3 -m nichicon_app
```

For `systemd`, include `EnvironmentFile=/path/to/nichicon/.env` in the service unit.

## CLI Tools
- `scripts/discover.py`: Strictly read-only discovery & property dump.
- `scripts/watch_diff.py`: Live read-only EPC change watcher for interactive controller testing.
- `scripts/exp_snap.py`: Read-only snapshot & diff helper.
- `scripts/test_set.py`: Safe logged `SetC`/`SetI` verification tool with before/after read-back.

## Tests
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Documentation
- [docs/project_spec.md](docs/project_spec.md)
- [docs/discovery_report.md](docs/discovery_report.md)
- [docs/epc_experiments.md](docs/epc_experiments.md)
- [docs/set_experiments.md](docs/set_experiments.md)
- [docs/hems_notes.md](docs/hems_notes.md)
