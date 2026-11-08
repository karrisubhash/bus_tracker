"""Small, dependency-free geo helpers (replaces geopy)."""

import math

EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points in metres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def _valid_lat_lon(lat, lon):
    return (
        isinstance(lat, (int, float))
        and isinstance(lon, (int, float))
        and not isinstance(lat, bool)
        and not isinstance(lon, bool)
        and math.isfinite(lat)
        and math.isfinite(lon)
        and -90 <= lat <= 90
        and -180 <= lon <= 180
    )


def normalize_path(path):
    """Normalise a route path to ``[[lat, lon], ...]``.

    Accepts ``[[lat, lon], ...]`` or ``[{"lat": .., "lon"|"lng": ..}, ...]``
    (the two shapes older versions of this project stored). Raises
    ``ValueError`` with a human readable message on bad input.
    """
    if path in (None, ""):
        return []
    if not isinstance(path, list):
        raise ValueError("Path must be a list of [lat, lon] points.")
    points = []
    for i, point in enumerate(path, start=1):
        if isinstance(point, dict):
            lat = point.get("lat")
            lon = point.get("lon", point.get("lng"))
        elif isinstance(point, (list, tuple)) and len(point) >= 2:
            lat, lon = point[0], point[1]
        else:
            raise ValueError(f"Point #{i} must be [lat, lon] or {{'lat':..,'lon':..}}.")
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            raise ValueError(f"Point #{i} has a non-numeric coordinate.") from None
        if not _valid_lat_lon(lat, lon):
            raise ValueError(f"Point #{i} is outside valid latitude/longitude ranges.")
        points.append([round(lat, 6), round(lon, 6)])
    return points


def simplify_track(points, min_distance_m=15.0):
    """Drop points closer than ``min_distance_m`` to the previous kept point.

    ``points`` is an iterable of ``(lat, lon)``. The last point is always kept.
    """
    kept = []
    last = None
    pts = list(points)
    for lat, lon in pts:
        if last is None or haversine_m(last[0], last[1], lat, lon) >= min_distance_m:
            kept.append([round(lat, 6), round(lon, 6)])
            last = (lat, lon)
    if pts and kept and kept[-1] != [round(pts[-1][0], 6), round(pts[-1][1], 6)]:
        kept.append([round(pts[-1][0], 6), round(pts[-1][1], 6)])
    return kept
