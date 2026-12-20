"""High-accuracy live weather engine (Open-Meteo ECMWF/ICON + live METAR station calibration)."""

import concurrent.futures
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from .seed_catalog import get_all_seeds

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ENSEMBLE_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
OPEN_METEO_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
AVWX_METAR_URL = "https://aviationweather.gov/api/data/metar"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
BIGDATACLOUD_REVERSE_URL = "https://api.bigdatacloud.net/data/reverse-geocode-client"

# Short backoff when IPv4-only /v1/forecast times out on IPv6-only networks
_FORECAST_BACKOFF_UNTIL = 0.0
_METAR_CACHE: Dict[str, Tuple[float, List[Dict]]] = {}

WMO_CODES: Dict[int, Dict[str, str]] = {
    0: {"en": "Clear Sky", "hi": "साफ आसमान", "gu": "ચોખ્ખું આકાશ"},
    1: {"en": "Mainly Clear", "hi": "लगभग साफ मौसम", "gu": "મુખ્યત્વે ચોખ્ખું"},
    2: {"en": "Partly Cloudy", "hi": "आंशिक बादल", "gu": "આંશિક વાદળછાયું"},
    3: {"en": "Overcast", "hi": "घने बादल", "gu": "વાદળછાયું"},
    45: {"en": "Foggy", "hi": "कोहरा", "gu": "ધુમ્મસ"},
    48: {"en": "Dense Fog", "hi": "घना कोहरा", "gu": "ગાઢ ધુમ્મસ"},
    51: {"en": "Light Drizzle", "hi": "हल्की बूंदाबांदी", "gu": "હળવો ઝરમર વરસાદ"},
    53: {"en": "Moderate Drizzle", "hi": "मध्यम बूंदाबांदी", "gu": "મધ્યમ ઝરમર વરસાદ"},
    55: {"en": "Dense Drizzle", "hi": "तेज बूंदाबांदी", "gu": "ભારે ઝરમર વરસાદ"},
    61: {"en": "Light Rain", "hi": "हल्की बारिश", "gu": "હળવો વરસાદ"},
    63: {"en": "Moderate Rain", "hi": "मध्यम बारिश", "gu": "મધ્યમ વરસાદ"},
    65: {"en": "Heavy Rain", "hi": "भारी बारिश", "gu": "ભારે વરસાદ"},
    80: {"en": "Light Rain Showers", "hi": "हल्की बौछारें", "gu": "હળવા ઝાપટાં"},
    81: {"en": "Moderate Showers", "hi": "मध्यम बौछारें", "gu": "મધ્યમ ઝાપટાં"},
    82: {"en": "Heavy Showers", "hi": "तेज बौछारें", "gu": "ભારે ઝાપટાં"},
    95: {"en": "Thunderstorm", "hi": "आंधी व गरज के साथ बारिश", "gu": "ગાજવીજ સાથે વરસાદ"},
    96: {"en": "Thunderstorm with Hail", "hi": "ओलावृष्टि व गरज", "gu": "કરા સાથે વાવાઝોડું"},
    99: {"en": "Severe Thunderstorm", "hi": "तेज आंधी व ओले", "gu": "ભારે વાવાઝોડું"},
}

POPULAR_MANUAL_LOCATIONS: List[Dict] = [
    {"name": "Anand", "region": "Gujarat", "country": "India", "latitude": 22.5645, "longitude": 72.9289},
    {"name": "Rajkot", "region": "Gujarat", "country": "India", "latitude": 22.3039, "longitude": 70.8022},
    {"name": "Surat", "region": "Gujarat", "country": "India", "latitude": 21.1702, "longitude": 72.8311},
    {"name": "Ahmedabad", "region": "Gujarat", "country": "India", "latitude": 23.0225, "longitude": 72.5714},
    {"name": "Nashik", "region": "Maharashtra", "country": "India", "latitude": 19.9975, "longitude": 73.7898},
    {"name": "Pune", "region": "Maharashtra", "country": "India", "latitude": 18.5204, "longitude": 73.8567},
    {"name": "Indore", "region": "Madhya Pradesh", "country": "India", "latitude": 22.7196, "longitude": 75.8577},
    {"name": "Jaipur", "region": "Rajasthan", "country": "India", "latitude": 26.9124, "longitude": 75.7873},
    {"name": "Ludhiana", "region": "Punjab", "country": "India", "latitude": 30.9010, "longitude": 75.8573},
    {"name": "Varanasi", "region": "Uttar Pradesh", "country": "India", "latitude": 25.3176, "longitude": 82.9739},
]


class WeatherAPIError(RuntimeError):
    """Raised when live weather retrieval from Open-Meteo fails."""


