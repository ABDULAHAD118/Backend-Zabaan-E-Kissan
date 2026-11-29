"""
GET /geo/countries                                   – All countries (code, name, flag, dial code)
GET /geo/countries/{country}/states                  – States / provinces of a country
GET /geo/countries/{country}/states/{state}/cities   – Cities of a state
"""
from fastapi import APIRouter, HTTPException, Response

from ..services import geo_service as geo

router = APIRouter(prefix="/geo", tags=["Geo"])

_CACHE = "public, max-age=86400"


@router.get("/countries", summary="All countries")
def list_countries(response: Response):
    response.headers["Cache-Control"] = _CACHE
    return {"countries": geo.countries()}


@router.get("/countries/{country}/states", summary="States of a country")
def list_states(country: str, response: Response):
    if not geo.country(country):
        raise HTTPException(status_code=404, detail="Unknown country.")
    response.headers["Cache-Control"] = _CACHE
    return {"states": geo.states(country)}


@router.get("/countries/{country}/states/{state}/cities", summary="Cities of a state")
def list_cities(country: str, state: str, response: Response):
    response.headers["Cache-Control"] = _CACHE
    return {"cities": geo.cities(country, state)}
