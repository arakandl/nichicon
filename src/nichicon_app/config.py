"""Application configuration loaded from .env, environment variables, and neutral defaults."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name)
    return int(val) if val is not None else default


def _env_float(name: str, default: float) -> float:
    val = os.environ.get(name)
    return float(val) if val is not None else default


def load_dotenv(path: str | Path | None = None) -> None:
    """Minimal zero-dependency .env loader (does not overwrite existing env vars)."""
    candidates: list[Path]
    if path is not None:
        candidates = [Path(path)]
    else:
        candidates = []
        env_file = os.environ.get("NICHICON_ENV_FILE")
        if env_file:
            candidates.append(Path(env_file))
        candidates.append(Path.cwd() / ".env")
        candidates.append(Path(__file__).resolve().parents[2] / ".env")

    for candidate in candidates:
        if not candidate.is_file():
            continue
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export ") :].strip()
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key:
                os.environ.setdefault(key, val)
        break


@dataclass(frozen=True)
class AppConfig:
    target_ip: str = "192.0.2.33"
    local_ip: str = "0.0.0.0"
    echonet_port: int = 3610
    poll_interval_sec: float = 10.0
    weather_interval_sec: float = 21600.0
    lat: float = 35.6812
    lon: float = 139.7671
    location_name: str = "東京"
    jma_area_code: str = "130000"
    jma_subarea_code: str = "130010"
    db_path: str = "./data/nichicon.db"
    backup_dir: str = "./data/backups"
    backup_keep_days: int = 90
    http_host: str = "0.0.0.0"
    http_port: int = 8100

    @classmethod
    def from_env(cls, env_path: str | Path | None = None) -> AppConfig:
        load_dotenv(env_path)
        return cls(
            target_ip=_env_str("NICHICON_TARGET_IP", cls.target_ip),
            local_ip=_env_str("NICHICON_LOCAL_IP", cls.local_ip),
            echonet_port=_env_int("NICHICON_ECHONET_PORT", cls.echonet_port),
            poll_interval_sec=_env_float("NICHICON_POLL_INTERVAL_SEC", cls.poll_interval_sec),
            weather_interval_sec=_env_float("NICHICON_WEATHER_INTERVAL_SEC", cls.weather_interval_sec),
            lat=_env_float("NICHICON_LAT", cls.lat),
            lon=_env_float("NICHICON_LON", cls.lon),
            location_name=_env_str("NICHICON_LOCATION_NAME", cls.location_name),
            jma_area_code=_env_str("NICHICON_JMA_AREA_CODE", cls.jma_area_code),
            jma_subarea_code=_env_str("NICHICON_JMA_SUBAREA_CODE", cls.jma_subarea_code),
            db_path=_env_str("NICHICON_DB_PATH", cls.db_path),
            backup_dir=_env_str("NICHICON_BACKUP_DIR", cls.backup_dir),
            backup_keep_days=_env_int("NICHICON_BACKUP_KEEP_DAYS", cls.backup_keep_days),
            http_host=_env_str("NICHICON_HTTP_HOST", cls.http_host),
            http_port=_env_int("NICHICON_HTTP_PORT", cls.http_port),
        )