def _http_get_json(url: str, timeout: float = 8.0):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BeejSutraMobilePWA/3.1 (+https://open-meteo.com)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8").strip()
        return json.loads(text) if text else {}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(math.sqrt(a))


def _magnus_rh_percent(temp_c: float, dewp_c: float) -> int:
    """Compute exact relative humidity (%) from measured air temperature & dewpoint."""
    es_t = math.exp((17.625 * temp_c) / (243.04 + temp_c))
    es_d = math.exp((17.625 * dewp_c) / (243.04 + dewp_c))
    return int(max(5, min(100, round(100.0 * (es_d / es_t)))))


def _metar_to_wmo_code(wx_str: str, clouds: List[Dict]) -> Optional[int]:
    wx = (wx_str or "").upper()
    if "TS" in wx:
        return 95
    if "+RA" in wx or "+SHRA" in wx:
        return 65
    if "SHRA" in wx:
        return 80
    if "RA" in wx:
        return 61 if "-RA" in wx else 63
    if "DZ" in wx:
        return 51
    if "FG" in wx:
        return 45

    covers = [str((c or {}).get("cover", "")).upper() for c in (clouds or [])]
    if "OVC" in covers:
        return 3
    if "BKN" in covers or "SCT" in covers:
        return 2
    if "FEW" in covers:
        return 1
    if clouds is not None:
        return 0
    return None


def _fetch_nearby_metar_observation(latitude: float, longitude: float) -> Optional[Dict]:
    """Fetch live physical WMO/METAR ground weather station measurements near the farmer."""
    cache_key = f"{round(latitude * 2) / 2:.1f},{round(longitude * 2) / 2:.1f}"
    now_mono = time.monotonic()
    cached_entry = _METAR_CACHE.get(cache_key)
    if cached_entry and now_mono < cached_entry[0]:
        rows = cached_entry[1]
    else:
        bbox = f"{latitude - 1.25:.2f},{longitude - 1.25:.2f},{latitude + 1.25:.2f},{longitude + 1.25:.2f}"
        url = f"{AVWX_METAR_URL}?bbox={bbox}&format=json"
        rows = None
        for attempt_timeout in (5.0, 7.5):
            try:
                rows = _http_get_json(url, timeout=attempt_timeout)
                if isinstance(rows, list) and rows:
                    _METAR_CACHE[cache_key] = (now_mono + 120.0, rows)
                    break
            except Exception:
                rows = None
    if not isinstance(rows, list) or not rows:
        return None

    now_utc = datetime.now(timezone.utc)
    candidates: List[Tuple[float, Dict]] = []
    for st in rows:
        slat = st.get("lat")
        slon = st.get("lon")
        stemp = st.get("temp")
        if slat is None or slon is None or stemp is None:
            continue
        dist = _haversine_km(latitude, longitude, float(slat), float(slon))
        if dist > 120.0:
            continue

        # Ignore stale reports older than 3 hours
        rep_str = str(st.get("reportTime", "")).replace("Z", "+00:00")
        age_mins = 60.0
        if rep_str:
            try:
                rep_dt = datetime.fromisoformat(rep_str)
                if rep_dt.tzinfo is None:
                    rep_dt = rep_dt.replace(tzinfo=timezone.utc)
                age_mins = max(0.0, (now_utc - rep_dt).total_seconds() / 60.0)
                if age_mins > 180.0:
                    continue
            except ValueError:
                pass

        dewp = st.get("dewp")
        rh = _magnus_rh_percent(float(stemp), float(dewp)) if dewp is not None else None
        wspd_kt = st.get("wspd")
        wind_kmh = round(float(wspd_kt) * 1.852, 1) if wspd_kt is not None else None
        wmo = _metar_to_wmo_code(st.get("wxString", ""), st.get("clouds") or [])

        candidates.append(
            (
                dist,
                {
                    "icao": str(st.get("icaoId") or ""),
                    "station_name": str(st.get("name") or ""),
                    "dist_km": round(dist, 1),
                    "age_mins": round(age_mins),
                    "temp_c": float(stemp),
                    "humidity": rh,
                    "wind_kmh": wind_kmh,
                    "wmo_code": wmo,
                    "report_time": st.get("reportTime") or "",
                },
            )
        )

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0])
    nearest_dist, nearest = candidates[0]

    # Inverse-distance blend of close stations so readings match local microclimate accurately
    close = [c for d, c in candidates if d <= max(75.0, nearest_dist + 35.0)][:3]
    weights = [1.0 / (c["dist_km"] + 12.0) for c in close]
    w_sum = sum(weights)

    obs_temp = round(sum(c["temp_c"] * w for c, w in zip(close, weights)) / w_sum, 1)
    hum_items = [(c["humidity"], w) for c, w in zip(close, weights) if c["humidity"] is not None]
    obs_rh = (
        int(round(sum(h * w for h, w in hum_items) / sum(w for _, w in hum_items)))
        if hum_items
        else None
    )
    wind_items = [(c["wind_kmh"], w) for c, w in zip(close, weights) if c["wind_kmh"] is not None]
    obs_wind = (
        round(sum(wd * w for wd, w in wind_items) / sum(w for _, w in wind_items), 1)
        if wind_items
        else None
    )

    return {
        "nearest_icao": nearest["icao"],
        "nearest_name": nearest["station_name"],
        "nearest_km": round(nearest_dist, 1),
        "temp_c": obs_temp,
        "humidity": obs_rh,
        "wind_kmh": obs_wind,
        "wmo_code": nearest["wmo_code"],
        "report_time": nearest["report_time"],
    }


