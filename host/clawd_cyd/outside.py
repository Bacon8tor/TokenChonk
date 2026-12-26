"""Things fetched from elsewhere: weather (Open-Meteo) and Home Assistant. Both are off until set up."""
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
CLEAR, CLOUDY, FOG, RAIN, SNOW, THUNDER = range(6)


class OutsideError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None  # never carry the Home Assistant token to another address


def _json(req, timeout=8):
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            return json.loads(r.read(8 << 20) or b"null")
    except urllib.error.HTTPError as e:
        raise OutsideError("the access token was refused" if e.code == 401 else f"error {e.code}") from None
    except (OSError, ValueError) as e:
        why = getattr(e, "reason", e)
        raise OutsideError("nothing answers at that address" if isinstance(why, ConnectionRefusedError) else
                           "that address was not found" if isinstance(why, socket.gaierror) else
                           "no answer in time" if isinstance(why, TimeoutError) else str(why)) from None


# ---- weather ----------------------------------------------------------------
def find_place(name: str) -> dict:
    """Coordinates are rounded to about 10 km, so later requests stay vague."""
    q = urllib.parse.urlencode({"name": name, "count": 1})
    hits = (_json(f"https://geocoding-api.open-meteo.com/v1/search?{q}") or {}).get("results")
    if not hits:
        raise OutsideError(f"no place called {name!r}")
    p = hits[0]
    return {"name": ", ".join(dict.fromkeys(x for x in (p["name"], p.get("admin1"), p.get("country")) if x)),
            "lat": round(p["latitude"], 1), "lon": round(p["longitude"], 1),
            "unit": "f" if p.get("country_code") == "US" else "c"}


def sky(code: int) -> int:
    if code >= 95:
        return THUNDER
    if 71 <= code <= 77 or code in (85, 86):
        return SNOW
    if 51 <= code <= 82:
        return RAIN
    return FOG if code in (45, 48) else CLOUDY if code == 3 else CLEAR


def weather(place: dict) -> tuple[int, str]:
    f = place.get("unit") == "f"
    q = urllib.parse.urlencode({"latitude": place["lat"], "longitude": place["lon"], "current": "temperature_2m,weather_code",
                                "temperature_unit": "fahrenheit" if f else "celsius"})
    try:
        cur = _json(f"https://api.open-meteo.com/v1/forecast?{q}")["current"]
        return sky(int(cur["weather_code"])), f"{round(cur['temperature_2m'])}{'F' if f else 'C'}"
    except (KeyError, TypeError, ValueError):
        raise OutsideError("unexpected weather reply") from None


# ---- Home Assistant ---------------------------------------------------------
def ha(url: str, token: str, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    return _json(urllib.request.Request(url.rstrip("/") + "/api/" + path, data,
                                        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}))


def ha_toggle(cfg: dict, i: int):
    ha(cfg["ha_url"], cfg["ha_token"], "services/homeassistant/toggle", {"entity_id": cfg["ha_buttons"][i]["id"]})


def ha_flash(cfg: dict):
    ha(cfg["ha_url"], cfg["ha_token"], "services/light/turn_on", {"entity_id": cfg["ha_alert"], "flash": "short"})


def ha_names(url: str, token: str) -> dict[str, str]:
    kinds = ("light", "switch", "fan", "scene", "script", "input_boolean")
    return {s["entity_id"]: (s.get("attributes") or {}).get("friendly_name") or s["entity_id"]
            for s in ha(url, token, "states") if s["entity_id"].split(".")[0] in kinds}
