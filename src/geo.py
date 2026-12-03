"""Harita şablonu için coğrafi veri: Natural Earth ülke sınırları (TopoJSON, assets/maps) ve basit izdüşüm.

Bilerek basit tutuldu: bölgesel haritalar için eşdikdörtgen izdüşüm (boylam, merkez enleminin kosinüsüyle
ölçeklenir). Kıta ölçeğine kadar göze doğru görünür; dünya haritası için tasarlanmadı.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache

from src import config

MAP_FILE = config.ASSETS_DIR / "maps" / "countries-50m.json"


@dataclass(frozen=True)
class Country:
    name: str
    rings: tuple[tuple[tuple[float, float], ...], ...]    # (lon, lat) halkaları; ilki dış sınır
    bbox: tuple[float, float, float, float]               # lon0, lat0, lon1, lat1


def _decode_arcs(topo: dict) -> list[list[tuple[float, float]]]:
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    out = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        out.append(pts)
    return out


def _ring(arcs: list[list[tuple[float, float]]], idx: list[int]) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in idx:
        seg = arcs[i] if i >= 0 else arcs[~i][::-1]
        pts.extend(seg if not pts else seg[1:])
    # 180. boylamı geçen halkalar (Rusya, Fiji ...) kesintisiz olsun: ardışık noktalar arasında 180°'den büyük
    # sıçrama varsa boylam ±360 kaydırılır (aksi halde ekranı boydan boya kesen şeritler çizilir)
    out: list[tuple[float, float]] = []
    for lon, lat in pts:
        if out:
            while lon - out[-1][0] > 180:
                lon -= 360
            while lon - out[-1][0] < -180:
                lon += 360
        out.append((lon, lat))
    return out


@lru_cache(maxsize=1)
def countries() -> tuple[Country, ...]:
    topo = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    arcs = _decode_arcs(topo)
    out = []
    for g in topo["objects"]["countries"]["geometries"]:
        polys = [g["arcs"]] if g["type"] == "Polygon" else g["arcs"] if g["type"] == "MultiPolygon" else []
        rings = tuple(tuple(_ring(arcs, r)) for poly in polys for r in poly)
        if not rings:
            continue
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        out.append(Country((g.get("properties") or {}).get("name", ""), rings, (min(xs), min(ys), max(xs), max(ys))))
    return tuple(out)


def _inside(lon: float, lat: float, ring: tuple[tuple[float, float], ...]) -> bool:
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def country_at(lon: float, lat: float) -> str | None:
    for c in countries():
        x0, y0, x1, y1 = c.bbox
        for shift in (0, 360, -360):
            q = lon + shift
            if x0 <= q <= x1 and y0 <= lat <= y1 and any(_inside(q, lat, r) for r in c.rings):
                return c.name
    return None


def distance_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    """İki (enlem, boylam) noktası arasındaki yaklaşık açı (derece); yalnızca 'çok yakın mı' kararı için."""
    dlon = (b[1] - a[1] + 180) % 360 - 180
    return math.hypot(b[0] - a[0], dlon * math.cos(math.radians((a[0] + b[0]) / 2)))


@dataclass(frozen=True)
class View:
    """Harita penceresi: merkez (boylam, enlem) ve görünen genişlik (derece, boylam)."""
    lon: float
    lat: float
    span: float          # 16:9 çerçevede yatay görünen boylam aralığı (kosinüsle düzeltilmiş)

    def project(self, lon: float, lat: float, w: int, h: int) -> tuple[float, float]:
        k = w / self.span
        x = (lon - self.lon) * math.cos(math.radians(self.lat)) * k + w / 2
        y = -(lat - self.lat) * k + h / 2
        return x, y

    def scaled(self, f: float) -> View:
        return View(self.lon, self.lat, self.span * f)


def fit_view(points: list[tuple[float, float]], aspect: float = 16 / 9, single_span: float = 12.0,
             min_span: float = 9.0, pad: float = 1.7) -> View:
    """Noktaların hepsini kenarlarda pay bırakarak gösteren pencere. points: (enlem, boylam)."""
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    clat = (min(lats) + max(lats)) / 2
    clon = (min(lons) + max(lons)) / 2
    if len(points) == 1:
        return View(clon, clat, single_span)
    c = math.cos(math.radians(clat))
    w = (max(lons) - min(lons)) * c
    h = (max(lats) - min(lats)) * aspect
    return View(clon, clat, max(min_span, max(w, h) * pad))