def get_condition_labels(weather_code: int) -> Dict[str, str]:
    """Return EN/HI/GU condition text for a WMO weather code."""
    if weather_code in WMO_CODES:
        return WMO_CODES[weather_code]
    if weather_code in (56, 57, 66, 67):
        return WMO_CODES[61]
    if weather_code in (71, 73, 75, 77, 85, 86):
        return {"en": "Cold / Frost Risk", "hi": "अत्यधिक ठंड / पाला", "gu": "તીવ્ર ઠંડી / હિમ"}
    return {"en": "Partly Cloudy", "hi": "सामान्य मौसम", "gu": "સામાન્ય હવામાન"}


def get_current_indian_season(now: Optional[datetime] = None) -> str:
    """Map calendar month to Indian cropping season (rabi, zaid, kharif)."""
    month = (now or datetime.now()).month
    if month in (10, 11, 12, 1, 2):
        return "rabi"
    if month in (3, 4, 5):
        return "zaid"
    return "kharif"


def reverse_geocode(latitude: float, longitude: float) -> str:
    """Resolve coordinates into a human-friendly village/city/district name."""
    try:
        nom_qs = urllib.parse.urlencode(
            {
                "lat": round(latitude, 5),
                "lon": round(longitude, 5),
                "format": "json",
                "addressdetails": 1,
                "zoom": 10,
            }
        )
        nom = _http_get_json(f"{NOMINATIM_REVERSE_URL}?{nom_qs}", timeout=4.5)
        addr = nom.get("address") or {}
        parts: List[str] = []
        for key in ("village", "town", "city", "state_district", "state", "country"):
            val = (addr.get(key) or "").strip()
            if val and val not in parts:
                parts.append(val)
        if parts:
            return ", ".join(parts[:3])
    except Exception:
        pass

    try:
        bdc_qs = urllib.parse.urlencode(
            {"latitude": round(latitude, 5), "longitude": round(longitude, 5), "localityLanguage": "en"}
        )
        data = _http_get_json(f"{BIGDATACLOUD_REVERSE_URL}?{bdc_qs}", timeout=3.0)
        parts = []
        for key in ("locality", "city", "principalSubdivision"):
            val = (data.get(key) or "").strip()
            if val and val not in parts:
                parts.append(val)
        if parts:
            return ", ".join(parts[:3])
    except Exception:
        pass

    return f"GPS ({latitude:.4f}, {longitude:.4f})"


def search_locations(query: str) -> Dict:
    """Search village/city/district names via Open-Meteo Geocoding API."""
    clean = (query or "").strip()
    if not clean:
        return {"results": POPULAR_MANUAL_LOCATIONS, "source": "Quick Regional List"}

    params = urllib.parse.urlencode(
        {"name": clean, "count": 10, "language": "en", "format": "json"}
    )
    try:
        data = _http_get_json(f"{OPEN_METEO_GEOCODE_URL}?{params}", timeout=7.0)
        raw_results = data.get("results") or []
        formatted = []
        for item in raw_results:
            formatted.append(
                {
                    "name": item.get("name", ""),
                    "region": item.get("admin1") or item.get("admin2") or "",
                    "country": item.get("country") or "",
                    "latitude": item.get("latitude"),
                    "longitude": item.get("longitude"),
                }
            )
        formatted.sort(key=lambda r: 0 if r["country"] == "India" else 1)
        return {"results": formatted[:8], "source": "Open-Meteo Geocoding API"}
    except Exception as exc:
        local_matches = [
            loc
            for loc in POPULAR_MANUAL_LOCATIONS
            if clean.lower() in loc["name"].lower() or clean.lower() in loc["region"].lower()
        ]
        return {
            "results": local_matches,
            "source": "Offline Regional Fallback",
            "warning": f"Location search service unreachable: {exc}",
        }


