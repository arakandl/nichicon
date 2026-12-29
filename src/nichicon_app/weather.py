"""Weather & solar irradiance forecast fetcher (Open-Meteo + JMA official JSON)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .db import Database

JST = timezone(timedelta(hours=9))

OPEN_METEO_HOURLY_VARS = (
    "temperature_2m,relative_humidity_2m,cloud_cover,cloud_cover_low,cloud_cover_mid,cloud_cover_high,"
    "shortwave_radiation,direct_radiation,diffuse_radiation,precipitation,"
    "weather_code,sunshine_duration"
)


def _fetch_json(url: str, timeout: float = 20.0) -> Any:
    req = Request(url, headers={"User-Agent": "nichicon-ess-monitor/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_open_meteo_rows(source: str, payload: dict[str, Any], issued_dt: datetime) -> list[dict[str, Any]]:
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    issued_iso = issued_dt.isoformat(timespec="seconds")
    issued_epoch = issued_dt.timestamp()

    def _at(key: str, idx: int) -> Any:
        arr = hourly.get(key)
        if not isinstance(arr, list) or idx >= len(arr):
            return None
        return arr[idx]

    rows: list[dict[str, Any]] = []
    for idx, t_str in enumerate(times):
        target_dt = datetime.fromisoformat(t_str).replace(tzinfo=JST)
        target_epoch = target_dt.timestamp()
        lead_hours = int(round((target_epoch - issued_epoch) / 3600.0))
        rows.append({
            "source": source,
            "issued_at": issued_iso,
            "issued_epoch": issued_epoch,
            "target_time": target_dt.isoformat(timespec="seconds"),
            "target_epoch": target_epoch,
            "lead_hours": lead_hours,
            "temp_c": _at("temperature_2m", idx),
            "humidity_pct": _at("relative_humidity_2m", idx),
            "cloud_cover_pct": _at("cloud_cover", idx),
            "cloud_low_pct": _at("cloud_cover_low", idx),
            "cloud_mid_pct": _at("cloud_cover_mid", idx),
            "cloud_high_pct": _at("cloud_cover_high", idx),
            "shortwave_wm2": _at("shortwave_radiation", idx),
            "direct_wm2": _at("direct_radiation", idx),
            "diffuse_wm2": _at("diffuse_radiation", idx),
            "precip_mm": _at("precipitation", idx),
            "weather_code": _at("weather_code", idx),
            "sunshine_sec": _at("sunshine_duration", idx),
        })
    return rows


def fetch_and_store_weather(
    db: Database,
    *,
    lat: float = 35.6812,
    lon: float = 139.7671,
    jma_area_code: str = "130000",
) -> dict[str, Any]:
    """Fetch Open-Meteo (jma_seamless + best_match) and JMA official forecasts."""
    issued_dt = datetime.now(JST).replace(microsecond=0)
    summary: dict[str, Any] = {
        "issued_at": issued_dt.isoformat(timespec="seconds"),
        "open_meteo_jma_rows": 0,
        "open_meteo_best_rows": 0,
        "jma_ok": False,
        "errors": [],
    }

    for source, model in (
        ("open_meteo_jma", "jma_seamless"),
        ("open_meteo_best", "best_match"),
    ):
        try:
            qs = urlencode({
                "latitude": lat,
                "longitude": lon,
                "hourly": OPEN_METEO_HOURLY_VARS,
                "models": model,
                "forecast_days": 7,
                "timezone": "Asia/Tokyo",
            })
            data = _fetch_json(f"https://api.open-meteo.com/v1/forecast?{qs}")
            rows = _parse_open_meteo_rows(source, data, issued_dt)
            db.upsert_weather_forecasts(rows)
            summary[f"{source}_rows"] = len(rows)
        except Exception as exc:
            summary["errors"].append(f"{source}: {exc}")

    try:
        jma_url = f"https://www.jma.go.jp/bosai/forecast/data/forecast/{jma_area_code}.json"
        jma_data = _fetch_json(jma_url)
        report_dt = (
            jma_data[0].get("reportDatetime")
            if isinstance(jma_data, list) and jma_data
            else issued_dt.isoformat(timespec="seconds")
        )
        db.upsert_jma_forecast(
            issued_dt.isoformat(timespec="seconds"),
            str(report_dt),
            json.dumps(jma_data, ensure_ascii=False),
        )
        summary["jma_ok"] = True
        summary["jma_report_datetime"] = report_dt
    except Exception as exc:
        summary["errors"].append(f"jma: {exc}")

    if not summary["errors"] or summary["open_meteo_jma_rows"] or summary["open_meteo_best_rows"]:
        db.set_setting("last_weather_fetch_at", issued_dt.isoformat(timespec="seconds"))

    return summary


def _extract_jma_summary(
    jma_row: dict[str, Any] | None,
    subarea_code: str = "130010",
) -> dict[str, Any] | None:
    if not jma_row:
        return None
    try:
        data = json.loads(jma_row["raw_json"])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, list) or not data:
        return None

    out: dict[str, Any] = {
        "fetched_at": jma_row["fetched_at"],
        "report_datetime": jma_row["report_datetime"],
        "office": data[0].get("publishingOffice"),
        "short_term": [],
    }
    try:
        ts = data[0]["timeSeries"][0]
        time_defs = ts.get("timeDefines", [])
        areas = ts.get("areas", [])
        subarea = next(
            (a for a in areas if a.get("area", {}).get("code") == subarea_code),
            areas[0] if areas else None,
        )
        if subarea:
            out["area_name"] = subarea.get("area", {}).get("name")
            weathers = subarea.get("weathers", [])
            for i, td in enumerate(time_defs):
                out["short_term"].append({
                    "date": td[:10],
                    "weather": (weathers[i].replace("　", " ") if i < len(weathers) else ""),
                })
    except (KeyError, IndexError, TypeError):
        pass
    return out


def build_weather_api_response(
    db: Database,
    *,
    subarea_code: str = "130010",
    location_name: str = "",
) -> dict[str, Any]:
    """Build structured 7-day solar/weather forecast response for API & dashboard."""
    jma_issued, jma_rows = db.get_latest_open_meteo_rows("open_meteo_jma")
    best_issued, best_rows = db.get_latest_open_meteo_rows("open_meteo_best")

    fill_fields = (
        "temp_c",
        "humidity_pct",
        "cloud_cover_pct",
        "shortwave_wm2",
        "direct_wm2",
        "diffuse_wm2",
        "precip_mm",
        "sunshine_sec",
    )
    jma_by_time = {r["target_time"]: r for r in jma_rows}
    best_by_time = {r["target_time"]: r for r in best_rows}
    all_times = sorted(set(jma_by_time) | set(best_by_time))

    merged_rows: list[dict[str, Any]] = []
    used_sources: set[str] = set()
    for t in all_times:
        jr = jma_by_time.get(t)
        br = best_by_time.get(t)
        if jr is not None and jr.get("shortwave_wm2") is not None:
            row = dict(jr)
            if br is not None:
                for k in fill_fields:
                    if row.get(k) is None and br.get(k) is not None:
                        row[k] = br[k]
            row["_src"] = "open_meteo_jma"
            used_sources.add("open_meteo_jma")
            merged_rows.append(row)
        elif br is not None:
            row = dict(br)
            if jr is not None:
                for k in fill_fields:
                    if row.get(k) is None and jr.get(k) is not None:
                        row[k] = jr[k]
            row["_src"] = "open_meteo_best"
            used_sources.add("open_meteo_best")
            merged_rows.append(row)
        elif jr is not None:
            row = dict(jr)
            row["_src"] = "open_meteo_jma"
            used_sources.add("open_meteo_jma")
            merged_rows.append(row)

    if used_sources == {"open_meteo_jma", "open_meteo_best"}:
        primary_source = "open_meteo_jma+best"
    elif "open_meteo_jma" in used_sources:
        primary_source = "open_meteo_jma"
    else:
        primary_source = "open_meteo_best"
    primary_issued = jma_issued or best_issued

    jma_summary = _extract_jma_summary(db.get_latest_jma_forecast(), subarea_code=subarea_code)
    jma_text_by_date: dict[str, str] = {}
    if jma_summary:
        for st in jma_summary.get("short_term", []):
            jma_text_by_date[st["date"]] = st["weather"]

    daily_map: dict[str, list[dict[str, Any]]] = {}
    for row in merged_rows:
        day = row["target_time"][:10]
        daily_map.setdefault(day, []).append(row)

    daily: list[dict[str, Any]] = []
    for day, grp in sorted(daily_map.items()):
        temps = [g["temp_c"] for g in grp if g["temp_c"] is not None]
        hums = [g["humidity_pct"] for g in grp if g.get("humidity_pct") is not None]
        daytime_clouds = [
            g["cloud_cover_pct"]
            for g in grp
            if g["cloud_cover_pct"] is not None and 7 <= int(g["target_time"][11:13]) <= 16
        ]
        all_clouds = [g["cloud_cover_pct"] for g in grp if g["cloud_cover_pct"] is not None]
        clouds = daytime_clouds if daytime_clouds else all_clouds
        rad_kwh_m2 = round(
            sum((g["shortwave_wm2"] or 0.0) for g in grp) / 1000.0,
            2,
        )
        precip = round(sum((g["precip_mm"] or 0.0) for g in grp), 1)
        sun_hours = round(sum((g["sunshine_sec"] or 0.0) for g in grp) / 3600.0, 1)
        peak_rad = max(((g["shortwave_wm2"] or 0.0) for g in grp), default=0.0)
        day_srcs = {g.get("_src") for g in grp}
        if day_srcs == {"open_meteo_jma", "open_meteo_best"}:
            day_src = "jma+best"
        elif "open_meteo_jma" in day_srcs:
            day_src = "open_meteo_jma"
        else:
            day_src = "open_meteo_best"
        daily.append({
            "date": day,
            "temp_min_c": round(min(temps), 1) if temps else None,
            "temp_max_c": round(max(temps), 1) if temps else None,
            "humidity_avg_pct": round(sum(hums) / len(hums), 0) if hums else None,
            "cloud_daytime_pct": round(sum(clouds) / len(clouds), 0) if clouds else None,
            "radiation_kwh_m2": rad_kwh_m2,
            "peak_shortwave_wm2": round(peak_rad, 0),
            "sunshine_hours": sun_hours,
            "precip_mm": precip,
            "jma_weather": jma_text_by_date.get(day),
            "source": day_src,
        })

    return {
        "location_name": location_name,
        "primary_source": primary_source,
        "issued_at": primary_issued,
        "sources": {
            "open_meteo_jma": {"issued_at": jma_issued, "rows": len(jma_rows)},
            "open_meteo_best": {"issued_at": best_issued, "rows": len(best_rows)},
        },
        "jma": jma_summary,
        "daily": daily,
        "hourly": [
            {
                "target_time": r["target_time"],
                "temp_c": r["temp_c"],
                "humidity_pct": r.get("humidity_pct"),
                "cloud_cover_pct": r["cloud_cover_pct"],
                "shortwave_wm2": r["shortwave_wm2"],
                "direct_wm2": r["direct_wm2"],
                "diffuse_wm2": r["diffuse_wm2"],
                "precip_mm": r["precip_mm"],
            }
            for r in merged_rows[:48]
        ],
    }
