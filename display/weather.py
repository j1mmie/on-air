import os

# Open-Meteo: free, no API key, no account. "timezone=auto" makes it hand back
# the location's UTC offset too, which is what keeps the clock honest about DST.
_FORECAST = "https://api.open-meteo.com/v1/forecast"
_GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
_ZIP = "https://api.zippopotam.us"

# When the wind icon takes over from sun, moon or cloud. The NWS calls 20-30
# mph sustained "windy"; gusts of 35 are a gusty day even when the average is
# lower. Rain still wins: it is the one you would dress for.
WINDY_MPH = 20
WINDY_GUST_MPH = 35

_TIMEOUT = 10
_SAFE = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~"


class Weather:
    """Current temperature in Fahrenheit, plus the location's UTC offset.

    Location comes from settings.toml, in whichever form is handy:
        LATITUDE / LONGITUDE  - most precise, no lookup needed
        LOCATION = "78701"    - US ZIP
        LOCATION = "Austin"   - city name, optionally "Austin, Texas"
    """

    def __init__(self, session, zip_country="us"):
        self._session = session
        self._zip_country = str(zip_country or "us").lower()
        self._lat = None
        self._lon = None
        self._place = None
        self.temp_f = None
        self.icon = None  # 'sun', 'moon', 'cloud', 'rain', 'wind', or None if unknown
        self.utc_offset_hours = None

    @property
    def configured(self) -> bool:
        if self._lat is not None:
            return True
        return bool(_setting("LOCATION") or (_setting("LATITUDE") and _setting("LONGITUDE")))

    @property
    def place(self):
        return self._place

    def update(self) -> bool:
        """Fetch the current temperature. Returns True if self.temp_f is fresh."""
        try:
            if not self._resolve():
                return False
            url = (
                f"{_FORECAST}?latitude={self._lat}&longitude={self._lon}"
                "&current=temperature_2m,weather_code,is_day,wind_speed_10m,wind_gusts_10m"
                "&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=auto"
            )
            data = self._get_json(url)
            current = data["current"]
            self.temp_f = float(current["temperature_2m"])
            wind = current.get("wind_speed_10m")
            gusts = current.get("wind_gusts_10m")
            self.icon = _icon(current.get("weather_code"), current.get("is_day"), wind, gusts)
            offset = data.get("utc_offset_seconds")
            if offset is not None:
                self.utc_offset_hours = float(offset) / 3600.0
            print(f"WEATHER: {self.temp_f:.0f}F, {self.icon}, wind {wind} gusting {gusts} mph"
                  f" at {self._place}, UTC offset {self.utc_offset_hours}")
            return True
        except Exception as e:
            print(f"Weather error: {e}")
            return False

    def _resolve(self) -> bool:
        """Work out lat/lon once, from whatever settings.toml gave us."""
        if self._lat is not None and self._lon is not None:
            return True

        lat, lon = _setting("LATITUDE"), _setting("LONGITUDE")
        if lat and lon:
            self._lat, self._lon = float(lat), float(lon)
            self._place = f"{self._lat:.4f},{self._lon:.4f}"
            return True

        location = _setting("LOCATION")
        if not location:
            print("Weather: set LOCATION or LATITUDE/LONGITUDE in settings.toml")
            return False

        if _is_zip(location):
            return self._resolve_zip(location)
        return self._resolve_city(location)

    def _resolve_zip(self, code) -> bool:
        data = self._get_json(f"{_ZIP}/{self._zip_country}/{_quote(code)}")
        place = data["places"][0]
        self._lat = float(place["latitude"])
        self._lon = float(place["longitude"])
        self._place = f"{place.get('place name', code)}, {place.get('state abbreviation') or place.get('state', '')}".strip(", ")
        return True

    def _resolve_city(self, location) -> bool:
        parts = location.split(",")
        name = parts[0].strip()
        region = parts[1].strip() if len(parts) > 1 else ""
        data = self._get_json(
            f"{_GEOCODE}?name={_quote(name)}&count=5&format=json&language=en"
        )
        results = data.get("results") or []
        if not results:
            print(f"Weather: no match for '{location}'")
            return False
        hit = _best_match(results, region)
        self._lat = float(hit["latitude"])
        self._lon = float(hit["longitude"])
        self._place = ", ".join(
            p for p in (hit.get("name"), hit.get("admin1"), hit.get("country_code")) if p
        )
        return True

    def _get_json(self, url):
        with self._session.get(url, timeout=_TIMEOUT) as response:
            return response.json()


def _icon(code, is_day, wind_mph=None, gust_mph=None):
    """Open-Meteo's current conditions as one of the display's icons.

    WMO codes 51-67 are drizzle and rain, freezing included; 80-82 showers;
    95-99 thunderstorms. Those show rain whatever the wind. Otherwise a windy
    reading shows the wind, then 0-1 (clear or mainly clear) the sun or moon,
    and everything else - partly cloudy, overcast, fog, snow - the cloud.
    """
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    if code is not None and (51 <= code <= 67 or 80 <= code <= 82 or code >= 95):
        return "rain"
    if _at_least(wind_mph, WINDY_MPH) or _at_least(gust_mph, WINDY_GUST_MPH):
        return "wind"
    if code is None:
        return None
    if code <= 1:
        return "moon" if is_day == 0 else "sun"
    return "cloud"


def _at_least(value, limit) -> bool:
    try:
        return float(value) >= limit
    except (TypeError, ValueError):
        return False


def _best_match(results, region):
    """Prefer a result whose state/country looks like the region the user typed."""
    if region:
        wanted = region.lower()
        for hit in results:
            for field in ("admin1", "country", "country_code"):
                value = str(hit.get(field) or "").lower()
                if value and (value.startswith(wanted) or wanted.startswith(value)):
                    return hit
    return results[0]


def _is_zip(value) -> bool:
    value = str(value).strip()
    return len(value) == 5 and all(ch in "0123456789" for ch in value)


def _quote(text) -> str:
    out = ""
    for char in str(text):
        if char in _SAFE:
            out += char
        else:
            for byte in char.encode():
                out += "%%%02X" % byte
    return out


def _setting(name):
    value = os.getenv(name)
    if value is None:
        return None
    value = str(value).strip()
    return value or None