def _series_value_interp(series: List, idx: int, frac: float, default: Optional[float] = None) -> Optional[float]:
    if not series:
        return default
    v0 = series[idx] if 0 <= idx < len(series) else None
    v1 = series[idx + 1] if 0 <= idx + 1 < len(series) else v0
    if v0 is not None and v1 is not None:
        return float(v0) * (1.0 - frac) + float(v1) * frac
    if v0 is not None:
        return float(v0)
    if v1 is not None:
        return float(v1)
    for offset in range(1, len(series)):
        for cand in (idx - offset, idx + offset):
            if 0 <= cand < len(series) and series[cand] is not None:
                return float(series[cand])
    return default


def _series_or(hourly: Dict, *candidates: str) -> List:
    for key in candidates:
        val = hourly.get(key)
        if val:
            return val
    return []


def _blend_two_series(ecmwf_s: List, icon_s: List) -> List:
    n = max(len(ecmwf_s), len(icon_s))
    out: List[Optional[float]] = []
    for i in range(n):
        ve = ecmwf_s[i] if i < len(ecmwf_s) else None
        vi = icon_s[i] if i < len(icon_s) else None
        if ve is not None and vi is not None:
            out.append(0.65 * float(ve) + 0.35 * float(vi))
        elif ve is not None:
            out.append(float(ve))
        elif vi is not None:
            out.append(float(vi))
        else:
            out.append(None)
    return out


def _calibrate_with_metar(weather: Dict, metar: Optional[Dict]) -> Dict:
    """Calibrate current readings with live nearby physical WMO/METAR ground observations."""
    if not metar:
        return weather

    curr = weather["current"]
    # Distance weight: ~0.84 at 11km, ~0.64 at 39km, ~0.22 at 98km, 0 beyond 130km
    obs_w = max(0.0, min(0.85, 0.92 - metar["nearest_km"] / 140.0))
    if obs_w <= 0.05:
        return weather

    if curr.get("temperature_c") is not None:
        blended_t = round((1.0 - obs_w) * float(curr["temperature_c"]) + obs_w * metar["temp_c"], 1)
        shift = blended_t - float(curr["temperature_c"])
        curr["temperature_c"] = blended_t
        if curr.get("apparent_temperature_c") is not None:
            curr["apparent_temperature_c"] = round(float(curr["apparent_temperature_c"]) + shift, 1)

    if metar.get("humidity") is not None and curr.get("humidity_percent") is not None:
        curr["humidity_percent"] = int(
            round((1.0 - obs_w) * float(curr["humidity_percent"]) + obs_w * metar["humidity"])
        )

    if metar.get("wind_kmh") is not None and curr.get("wind_speed_kmh") is not None:
        curr["wind_speed_kmh"] = round(
            (1.0 - obs_w) * float(curr["wind_speed_kmh"]) + obs_w * metar["wind_kmh"], 1
        )

    # Physical sky/cloud sensor directly corrects high-cloud model bias unless model sees active rain
    obs_code = metar.get("wmo_code")
    if obs_code is not None and metar["nearest_km"] <= 95.0:
        curr_code = int(curr.get("weather_code", 0) or 0)
        if float(curr.get("precipitation_mm") or 0.0) <= 0.05 or obs_code >= 51:
            if curr_code < 51 or obs_code >= 51:
                curr["weather_code"] = obs_code
                curr["condition_labels"] = get_condition_labels(obs_code)
                # Keep today's forecast day 0 consistent when today is dry & observed clear/mainly clear
                if weather.get("forecast") and weather["forecast"][0].get("precipitation_sum", 0.0) < 0.3:
                    if obs_code in (0, 1, 2):
                        weather["forecast"][0]["weather_code"] = obs_code
                        weather["forecast"][0]["condition_labels"] = get_condition_labels(obs_code)

    weather["observation_station"] = f"Live WMO METAR {metar['nearest_icao']} ({metar['nearest_km']} km)"
    return weather


