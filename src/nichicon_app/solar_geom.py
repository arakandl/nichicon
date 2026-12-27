"""Pure-stdlib NOAA solar position algorithm (elevation & azimuth)."""

from __future__ import annotations

from datetime import datetime, timezone
import math


def _julian_day(dt_utc: datetime) -> float:
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)
    year = dt_utc.year
    month = dt_utc.month
    day = dt_utc.day + (
        dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0
    ) / 24.0
    if month <= 2:
        year -= 1
        month += 12
    a = year // 100
    b = 2 - a + (a // 4)
    return int(365.25 * (year + 4716)) + int(30.6001 * (month + 1)) + day + b - 1524.5


def solar_position(dt_utc: datetime, lat: float, lon: float) -> tuple[float, float]:
    """Return (elevation_deg, azimuth_deg) for the given UTC datetime and coordinates.

    Azimuth is measured clockwise from North (0=N, 90=E, 180=S, 270=W).
    Elevation is in degrees above the horizon (negative at night).
    """
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)

    jd = _julian_day(dt_utc)
    jc = (jd - 2451545.0) / 36525.0

    geom_mean_long_sun = (280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360.0
    geom_mean_anom_sun = 357.52911 + jc * (35999.05029 - 0.0001537 * jc)
    eccent_earth_orbit = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)

    anom_rad = math.radians(geom_mean_anom_sun)
    sun_eq_of_ctr = (
        math.sin(anom_rad) * (1.914602 - jc * (0.004817 + 0.000014 * jc))
        + math.sin(2 * anom_rad) * (0.019993 - 0.000101 * jc)
        + math.sin(3 * anom_rad) * 0.000289
    )
    sun_true_long = geom_mean_long_sun + sun_eq_of_ctr
    sun_app_long = sun_true_long - 0.00569 - 0.00478 * math.sin(
        math.radians(125.04 - 1934.136 * jc)
    )

    mean_obliq_ecliptic = (
        23.0
        + (
            26.0
            + (
                21.448
                - jc * (46.815 + jc * (0.00059 - jc * 0.001813))
            )
            / 60.0
        )
        / 60.0
    )
    obliq_corr = mean_obliq_ecliptic + 0.00256 * math.cos(
        math.radians(125.04 - 1934.136 * jc)
    )

    sun_declin_rad = math.asin(
        math.sin(math.radians(obliq_corr)) * math.sin(math.radians(sun_app_long))
    )

    var_y = math.tan(math.radians(obliq_corr / 2.0)) ** 2
    l0_rad = math.radians(geom_mean_long_sun)
    eq_of_time = 4.0 * math.degrees(
        var_y * math.sin(2 * l0_rad)
        - 2 * eccent_earth_orbit * math.sin(anom_rad)
        + 4 * eccent_earth_orbit * var_y * math.sin(anom_rad) * math.cos(2 * l0_rad)
        - 0.5 * var_y * var_y * math.sin(4 * l0_rad)
        - 1.25 * eccent_earth_orbit * eccent_earth_orbit * math.sin(2 * anom_rad)
    )

    utc_minutes = dt_utc.hour * 60.0 + dt_utc.minute + dt_utc.second / 60.0
    true_solar_time = (utc_minutes + eq_of_time + 4.0 * lon) % 1440.0
    hour_angle = true_solar_time / 4.0 - 180.0 if true_solar_time / 4.0 >= 0 else true_solar_time / 4.0 + 180.0

    lat_rad = math.radians(lat)
    ha_rad = math.radians(hour_angle)
    cos_zenith = (
        math.sin(lat_rad) * math.sin(sun_declin_rad)
        + math.cos(lat_rad) * math.cos(sun_declin_rad) * math.cos(ha_rad)
    )
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith_rad = math.acos(cos_zenith)
    zenith_deg = math.degrees(zenith_rad)
    elev_deg = 90.0 - zenith_deg

    # Atmospheric refraction correction for low positive elevations
    if elev_deg > -0.575:
        te = math.tan(math.radians(elev_deg))
        if elev_deg > 85.0:
            refrac = 0.0
        elif elev_deg > 5.0:
            refrac = (58.1 / te - 0.07 / (te ** 3) + 0.000086 / (te ** 5)) / 3600.0
        elif elev_deg > -0.575:
            refrac = (
                1735.0
                + elev_deg
                * (-518.2 + elev_deg * (103.4 + elev_deg * (-12.79 + elev_deg * 0.711)))
            ) / 3600.0
        else:
            refrac = 0.0
        elev_deg += refrac

    sin_zenith = math.sin(zenith_rad)
    if sin_zenith < 1e-6:
        azim_deg = 180.0
    else:
        cos_azim = (
            math.sin(lat_rad) * math.cos(zenith_rad) - math.sin(sun_declin_rad)
        ) / (math.cos(lat_rad) * sin_zenith)
        cos_azim = max(-1.0, min(1.0, cos_azim))
        azim_raw = math.degrees(math.acos(cos_azim))
        if hour_angle > 0:
            azim_deg = (azim_raw + 180.0) % 360.0
        else:
            azim_deg = (540.0 - azim_raw) % 360.0

    return round(elev_deg, 2), round(azim_deg, 2)
