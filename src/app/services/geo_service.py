"""
Countries, states and cities for sign-up / profile dropdowns.

Data: data/geo.json.gz, built from the countries-states-cities database
(github.com/dr5hn/countries-states-cities-database, ODbL-1.0).
Shape: {"countries": [[iso2, name, flag, dial_code]], "states": {iso2: [[code, name]]},
        "cities": {"<iso2>-<state code>": [name, ...]}}
"""
import gzip
import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

_DATA = Path(__file__).resolve().parent.parent / "data" / "geo.json.gz"


@lru_cache(maxsize=1)
def _geo() -> dict:
    with gzip.open(_DATA, "rt", encoding="utf-8") as f:
        return json.load(f)


def countries() -> list:
    return [{"code": c, "name": n, "flag": f, "dial": d} for c, n, f, d in _geo()["countries"]]


def country(code: str) -> Optional[dict]:
    return next((c for c in countries() if c["code"] == code.upper()), None)


def states(country_code: str) -> list:
    return [{"code": c, "name": n} for c, n in _geo()["states"].get(country_code.upper(), [])]


def cities(country_code: str, state_code: str) -> list:
    return _geo()["cities"].get(f"{country_code.upper()}-{state_code}", [])


def resolve_location(country_code: str, state_code: str, city: str) -> dict:
    """Check a country/state/city pick against the lists the app offered. Raises ValueError."""
    c = country(country_code or "")
    if not c:
        raise ValueError("Choose your country.")
    state_list = states(c["code"])
    state = next((s for s in state_list if s["code"] == state_code), None)
    if state_list and not state:
        raise ValueError("Choose your state / province.")
    city_list = cities(c["code"], state["code"]) if state else []
    if city_list and city not in city_list:
        raise ValueError("Choose your city.")
    return {"country_code": c["code"], "country": c["name"],
            "state_code": state["code"] if state else "", "state": state["name"] if state else "",
            "city": (city or "").strip()}
