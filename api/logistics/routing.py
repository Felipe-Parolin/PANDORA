"""Rotas viárias consultadas no provedor OSRM configurado para o servidor."""

import hashlib
import json
import math
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache


_public_lock = threading.Lock()
_last_public_call = 0.0
_MAX_GEOMETRY_BYTES = 4 * 1024 * 1024


def _route_provider(points, *, geometry):
    base = settings.FREIGHT_ROUTING_URL.rstrip("/")
    if not base:
        return None
    coordinates = ";".join(f"{lng:.7f},{lat:.7f}" for lat, lng in points)
    overview = "full&geometries=geojson" if geometry else "false"
    radiuses = ";".join(["500"] * len(points))
    url = f"{base}/route/v1/driving/{coordinates}?overview={overview}&steps=false&alternatives=false&radiuses={radiuses}"
    key = "pandora:road-route:" + hashlib.sha256(url.encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached or None

    try:
        _wait_for_public_provider(base)
        request = Request(url, headers={"User-Agent": "PANDORA/1.0 (equipment-rental routing)", "Accept": "application/json"})
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read(_MAX_GEOMETRY_BYTES if geometry else 65536))
        route = _validate_route(data, len(points))
        if geometry:
            result = {"coordinates": [
                [lat, lng] for lng, lat in route["geometry"]["coordinates"]
                if valid_coordinates(lat, lng)
            ]}
        else:
            result = {"distance_m": float(route["distance"]), "duration_seconds": float(route["duration"])}
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        cache.set(key, {}, 30)
        return None

    cache.set(key, result, 24 * 60 * 60)
    return result


def _wait_for_public_provider(base):
    global _last_public_call
    if urlsplit(base).hostname not in {"router.project-osrm.org", "routing.openstreetmap.de"}:
        return
    with _public_lock:
        delay = 1.1 - (time.monotonic() - _last_public_call)
        if delay > 0:
            time.sleep(delay)
        _last_public_call = time.monotonic()


def _validate_route(data, point_count):
    if data.get("code") != "Ok":
        raise ValueError("Rota indisponível")
    waypoints = data["waypoints"]
    if len(waypoints) != point_count or any(not 0 <= float(point["distance"]) <= 500 for point in waypoints):
        raise ValueError("Ponto distante da malha viária")
    route = data["routes"][0]
    if any(not math.isfinite(float(route[key])) or float(route[key]) < 0 for key in ("distance", "duration")):
        raise ValueError("Distância ou duração inválida")
    return route


def valid_coordinates(lat, lng):
    return -90 <= lat <= 90 and -180 <= lng <= 180


def road_route(origin, destination):
    """Retorna distância em metros e duração em segundos para dois pontos."""
    return _route_provider((origin, destination), geometry=False)


def road_geometry(points):
    result = _route_provider(points, geometry=True)
    return result["coordinates"] if result else []
