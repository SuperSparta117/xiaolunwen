# -*- coding: utf-8 -*-
"""任务 B 的数据适配层：合并表 -> 统一记录视图 + gold + split + 成对特征资产。

尽量复用任务 A 的约定：
- 统一记录视图字段与 A 相同（id/name/address/area/street/type/lng/lat/coords_trust/poi_district/admin_*）；
- B 没有独立的小区名，``name`` 取房屋地址，``address`` 留空（与 A 查询侧 address 恒空一致），
  因此 16 维特征里的 address_similarity 恒 0，与 A 的结构一致；
- 成对特征直接调用 ``er.features.pair_features``，不另写一套；
- split 仍按 gold 图连通分量，额外把同址记录并进同一分量，防止同址跨 split 泄漏。
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "数据"
CODE = ROOT / "code"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

import er.geo_asset as ga  # noqa: E402
from er.features import pair_features  # noqa: E402
from er.geo import as_point, haversine_m  # noqa: E402
from er.normalize import normalize_address, normalize_name, similarity, street_key, tokens  # noqa: E402
from er.split import UnionFind, _allocate_components  # noqa: E402
from er.training_data import FEATURE_FIELDS  # noqa: E402

B_WORKBOOK = DATA / "B_mission_房屋数据合并表格_修复ID.xlsx"
B_POI = DATA / "任务B外源数据" / "asset1_poi_coord.csv"
B_ASSET2 = DATA / "任务B外源数据" / "asset2_admin_geo.csv"
A_ASSET2 = DATA / "任务A外源数据" / "asset2_admin_geo.csv"
ASSET_DIR = CODE / "b_assets_v1"
RECORD_CACHE = ASSET_DIR / "b_records.tsv"
RECORD_META = ASSET_DIR / "b_records.meta.json"

# 资产二的区县/行政区划名（B 的街道字段常混门牌，需要最长前缀归一）
ga.ADMIN_PATH = B_ASSET2
ga.reset_admin_center_cache()

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
COL_RE = re.compile(r"^([A-Z]+)")
NEEDED = {
    "A", "C", "K", "T", "AU", "ED", "EF", "EG", "EH", "EO",
    "EI", "EJ", "EK", "EL", "ER", "EC",
    "M", "O", "Q", "R", "BC", "DF",
}
WS_RE = re.compile(r"\s+")

B_FEATURE_FIELDS = FEATURE_FIELDS + [
    "year_match", "floors_match", "manager_match", "builder_match", "owner_match", "status_match",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _cell(cell) -> str:
    if cell.get("t") == "inlineStr":
        inline = cell.find(NS + "is")
        return "".join(node.text or "" for node in inline.iter(NS + "t")) if inline is not None else ""
    value = cell.find(NS + "v")
    return (value.text or "") if value is not None else ""


def read_workbook(cache_dir: Path = ASSET_DIR) -> list[dict[str, str]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = sha256(B_WORKBOOK)
    if RECORD_CACHE.exists() and RECORD_META.exists():
        meta = json.loads(RECORD_META.read_text(encoding="utf-8"))
        if meta.get("sha256") == digest and meta.get("columns") == sorted(NEEDED):
            with RECORD_CACHE.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle, delimiter="\t"))
            print(f"[b_data] cache hit rows={len(rows)}", flush=True)
            return rows

    rows: list[dict[str, str]] = []
    with zipfile.ZipFile(B_WORKBOOK) as archive:
        with archive.open("xl/worksheets/sheet1.xml") as handle:
            index = 0
            for _event, element in ET.iterparse(handle, events=("end",)):
                if element.tag != NS + "row":
                    continue
                index += 1
                if index == 1:
                    element.clear()
                    continue
                record: dict[str, str] = {}
                for cell in element.findall(NS + "c"):
                    match = COL_RE.match(cell.get("r") or "")
                    if match and match.group(1) in NEEDED:
                        record[match.group(1)] = _cell(cell)
                rows.append({
                    "excel_row": str(index),
                    "coll_id": record.get("ED", ""),
                    "coll_area": record.get("EF", ""),
                    "coll_street": record.get("EG", ""),
                    "coll_addr": record.get("EH", ""),
                    "coll_use": record.get("EO", ""),
                    "coll_year": record.get("EL", ""),
                    "coll_floors": record.get("EK", ""),
                    "coll_manager": record.get("EJ", ""),
                    "coll_builder": record.get("EI", ""),
                    "coll_owner": record.get("ER", ""),
                    "coll_status": record.get("EC", ""),
                    "auge_id": record.get("C", ""),
                    "auge_area": record.get("A", ""),
                    "auge_street": record.get("AU", ""),
                    "auge_addr": record.get("K", ""),
                    "auge_use": record.get("T", ""),
                    "auge_year": record.get("R", ""),
                    "auge_floors": record.get("Q", ""),
                    "auge_manager": record.get("O", ""),
                    "auge_builder": record.get("M", ""),
                    "auge_owner": record.get("BC", ""),
                    "auge_status": record.get("DF", ""),
                })
                element.clear()
                if index % 5000 == 0:
                    print(f"[b_data] read rows={index}", flush=True)

    with RECORD_CACHE.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    RECORD_META.write_text(
        json.dumps({"sha256": digest, "rows": len(rows), "columns": sorted(NEEDED)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[b_data] parsed rows={len(rows)}", flush=True)
    return rows


def load_poi() -> dict[tuple[str, str], dict[str, str]]:
    indexed: dict[tuple[str, str], dict[str, str]] = {}
    with B_POI.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            indexed[(_text(row.get("表")), _text(row.get("记录ID")))] = row
    return indexed


def _canonical_admin(area: str, street: str, cache: dict[tuple[str, str], tuple[str, dict]]) -> tuple[str, dict]:
    key = (area, street)
    if key in cache:
        return cache[key]
    result = ga.resolve_admin_center(area, street)
    if result.get("center"):
        cache[key] = (street, result)
        return cache[key]
    # 街道字段混了门牌/社区：从长到短取最长可解析前缀
    for end in range(len(street) - 1, 1, -1):
        prefix = street[:end]
        result = ga.resolve_admin_center(area, prefix)
        if result.get("center"):
            cache[key] = (prefix, result)
            return cache[key]
    cache[key] = (street, result)
    return cache[key]


def build_records(rows: list[dict[str, str]]) -> tuple[dict[str, dict], list[dict], dict[str, str], dict[str, object]]:
    """返回 queries(id->记录)、candidates(list)、gold(qid->cid)、统计。"""
    poi = load_poi()
    admin_cache: dict[tuple[str, str], tuple[str, dict]] = {}
    seen_coll: Counter[str] = Counter()
    queries: dict[str, dict] = {}
    candidates: list[dict] = []
    gold: dict[str, str] = {}
    missing_poi = 0

    def enrich(record: dict, table: str, record_id: str) -> dict:
        nonlocal missing_poi
        asset = poi.get((table, record_id))
        if asset is None:
            missing_poi += 1
            record.update({"lng": None, "lat": None, "coords_trust": False, "poi_district": "", "poi_level": ""})
        else:
            try:
                record["lng"] = float(asset["经度"]) if _text(asset.get("经度")) else None
                record["lat"] = float(asset["纬度"]) if _text(asset.get("纬度")) else None
            except (TypeError, ValueError):
                record["lng"] = record["lat"] = None
            record["coords_trust"] = _text(asset.get("可信")) == "True"
            record["poi_district"] = _text(asset.get("高德区县"))
            record["poi_level"] = _text(asset.get("level"))
        area, street = _text(record.get("area")), _text(record.get("street"))
        canonical, admin = _canonical_admin(area, street, admin_cache)
        record["street"] = canonical or street
        record["raw_street"] = street
        center = admin.get("center")
        record["admin_lng"] = center[0] if center else None
        record["admin_lat"] = center[1] if center else None
        record["admin_unit_id"] = admin.get("unit_id")
        record["admin_resolved"] = bool(center)
        return record

    for row in rows:
        coll_id = _text(row["coll_id"])
        seen_coll[coll_id] += 1
        coll_uid = coll_id if seen_coll[coll_id] == 1 else f"{coll_id}#{seen_coll[coll_id]}"
        query = enrich({
            "id": coll_uid, "name": _text(row["coll_addr"]), "address": "",
            "area": _text(row["coll_area"]), "street": _text(row["coll_street"]),
            "type": _text(row["coll_use"]), "excel_row": row["excel_row"], "side": "征收处",
            "year": _text(row["coll_year"]), "floors": _text(row["coll_floors"]),
            "manager": _text(row["coll_manager"]), "builder": _text(row["coll_builder"]),
            "owner": _text(row["coll_owner"]), "status": _text(row["coll_status"]),
        }, "征收处", coll_uid)
        candidate = enrich({
            "id": _text(row["auge_id"]), "name": _text(row["auge_addr"]), "address": "",
            "area": _text(row["auge_area"]), "street": _text(row["auge_street"]),
            "type": _text(row["auge_use"]), "excel_row": row["excel_row"], "side": "奥格",
            "year": _text(row["auge_year"]), "floors": _text(row["auge_floors"]),
            "manager": _text(row["auge_manager"]), "builder": _text(row["auge_builder"]),
            "owner": _text(row["auge_owner"]), "status": _text(row["auge_status"]),
        }, "奥格", _text(row["auge_id"]))
        queries[coll_uid] = query
        candidates.append(candidate)
        gold[coll_uid] = candidate["id"]

    stats = {
        "rows_workbook": len(rows),
        "queries": len(queries),
        "candidates": len(candidates),
        "gold_pairs": len(gold),
        "missing_poi": missing_poi,
        "area_combos": len({(q["area"], q["street"]) for q in queries.values()}),
    }
    return queries, candidates, gold, stats


def build_split(queries: dict[str, dict], candidates: list[dict], gold: dict[str, str], output_dir: Path, seed: int = 13) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    uf = UnionFind()
    for query_id in queries:
        uf.add(f"q:{query_id}")
    for candidate in candidates:
        uf.add(f"c:{candidate['id']}")
    for query_id, candidate_id in gold.items():
        uf.union(f"q:{query_id}", f"c:{candidate_id}")
        uf.union(f"q:{query_id}", f"a:{queries[query_id]['name']}")

    component_nodes: dict[str, set[str]] = defaultdict(set)
    for node in uf.parent:
        component_nodes[uf.find(node)].add(node)
    component_ids = {root: f"component-{index:06d}" for index, root in enumerate(sorted(component_nodes), start=1)}
    query_component = {node[2:]: component_ids[uf.find(node)] for node in uf.parent if node.startswith("q:")}
    candidate_component = {node[2:]: component_ids[uf.find(node)] for node in uf.parent if node.startswith("c:")}
    assignment = _allocate_components(list(component_ids.values()), seed, (0.7, 0.15, 0.15))
    query_splits = {query_id: assignment[component] for query_id, component in query_component.items()}
    candidate_splits = {candidate_id: assignment[component] for candidate_id, component in candidate_component.items()}

    manifest = {
        "task_id": "B", "split_version": "b-split-v1", "seed": seed,
        "ratios": {"train": 0.7, "validation": 0.15, "test": 0.15},
        "counts": {
            "components": len(component_ids),
            "queries": len(query_splits),
            "candidates": len(candidate_splits),
            "query_counts": dict(Counter(query_splits.values())),
            "candidate_counts": dict(Counter(candidate_splits.values())),
        },
        "query_splits": query_splits,
        "candidate_splits": candidate_splits,
        "leakage_policy": {
            "split_unit": "gold_row + same-address cluster",
            "same_address_records_share_component": True,
            "note": "同址记录（393 组）整簇切，防止同址跨 split 泄漏",
        },
    }
    (output_dir / "split_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _distance(query: dict, candidate: dict) -> float | None:
    if not query.get("coords_trust") or not candidate.get("coords_trust"):
        return None
    return haversine_m(as_point(query), as_point(candidate))


def _structure_features(query: dict, candidate: dict) -> dict[str, int]:
    def match(field: str) -> int:
        left, right = _text(query.get(field)), _text(candidate.get(field))
        return int(bool(left and right and left == right))

    return {
        "year_match": match("year"),
        "floors_match": match("floors"),
        "manager_match": match("manager"),
        "builder_match": match("builder"),
        "owner_match": match("owner"),
        "status_match": match("status"),
    }


def build_pairs(queries: dict[str, dict], candidates: list[dict], gold: dict[str, str],
                split: dict[str, object], output_dir: Path, negative_ratio: int = 3) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    query_splits = split["query_splits"]
    candidate_splits = split["candidate_splits"]
    candidate_by_id = {candidate["id"]: candidate for candidate in candidates}
    block_by_area: dict[str, list[dict]] = defaultdict(list)
    for candidate in candidates:
        block_by_area[candidate["area"]].append(candidate)

    # 预计算名称归一/token/坐标，避免在 19M 次候选排序里重复做正则
    query_pre: dict[str, tuple[str, set[str], tuple[float, float] | None]] = {}
    for query_id, query in queries.items():
        name = normalize_name(query.get("name"))
        point = as_point(query) if query.get("coords_trust") else None
        query_pre[query_id] = (name, tokens(name), point)
    candidate_pre: dict[str, tuple[str, set[str], tuple[float, float] | None]] = {}
    for candidate in candidates:
        name = normalize_name(candidate.get("name"))
        point = as_point(candidate) if candidate.get("coords_trust") else None
        candidate_pre[candidate["id"]] = (name, tokens(name), point)

    rows_by_split: dict[str, list[dict]] = defaultdict(list)
    for query_id, query in queries.items():
        split_name = query_splits.get(query_id)
        candidate_id = gold.get(query_id)
        if not split_name or not candidate_id:
            continue
        candidate = candidate_by_id[candidate_id]
        rows_by_split[split_name].append({
            "query_id": query_id, "candidate_id": candidate_id, "label": 1, "split": split_name,
            "provenance": "gold_row", "match_type": "gold_pair", "confidence": "1.0",
            **pair_features(query, candidate), **_structure_features(query, candidate),
        })
        q_name, q_tokens, q_point = query_pre[query_id]
        picks: list[tuple[float, float, str, dict]] = []
        for other in block_by_area.get(query["area"], []):
            if other["id"] == candidate_id or candidate_splits.get(other["id"]) != split_name:
                continue
            c_name, c_tokens, c_point = candidate_pre[other["id"]]
            distance = haversine_m(q_point, c_point) if q_point and c_point else None
            if q_name and c_name:
                if q_name == c_name:
                    sim = 1.0
                else:
                    sim = len(q_tokens & c_tokens) / (len(q_tokens | c_tokens) or 1)
            else:
                sim = 0.0
            picks.append((distance if distance is not None else float("inf"), -sim, other["id"], other))
        picks.sort(key=lambda item: (item[0], item[1], item[2]))
        for distance, neg_sim, other_id, other in picks[:negative_ratio]:
            rows_by_split[split_name].append({
                "query_id": query_id, "candidate_id": other_id, "label": 0, "split": split_name,
                "provenance": "constructed_negative",
                "match_type": "district_hard_negative" if distance != float("inf") else "district_name_negative",
                "confidence": "protocol_constructed",
                **pair_features(query, other), **_structure_features(query, other),
            })

    for rows in rows_by_split.values():
        for row in rows:
            if row.get("admin_center_distance_m") is None:
                row["admin_center_distance_m"] = -1.0
                row["admin_center_same"] = 0

    files = {}
    for split_name in ("train", "validation", "test"):
        path = output_dir / f"pairs_{split_name}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=B_FEATURE_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows_by_split.get(split_name, []))
        files[path.name] = {"rows": len(rows_by_split.get(split_name, [])), "sha256": sha256(path)}

    manifest = {
        "task_id": "B", "negative_ratio": negative_ratio, "split_seed": split["seed"],
        "source": {"workbook": str(B_WORKBOOK), "sha256": sha256(B_WORKBOOK), "poi": str(B_POI), "poi_sha256": sha256(B_POI)},
        "positive_pairs": len(gold), "split_files": files,
        "feature_fields": B_FEATURE_FIELDS,
        "feature_policy": {
            "name_is_address": True,
            "address_empty": True,
            "negative_pool": "same area (区县) + same split, ranked by POI distance then name similarity",
            "poi_distance_only_when_both_coordinates_trusted": True,
            "same_address_records_same_component": True,
        },
    }
    (output_dir / "feature_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