def _parse_standard_forecast(
    raw: Dict, latitude: float, longitude: float, resolved_name: str, fetched_iso: str
) -> Dict:
    current = raw.get("current") or {}
    daily = raw.get("daily") or {}
    w_code = int(current.get("weather_code", 0) or 0)

    forecast_days = []
    dates = daily.get("time") or []
    t_maxs = daily.get("temperature_2m_max") or []
    t_mins = daily.get("temperature_2m_min") or []
    rain_sums = daily.get("precipitation_sum") or []
    rain_probs = daily.get("precipitation_probability_max") or []
    d_codes = daily.get("weather_code") or []

    for idx, day_str in enumerate(dates[:3]):
        dc = int(d_codes[idx]) if idx < len(d_codes) and d_codes[idx] is not None else w_code
        forecast_days.append(
            {
                "date": day_str,
                "temp_max": t_maxs[idx] if idx < len(t_maxs) else None,
                "temp_min": t_mins[idx] if idx < len(t_mins) else None,
                "precipitation_sum": rain_sums[idx] if idx < len(rain_sums) else 0.0,
                "precipitation_probability_max": rain_probs[idx] if idx < len(rain_probs) else 0,
                "weather_code": dc,
                "condition_labels": get_condition_labels(dc),
            }
        )

    return {
        "available": True,
        "location_name": resolved_name,
        "latitude": round(float(latitude), 4),
        "longitude": round(float(longitude), 4),
        "timezone": raw.get("timezone", "auto"),
        "api_source": "Open-Meteo Weather API (open-meteo.com)",
        "observation_station": "Open-Meteo Best Match Model",
        "observation_time": current.get("time", fetched_iso),
        "last_updated": fetched_iso,
        "current": {
            "temperature_c": current.get("temperature_2m"),
            "apparent_temperature_c": current.get("apparent_temperature"),
            "humidity_percent": current.get("relative_humidity_2m"),
            "rain_mm": current.get("rain", 0.0),
            "precipitation_mm": current.get("precipitation", 0.0),
            "wind_speed_kmh": current.get("wind_speed_10m"),
            "weather_code": w_code,
            "condition_labels": get_condition_labels(w_code),
        },
        "forecast": forecast_days,
    }


