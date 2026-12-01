"""Shared record enrichment for A and B.

Both task adapters attach POI coordinates and an administrative centre to raw
records. The surrounding parsing differs (SQL/CSV vs xlsx), but the enrichment
itself is identical and lives here so the two adapters cannot drift apart.
"""
from __future__ import annotations

from typing import Mapping, MutableMapping


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def apply_poi_asset(
    record: MutableMapping[str, object],
    asset: Mapping[str, object] | None,
    *,
    street_fallback: bool,
    missing_fields: Mapping[str, object] | None = None,
) -> bool:
    """Attach POI fields to ``record``; return whether a POI asset was found.

    ``street_fallback=True`` copies every asset column and fills an empty street
    from the regeo township (task A). ``False`` only copies the five fields the
    B adapter exposes (lng/lat/trust/district/level).
    """
    if asset is None:
        if missing_fields:
            record.update(dict(missing_fields))
        else:
            record.update({"lng": None, "lat": None, "coords_trust": False, "poi_district": "", "poi_level": ""})
        return False
    if street_fallback:
        record.update({key: value for key, value in asset.items() if key != "raw"})
        if not _text(record.get("street")) and asset.get("township"):
            record["street"] = asset["township"]
        return True
    try:
        record["lng"] = float(asset["经度"]) if _text(asset.get("经度")) else None
        record["lat"] = float(asset["纬度"]) if _text(asset.get("纬度")) else None
    except (KeyError, TypeError, ValueError):
        record["lng"] = record["lat"] = None
    record["coords_trust"] = _text(asset.get("可信")) == "True"
    record["poi_district"] = _text(asset.get("高德区县"))
    record["poi_level"] = _text(asset.get("level"))
    return True


def apply_admin_resolution(
    record: MutableMapping[str, object],
    admin: Mapping[str, object],
    *,
    include_meta: bool,
) -> None:
    """Write the resolved administrative-centre fields onto ``record``."""
    center = admin.get("center")
    record["admin_lng"] = center[0] if center else None
    record["admin_lat"] = center[1] if center else None
    record["admin_unit_id"] = admin.get("unit_id")
    record["admin_resolved"] = bool(center)
    if include_meta:
        record["admin_resolution_method"] = admin.get("method")
        record["admin_resolution_ambiguous"] = bool(admin.get("ambiguous"))
