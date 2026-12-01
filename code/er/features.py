from __future__ import annotations

from typing import Mapping

from .geo import as_point, haversine_m
from .geo_asset import _area_equivalent
from .normalize import normalize_address, normalize_name, similarity, street_key, tokens


def _admin_point(record: Mapping[str, object]) -> tuple[float, float] | None:
    if not record.get("admin_resolved"):
        return None
    lng, lat = record.get("admin_lng"), record.get("admin_lat")
    if lng is None or lat is None:
        return None
    return (float(lng), float(lat))


def pair_features(query: Mapping[str, object], candidate: Mapping[str, object]) -> dict[str, float | int | None]:
    q_name, b_name = normalize_name(query.get("name")), normalize_name(candidate.get("name"))
    q_addr, b_addr = normalize_address(query.get("address")), normalize_address(candidate.get("address"))
    q_street, b_street = street_key(query.get("street")), street_key(candidate.get("street"))
    q_point = as_point(query) if query.get("coords_trust") else None
    b_point = as_point(candidate) if candidate.get("coords_trust") else None
    distance = haversine_m(q_point, b_point)
    q_poi = q_point
    b_poi = b_point
    # 行政中心：只在两侧都解析成功时计算，未解析保留 None（由 vector 显式编码，不静默当 0 米）。
    admin_distance = haversine_m(_admin_point(query), _admin_point(candidate))
    admin_same = int(
        bool(
            query.get("admin_unit_id")
            and candidate.get("admin_unit_id")
            and query.get("admin_unit_id") == candidate.get("admin_unit_id")
        )
    )
    return {
        "name_exact": int(bool(q_name and q_name == b_name)),
        "name_similarity": similarity(q_name, b_name),
        "address_similarity": similarity(q_addr, b_addr),
        # 行政层：区县/街道都按行政区划口径比，不按文本相似度
        "area_match": int(_area_equivalent(query.get("area"), candidate.get("area"))),
        "street_match": int(bool(q_street and b_street and q_street == b_street)),
        "coords_available": int(distance is not None),
        "coords_trust_both": int(bool(query.get("coords_trust") and candidate.get("coords_trust"))),
        "poi_distance_m": distance,
        "poi_distance_lt_100m": int(distance is not None and distance < 100),
        "poi_distance_100_300m": int(distance is not None and 100 <= distance < 300),
        "poi_distance_300_1000m": int(distance is not None and 300 <= distance < 1000),
        "poi_distance_gt_1000m": int(distance is not None and distance >= 1000),
        "poi_district_match": int(_area_equivalent(query.get("poi_district"), candidate.get("poi_district"))),
        "type_match": int(bool(query.get("type") and query.get("type") == candidate.get("type"))),
        "admin_center_distance_m": admin_distance,
        "admin_center_same": admin_same,
    }

# ---------------------------------------------------------------------------
# Unified feature encoder (single implementation for asset building and scoring)
# ---------------------------------------------------------------------------

from dataclasses import dataclass
from typing import Iterable

BASE_FEATURES = (
    "name_exact",
    "name_similarity",
    "address_similarity",
    "area_match",
    "street_match",
    "coords_available",
    "coords_trust_both",
    "poi_distance_m",
    "poi_distance_lt_100m",
    "poi_distance_100_300m",
    "poi_distance_300_1000m",
    "poi_distance_gt_1000m",
    "poi_district_match",
    "type_match",
    "admin_center_distance_m",
    "admin_center_same",
)
STRUCTURE_FEATURES = (
    "year_match",
    "floors_match",
    "manager_match",
    "builder_match",
    "owner_match",
    "status_match",
)
STRUCTURE_SOURCE_FIELDS = ("year", "floors", "manager", "builder", "owner", "status")
SCHEMA_16 = BASE_FEATURES
SCHEMA_22 = BASE_FEATURES + STRUCTURE_FEATURES

FEATURE_GROUPS: dict[str, frozenset[str]] = {
    "text": frozenset({"name_exact", "name_similarity", "address_similarity"}),
    "admin": frozenset({"area_match", "street_match"}),
    "type": frozenset({"type_match"}),
    "poi": frozenset(
        {
            "coords_available",
            "coords_trust_both",
            "poi_distance_m",
            "poi_distance_lt_100m",
            "poi_distance_100_300m",
            "poi_distance_300_1000m",
            "poi_distance_gt_1000m",
            "poi_district_match",
        }
    ),
    "admin_center": frozenset({"admin_center_distance_m", "admin_center_same"}),
    "structure": frozenset(STRUCTURE_FEATURES),
}
ALL_GROUPS = frozenset(FEATURE_GROUPS)
FIELD_GROUP = {field: group for group, fields in FEATURE_GROUPS.items() for field in fields}
MASKED_FIELDS = frozenset({"name_exact", "name_similarity"})