def _parse_ensemble_forecast(
    raw: Dict, latitude: float, longitude: float, resolved_name: str, fetched_iso: str
) -> Dict:
    hourly = raw.get("hourly") or {}
    times = hourly.get("time") or []
    if not times:
        raise WeatherAPIError("Open-Meteo ensemble returned empty hourly series.")

    utc_offset = int(raw.get("utc_offset_seconds") or 0)
    local_now = datetime.now(timezone.utc) + timedelta(seconds=utc_offset)
    target_hour = local_now.strftime("%Y-%m-%dT%H:00")
    minute_frac = local_now.minute / 60.0

    curr_idx = 0
    for i, ts in enumerate(times):
        if ts == target_hour:
            curr_idx = i
            break
        if ts <= target_hour:
            curr_idx = i

    temp_series = _blend_two_series(
        _series_or(hourly, "temperature_2m_ecmwf_ifs025_ensemble", "temperature_2m"),
        _series_or(hourly, "temperature_2m_icon_seamless_eps"),
    )
    app_series = _blend_two_series(
        _series_or(hourly, "apparent_temperature_ecmwf_ifs025_ensemble", "apparent_temperature"),
        _series_or(hourly, "apparent_temperature_icon_seamless_eps"),
    )
    rh_series = _blend_two_series(
        _series_or(hourly, "relative_humidity_2m_ecmwf_ifs025_ensemble", "relative_humidity_2m"),
        _series_or(hourly, "relative_humidity_2m_icon_seamless_eps"),
    )
    precip_series = _blend_two_series(
        _series_or(hourly, "precipitation_ecmwf_ifs025_ensemble", "precipitation"),
        _series_or(hourly, "precipitation_icon_seamless_eps"),
    )
    rain_series = _blend_two_series(
        _series_or(hourly, "rain_ecmwf_ifs025_ensemble", "rain"),
        _series_or(hourly, "rain_icon_seamless_eps"),
    )
    wind_series = _blend_two_series(
        _series_or(hourly, "wind_speed_10m_ecmwf_ifs025_ensemble", "wind_speed_10m"),
        _series_or(hourly, "wind_speed_10m_icon_seamless_eps"),
    )
    wmo_ecmwf = _series_or(hourly, "weather_code_ecmwf_ifs025_ensemble", "weather_code")
    wmo_icon = _series_or(hourly, "weather_code_icon_seamless_eps")
    low_clouds = _blend_two_series(
        _series_or(hourly, "cloud_cover_low_ecmwf_ifs025_ensemble", "cloud_cover_low"),
        _series_or(hourly, "cloud_cover_low_icon_seamless_eps"),
    )

    temp_c = round(float(_series_value_interp(temp_series, curr_idx, minute_frac, 25.0)), 1)
    app_c = round(float(_series_value_interp(app_series, curr_idx, minute_frac, temp_c)), 1)
    humidity = int(round(float(_series_value_interp(rh_series, curr_idx, minute_frac, 50.0))))
    precip = round(float(_series_value_interp(precip_series, curr_idx, 0.0, 0.0)), 1)
    rain = round(float(_series_value_interp(rain_series, curr_idx, 0.0, precip)), 1)
    wind = round(float(_series_value_interp(wind_series, curr_idx, minute_frac, 5.0)), 1)
    w_code = int(
        (wmo_ecmwf[curr_idx] if curr_idx < len(wmo_ecmwf) and wmo_ecmwf[curr_idx] is not None else None)
        or (wmo_icon[curr_idx] if curr_idx < len(wmo_icon) and wmo_icon[curr_idx] is not None else 0)
    )
    # High-level cirrus (>6km) often causes NWP weather_code=3 even under sunny skies; refine via low cloud cover.
    low_cc_now = _series_value_interp(low_clouds, curr_idx, minute_frac, None)
    if w_code in (2, 3) and precip < 0.1 and low_cc_now is not None:
        if low_cc_now < 15.0:
            w_code = 1
        elif low_cc_now < 55.0:
            w_code = 2

    day_buckets: Dict[str, List[int]] = {}
    for idx, ts in enumerate(times):
        day_buckets.setdefault(ts[:10], []).append(idx)

    precip_member_keys = [k for k in hourly.keys() if k.startswith("precipitation_member")]
    forecast_days = []
    for day_str in sorted(day_buckets.keys())[:3]:
        idxs = day_buckets[day_str]
        d_temps = [temp_series[i] for i in idxs if i < len(temp_series) and temp_series[i] is not None]
        d_precips = [float(precip_series[i]) for i in idxs if i < len(precip_series) and precip_series[i] is not None]
        precip_sum = round(sum(d_precips), 1)

        if precip_member_keys:
            rainy_members = 0
            for mkey in precip_member_keys:
                mseries = hourly[mkey]
                m_sum = sum(float(mseries[i] or 0.0) for i in idxs if i < len(mseries))
                if m_sum >= 0.2:
                    rainy_members += 1
            rain_prob = round(100 * rainy_members / len(precip_member_keys))
        else:
            rain_prob = 85 if precip_sum >= 2.0 else (35 if precip_sum > 0 else 0)

        day_codes = [
            int(wmo_ecmwf[i])
            for i in idxs
            if i < len(wmo_ecmwf) and wmo_ecmwf[i] is not None and 9 <= int(times[i][11:13]) <= 17
        ]
        if not day_codes:
            day_codes = [int(wmo_ecmwf[i]) for i in idxs if i < len(wmo_ecmwf) and wmo_ecmwf[i] is not None]

        if precip_sum >= 2.0:
            dc = max([c for c in day_codes if c >= 51] or [63])
        elif precip_sum >= 0.3 or rain_prob >= 45:
            dc = max([c for c in day_codes if c >= 51] or [61])
        else:
            dry_sorted = sorted(day_codes) if day_codes else [w_code]
            dc = dry_sorted[len(dry_sorted) // 2]
            day_low_cc = [low_clouds[i] for i in idxs if i < len(low_clouds) and low_clouds[i] is not None and 9 <= int(times[i][11:13]) <= 17]
            if dc in (2, 3) and day_low_cc:
                avg_low = sum(day_low_cc) / len(day_low_cc)
                if avg_low < 15.0:
                    dc = 1
                elif avg_low < 55.0:
                    dc = 2

        forecast_days.append(
            {
                "date": day_str,
                "temp_max": round(max(d_temps), 1) if d_temps else temp_c,
                "temp_min": round(min(d_temps), 1) if d_temps else temp_c,
                "precipitation_sum": precip_sum,
                "precipitation_probability_max": rain_prob,
                "weather_code": dc,
                "condition_labels": get_condition_labels(dc),
            }
        )

    return {
        "available": True,
        "location_name": resolved_name,
        "latitude": round(float(latitude), 4),
        "longitude": round(float(longitude), 4),
        "timezone": raw.get("timezone", "auto"),
        "api_source": "Open-Meteo Weather API (open-meteo.com)",
        "observation_station": "Open-Meteo ECMWF IFS + ICON Blend",
        "observation_time": local_now.strftime("%Y-%m-%dT%H:%M"),
        "last_updated": fetched_iso,
        "current": {
            "temperature_c": temp_c,
            "apparent_temperature_c": app_c,
            "humidity_percent": humidity,
            "rain_mm": rain,
            "precipitation_mm": precip,
            "wind_speed_kmh": wind,
            "weather_code": w_code,
            "condition_labels": get_condition_labels(w_code),
        },
        "forecast": forecast_days,
    }


def fetch_weather_by_coords(
    latitude: float, longitude: float, location_name: str = ""
) -> Dict:
    """Fetch real-time dual-model Open-Meteo weather calibrated against nearest live WMO METAR station."""
    global _FORECAST_BACKOFF_UNTIL

    lat_r = round(float(latitude), 5)
    lon_r = round(float(longitude), 5)

    forecast_qs = urllib.parse.urlencode(
        {
            "latitude": lat_r,
            "longitude": lon_r,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,rain,weather_code,wind_speed_10m"
            ),
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_sum,precipitation_probability_max"
            ),
            "timezone": "auto",
            "forecast_days": 3,
        }
    )
    forecast_url = f"{OPEN_METEO_FORECAST_URL}?{forecast_qs}"

    ensemble_qs = urllib.parse.urlencode(
        {
            "latitude": lat_r,
            "longitude": lon_r,
            "hourly": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,rain,weather_code,wind_speed_10m,cloud_cover_low"
            ),
            "models": "ecmwf_ifs025,icon_seamless",
            "timezone": "auto",
            "forecast_days": 3,
        }
    )
    ensemble_url = f"{OPEN_METEO_ENSEMBLE_URL}?{ensemble_qs}"

    raw_forecast = None
    raw_ensemble = None
    metar_obs = None

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        f_metar = pool.submit(_fetch_nearby_metar_observation, lat_r, lon_r)
        f_geo = pool.submit(reverse_geocode, lat_r, lon_r) if not (location_name or "").strip() else None

        if time.monotonic() < _FORECAST_BACKOFF_UNTIL:
            f_ens = pool.submit(_http_get_json, ensemble_url, 8.0)
            try:
                raw_ensemble = f_ens.result(timeout=8.5)
            except Exception:
                try:
                    raw_forecast = _http_get_json(forecast_url, timeout=4.5)
                    _FORECAST_BACKOFF_UNTIL = 0.0
                except Exception:
                    pass
        else:
            f_fc = pool.submit(_http_get_json, forecast_url, 3.0)
            f_ens = pool.submit(_http_get_json, ensemble_url, 8.0)
            try:
                raw_forecast = f_fc.result(timeout=2.2)
            except Exception:
                raw_forecast = None
            if not raw_forecast or ("current" not in raw_forecast and "hourly" not in raw_forecast):
                try:
                    raw_ensemble = f_ens.result(timeout=8.5)
                    _FORECAST_BACKOFF_UNTIL = time.monotonic() + 180.0
                except Exception:
                    try:
                        raw_forecast = f_fc.result(timeout=2.0)
                    except Exception:
                        pass

        try:
            metar_obs = f_metar.result(timeout=6.0)
        except Exception:
            metar_obs = None

        if f_geo is not None:
            try:
                resolved_name = f_geo.result(timeout=4.5)
            except Exception:
                resolved_name = f"GPS ({latitude:.4f}, {longitude:.4f})"
        else:
            resolved_name = location_name.strip()

    fetched_iso = datetime.now().isoformat(timespec="seconds")

    if raw_forecast and raw_forecast.get("current") and raw_forecast.get("daily"):
        parsed = _parse_standard_forecast(raw_forecast, latitude, longitude, resolved_name, fetched_iso)
    elif raw_ensemble and raw_ensemble.get("hourly"):
        parsed = _parse_ensemble_forecast(raw_ensemble, latitude, longitude, resolved_name, fetched_iso)
    elif raw_forecast and raw_forecast.get("hourly"):
        parsed = _parse_ensemble_forecast(raw_forecast, latitude, longitude, resolved_name, fetched_iso)
    else:
        raise WeatherAPIError(
            "Weather information is temporarily unavailable. Unable to reach Open-Meteo."
        )

    return _calibrate_with_metar(parsed, metar_obs)


def _build_weather_explanation(
    seed: Dict, weather_data: Dict, season: str, rain_total_3d: float
) -> Dict[str, str]:
    curr = weather_data["current"]
    temp = curr["temperature_c"]
    humidity = curr["humidity_percent"]
    cond = curr["condition_labels"]
    prof = seed["weather_profile"]

    season_names = {
        "en": {"rabi": "Rabi (cool)", "zaid": "Zaid (warm)", "kharif": "Kharif (monsoon)"}[season],
        "hi": {"rabi": "रबी (सर्द)", "zaid": "जायद (गर्म)", "kharif": "खरीफ (मानसून)"}[season],
        "gu": {"rabi": "રવી (શિયાળુ)", "zaid": "જાયદ (ઉનાળુ)", "kharif": "ખરીફ (ચોમાસુ)"}[season],
    }

    rain_note_en = (
        f"with {rain_total_3d:.1f} mm expected rain"
        if rain_total_3d >= 2
        else "with dry-to-light rain conditions"
    )
    rain_note_hi = (
        f"और आगामी {rain_total_3d:.1f} mm संभावित बारिश"
        if rain_total_3d >= 2
        else "और कम बारिश वाला मौसम"
    )
    rain_note_gu = (
        f"અને આગામી {rain_total_3d:.1f} mm વરસાદની શક્યતા"
        if rain_total_3d >= 2
        else "અને ઓછા વરસાદનું હવામાન"
    )

    return {
        "en": (
            f"Matches your current {temp}°C ({cond['en']}, {humidity}% humidity) {rain_note_en} "
            f"and the {season_names['en']} growing window ({prof['temp_min']}–{prof['temp_max']}°C ideal)."
        ),
        "hi": (
            f"आपके क्षेत्र के वर्तमान {temp}°C ({cond['hi']}, {humidity}% नमी) {rain_note_hi} "
            f"और {season_names['hi']} मौसम ({prof['temp_min']}–{prof['temp_max']}°C उपयुक्त) के अनुकूल।"
        ),
        "gu": (
            f"તમારા વિસ્તારના હાલના {temp}°C ({cond['gu']}, {humidity}% ભેજ) {rain_note_gu} "
            f"અને {season_names['gu']} સિઝન ({prof['temp_min']}–{prof['temp_max']}°C યોગ્ય) માટે અનુકૂળ."
        ),
    }