def _as_text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _as_float(value: object) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def normalize_groups(groups: Iterable[str] | None) -> frozenset[str]:
    if groups is None:
        return ALL_GROUPS
    resolved = frozenset(groups)
    unknown = resolved - ALL_GROUPS
    if unknown:
        raise ValueError(f"unknown feature groups: {sorted(unknown)}")
    return resolved


@dataclass(frozen=True)
class RecordView:
    """Pre-normalised record used by the vectorised scorer."""

    name: str
    name_tokens: frozenset[str]
    address: str
    address_tokens: frozenset[str]
    street: object
    area: object
    type: object
    point: tuple[float, float] | None
    trust: bool
    poi_district: object
    admin_point: tuple[float, float] | None
    admin_unit: object
    structure: tuple[str, ...]


def build_view(record: Mapping[str, object]) -> RecordView:
    name = normalize_name(record.get("name"))
    address = normalize_address(record.get("address"))
    point = as_point(record) if record.get("coords_trust") else None
    admin_point = _admin_point(record)
    return RecordView(
        name=name,
        name_tokens=frozenset(tokens(name)),
        address=address,
        address_tokens=frozenset(tokens(address)),
        street=street_key(record.get("street")),
        area=record.get("area"),
        type=record.get("type"),
        point=point,
        trust=bool(record.get("coords_trust")),
        poi_district=record.get("poi_district"),
        admin_point=admin_point,
        admin_unit=record.get("admin_unit_id"),
        structure=tuple(_as_text(record.get(field)) for field in STRUCTURE_SOURCE_FIELDS),
    )


def _jaccard(left: str, left_tokens: frozenset[str], right: str, right_tokens: frozenset[str]) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / (len(left_tokens | right_tokens) or 1)


def _raw_pair_values(query: RecordView, candidate: RecordView) -> dict[str, object]:
    distance = haversine_m(query.point, candidate.point)
    admin_distance = haversine_m(query.admin_point, candidate.admin_point)
    values: dict[str, object] = {
        "name_exact": int(bool(query.name and query.name == candidate.name)),
        "name_similarity": _jaccard(query.name, query.name_tokens, candidate.name, candidate.name_tokens),
        "address_similarity": _jaccard(
            query.address, query.address_tokens, candidate.address, candidate.address_tokens
        ),
        "area_match": int(_area_equivalent(query.area, candidate.area)),
        "street_match": int(bool(query.street and candidate.street and query.street == candidate.street)),
        "coords_available": int(distance is not None),
        "coords_trust_both": int(bool(query.trust and candidate.trust)),
        "poi_distance_m": distance,
        "poi_distance_lt_100m": int(distance is not None and distance < 100),
        "poi_distance_100_300m": int(distance is not None and 100 <= distance < 300),
        "poi_distance_300_1000m": int(distance is not None and 300 <= distance < 1000),
        "poi_distance_gt_1000m": int(distance is not None and distance >= 1000),
        "poi_district_match": int(_area_equivalent(query.poi_district, candidate.poi_district)),
        "type_match": int(bool(query.type and query.type == candidate.type)),
        "admin_center_distance_m": admin_distance,
        "admin_center_same": int(bool(query.admin_unit and candidate.admin_unit and query.admin_unit == candidate.admin_unit)),
    }
    for index, field in enumerate(STRUCTURE_FEATURES):
        values[field] = int(bool(query.structure[index] and query.structure[index] == candidate.structure[index]))
    return values


def encode_row(
    row: Mapping[str, object],
    *,
    schema: Iterable[str] = SCHEMA_16,
    groups: Iterable[str] | None = None,
    masked: bool = False,
) -> list[float]:
    """Encode one pair-feature row (CSV or raw dict) with feature-group switches."""
    enabled = normalize_groups(groups)
    values: list[float] = []
    for field in schema:
        group = FIELD_GROUP.get(field)
        if group is None:
            raise KeyError(f"feature {field!r} is not part of any feature group")
        if group not in enabled or (masked and field in MASKED_FIELDS):
            values.append(0.0)
            continue
        value = _as_float(row.get(field))
        if field == "admin_center_distance_m":
            value = -1.0 if value < 0 else min(value / 2000.0, 10.0)
        elif field == "poi_distance_m":
            value = min(value / 2000.0, 10.0) if value else 0.0
        values.append(value)
    return values


def encode_pair(
    query: Mapping[str, object] | RecordView,
    candidate: Mapping[str, object] | RecordView,
    *,
    schema: Iterable[str] = SCHEMA_16,
    groups: Iterable[str] | None = None,
    masked: bool = False,
) -> list[float]:
    """Encode a record pair. With ``groups=None`` this is the full feature set."""
    q = query if isinstance(query, RecordView) else build_view(query)
    c = candidate if isinstance(candidate, RecordView) else build_view(candidate)
    raw = _raw_pair_values(q, c)
    if raw["poi_distance_m"] is None:
        raw["poi_distance_m"] = 0.0
    if raw["admin_center_distance_m"] is None:
        raw["admin_center_distance_m"] = -1.0
    return encode_row(raw, schema=schema, groups=groups, masked=masked)