def recommend_seeds_for_weather(weather_data: Dict, limit: int = 6) -> List[Dict]:
    """Recommend verified seeds based strictly on retrieved Open-Meteo weather + seasonal suitability."""
    curr = weather_data["current"]
    temp_now = float(curr.get("temperature_c") or 24.0)
    humidity_now = float(curr.get("humidity_percent") or 50.0)
    forecast = weather_data.get("forecast") or []

    if forecast:
        avg_temps = [
            ((d.get("temp_max") or temp_now) + (d.get("temp_min") or temp_now)) / 2.0
            for d in forecast
        ]
        growing_temp = round(0.45 * temp_now + 0.55 * (sum(avg_temps) / len(avg_temps)), 1)
        rain_total_3d = sum(float(d.get("precipitation_sum") or 0.0) for d in forecast)
        max_rain_prob = max(int(d.get("precipitation_probability_max") or 0) for d in forecast)
    else:
        growing_temp = temp_now
        rain_total_3d = float(curr.get("precipitation_mm") or 0.0)
        max_rain_prob = 20 if rain_total_3d > 0 else 0

    if rain_total_3d >= 18 or max_rain_prob >= 65:
        rain_bucket = "high"
    elif rain_total_3d >= 3 or max_rain_prob >= 30:
        rain_bucket = "moderate"
    else:
        rain_bucket = "low"

    season = get_current_indian_season()
    scored: List[tuple] = []

    for seed in get_all_seeds():
        prof = seed["weather_profile"]
        score = 0

        if prof["temp_min"] <= growing_temp <= prof["temp_max"]:
            score += 45
        else:
            dist = min(abs(growing_temp - prof["temp_min"]), abs(growing_temp - prof["temp_max"]))
            if dist <= 4:
                score += 24
            elif dist <= 8:
                score += 8

        if season in prof["seasons"]:
            score += 24
            if prof["seasons"][0] == season:
                score += 4

        if prof["rain_pref"] == rain_bucket:
            score += 18
        elif (
            (prof["rain_pref"] == "moderate" and rain_bucket in ("low", "high"))
            or (prof["rain_pref"] == "low" and rain_bucket == "moderate")
        ):
            score += 9

        if prof["humidity_min"] <= humidity_now <= prof["humidity_max"]:
            score += 12
        elif abs(humidity_now - prof["humidity_min"]) <= 12 or abs(humidity_now - prof["humidity_max"]) <= 12:
            score += 5

        scored.append((score, seed))

    scored.sort(key=lambda item: (item[0], item[1]["market_demand"]), reverse=True)
    top_matches = [item for item in scored if item[0] >= 72]
    if len(top_matches) < limit:
        top_matches = scored[: max(limit, 8)]

    top_matches.sort(key=lambda item: (item[1]["market_demand"], item[0]), reverse=True)

    results = []
    for score, seed in top_matches[:limit]:
        results.append(
            {
                "id": seed["id"],
                "image": seed["image"],
                "names": seed["names"],
                "category": seed["category"],
                "price": seed["price"],
                "market_organic_price": seed["market_organic_price"],
                "pack_size": seed["pack_size"],
                "stock_qty": seed["stock_qty"],
                "availability": seed["availability"],
                "market_demand": seed["market_demand"],
                "suitable_weather": seed["weather_profile"]["conditions"],
                "explanation": _build_weather_explanation(seed, weather_data, season, rain_total_3d),
                "weather_score": min(99, score),
            }
        )
    return results
