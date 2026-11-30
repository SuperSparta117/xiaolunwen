# -*- coding: utf-8 -*-
"""任务 B 外源地理资产构建：征收处 / 奥格 两侧房屋地址 -> 高德地理编码。

与任务 A 的 ``数据/任务A外源数据`` 对应，输出到 ``数据/任务B外源数据``：

- ``asset1_poi_coord.csv``：两侧逐记录坐标长表（征收处 28,101 + 奥格 28,101）；
- ``asset2_admin_geo.csv``：行政区划 -> 中心坐标（与任务 A 同一份重庆区划表，原样复制）；
- ``geocode_b.jsonl`` / ``raw_cache_b.zip``：高德原始响应，断点续跑与复现依据；
- ``review_needed.csv``：不可信记录清单；
- ``manifest.json``：输入/输出 SHA-256、行数、可信计数、调用次数、方法与时间；
- ``README_资产说明.md``：数据是什么；
- ``模块规格_外源数据接入.md``：怎么读、怎么复现。

设计要点（与任务 A 的差异）：

1. B 两侧都没有业务坐标，两侧坐标都由**同一条房屋地址**地理编码得到；
2. 两侧地址 100% 同值，因此按 ``(区县, 街道, 地址)`` 去重后只需约 2.7 万次地理编码，
   再把结果扇出到 5.6 万条记录；
3. 可信判据默认沿用任务 A 物业处的 ``level`` 白名单 + 区县等价 + 重庆 bbox，
   额外输出 ``可信_扩展``（把 村庄/乡镇 视为可信），供 B 侧地址类型使用；
4. 该坐标是地址的派生量，不是独立业务坐标。下游做名称/地址遮蔽实验时必须同时屏蔽
   本资产坐标，否则会通过坐标泄漏被遮蔽的地址。

用法::

    $env:AMAP_KEY = "..."          # 高德 Web 服务 key，只在本次进程生效
    py code/external/build_b_poi.py --dry-run
    py code/external/build_b_poi.py --limit 20          # 冒烟
    py code/external/build_b_poi.py                     # 全量

脚本不写入 key，不覆盖任务 A 的任何文件。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import json
import math
import os
import re
import sys
import time
import urllib.parse
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "数据"
CODE = ROOT / "code"
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from er.geo_asset import _area_equivalent  # noqa: E402  区县别名/代管等价唯一来源

B_WORKBOOK = DATA / "B_mission_房屋数据合并表格_修复ID.xlsx"
OUT_DIR = DATA / "任务B外源数据"
A_ASSET2 = DATA / "任务A外源数据" / "asset2_admin_geo.csv"
WORK_DIR = ROOT / ".audit_work" / "b_poi_work"
GEOCODE_PATH = "/v3/geocode/geo"
KEY = os.environ.get("AMAP_KEY", "").strip()

CSV_FIELDS = [
    "表", "记录ID", "名称", "区县", "街道或地址", "查询串", "经度", "纬度",
    "坐标来源", "level", "adcode", "坐标系", "规范地址", "高德区县",
    "可信", "不可信原因", "采集时间", "乡镇街道", "行政区划来源", "定位方式",
    "可信_扩展", "不可信原因_扩展",
]

# 工作簿列：A=奥格区县, C=奥格id, K=奥格地址, AU=奥格街道,
#           ED=征收处填报编码, EF=征收处区县, EG=征收处街道, EH=征收处地址
NEEDED_COLUMNS = {"A", "C", "K", "AU", "ED", "EF", "EG", "EH"}

# 重庆 bbox（与 code/er/geo.py 一致）
BBOX = (105.05, 110.45, 27.95, 32.55)

# 任务 A 物业处口径的 level 白名单
TRUSTED_LEVELS = {"住宅区", "兴趣点", "门址", "门牌号", "单元", "商务大厦"}
# B 侧扩展：村/组类地址通常只能落到 村庄/乡镇，仍具有行政/空间意义
TRUSTED_LEVELS_EXT = TRUSTED_LEVELS | {"村庄", "乡镇"}

LEVEL_PRIORITY = {
    "门牌号": 0, "门址": 1, "住宅区": 2, "兴趣点": 3, "单元": 4, "商务大厦": 5,
    "村庄": 6, "乡镇": 7, "道路": 8, "公交地铁站点": 9, "区县": 10, "未知": 11,
}

# 功能区：地理编码的 city 参数只能传「重庆」，不能传功能区名
FUNCTIONAL_AREAS = {"两江新区", "高新区", "经开区", "万盛区", "万盛经开区", "双桥经开区"}

# 资产二缺的区县 / 别名（资产二的区县列语义是「以该区县查询返回的下级列表」，
# 江北、渝北的街道全挂在两江新区下，因此这两行不存在）。adcode 取法定值。
EXTRA_ADCODE = {
    "江北区": "500105",
    "渝北区": "500112",
    "彭水县": "500243",
    "石柱县": "500240",
    "秀山县": "500241",
    "酉阳县": "500242",
}
EXTRA_AREA_NAMES = ["江北区", "渝北区", "高新区", "经开区", "万盛区", "两江新区"]

# 房屋地址里混入的表格标签：「江北区（县）」「观音桥街道（镇）」等
FORM_LABELS = (
    "（县）", "(县)", "（镇）", "(镇)", "（街道）", "(街道)", "（乡）", "(乡)",
    "（街、巷）", "(街、巷)", "（街巷）", "(街巷)", "（路）", "(路)",
)

TRANSIENT = {"10003", "10019", "10020", "10021", "10022", "10029"}
# 30000/30001 是引擎侧数据错误：换一种查询式通常比原地重试更有效，
# 因此直接返回给调用方，由调用方尝试下一档查询串。
ENGINE_ERRORS = {"30000", "30001"}
ABORT = {"10001", "10002", "10004", "10044"}

WS_RE = re.compile(r"\s+")
COL_RE = re.compile(r"^([A-Z]+)")
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


# ---------------------------------------------------------------- 基础工具
def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_label(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def norm(value: object) -> str:
    """去所有空白（含全角），用于拼查询串；不改变落库的原始值。"""
    return WS_RE.sub("", "" if value is None else str(value)).replace("\u3000", "")


def clean(value: object) -> str:
    return "" if value is None else str(value).strip()


def in_bbox(lng: float, lat: float) -> bool:
    return BBOX[0] <= lng <= BBOX[1] and BBOX[2] <= lat <= BBOX[3]


def area_equivalent(left: object, right: object) -> bool:
    a, b = clean(left), clean(right)
    if not a or not b:
        return False
    return _area_equivalent(a, b)


def cell_text(cell) -> str:
    if cell.get("t") == "inlineStr":
        inline = cell.find(NS + "is")
        return "".join(node.text or "" for node in inline.iter(NS + "t")) if inline is not None else ""
    value = cell.find(NS + "v")
    return (value.text or "") if value is not None else ""


# ---------------------------------------------------------------- 读工作簿
def read_workbook(path: Path = B_WORKBOOK, cache_dir: Path = WORK_DIR) -> list[dict[str, str]]:
    """流式读取 152 列、28,101 行的合并表，只保留 8 个关键列。

    环境没有 pandas/openpyxl，且 xlsx 的 sheet1.xml 解压后约 225 MB，
    因此用标准库 iterparse，并按工作簿 SHA-256 缓存为 TSV。
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = sha256(path)
    cache_tsv = cache_dir / "b_records.tsv"
    cache_meta = cache_dir / "b_records.meta.json"
    if cache_tsv.exists() and cache_meta.exists():
        meta = json.loads(cache_meta.read_text(encoding="utf-8"))
        if meta.get("sha256") == digest and meta.get("columns") == sorted(NEEDED_COLUMNS):
            with cache_tsv.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle, delimiter="\t"))
            print(f"[read] cache hit rows={len(rows)}", flush=True)
            return rows

    rows: list[dict[str, str]] = []
    with zipfile.ZipFile(path) as archive:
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
                    if match and match.group(1) in NEEDED_COLUMNS:
                        record[match.group(1)] = cell_text(cell)
                rows.append({
                    "excel_row": str(index),
                    "auge_id": record.get("C", ""),
                    "auge_area": record.get("A", ""),
                    "auge_street": record.get("AU", ""),
                    "auge_addr": record.get("K", ""),
                    "coll_id": record.get("ED", ""),
                    "coll_area": record.get("EF", ""),
                    "coll_street": record.get("EG", ""),
                    "coll_addr": record.get("EH", ""),
                })
                element.clear()
                if index % 5000 == 0:
                    print(f"[read] rows={index}", flush=True)

    with cache_tsv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()), delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    cache_meta.write_text(
        json.dumps({"sha256": digest, "rows": len(rows), "columns": sorted(NEEDED_COLUMNS)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[read] parsed rows={len(rows)}", flush=True)
    return rows


# ---------------------------------------------------------------- 查询串
def _area_names() -> list[str]:
    """资产二里的区县名 + 自治县简称 + 资产二缺失的区县，用于判断地址是否已带区县前缀。"""
    names: set[str] = set()
    with A_ASSET2.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("区县"):
                names.add(norm(row["区县"]))
    names.update({"石柱县", "酉阳县", "秀山县", "彭水县"})
    names.update(EXTRA_AREA_NAMES)
    return sorted(names, key=len, reverse=True)


def _area_adcodes() -> dict[str, str]:
    """区县 -> 高德 adcode；与任务 A 的地理编码参数一致（city 传 adcode）。"""
    mapping: dict[str, str] = {}
    with A_ASSET2.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            area, adcode = norm(row.get("区县")), clean(row.get("区县adcode"))
            if area and adcode:
                mapping.setdefault(area, adcode)
    mapping.update(EXTRA_ADCODE)
    return mapping


AREA_NAMES = _area_names()
AREA_ADCODE = _area_adcodes()


def clean_address_tokens(core: str) -> str:
    """去掉房屋地址里的表格标签，并处理孤立的街道前缀。"""
    value = core
    for label in FORM_LABELS:
        value = value.replace(label, "")
    # 「街道月光村17号」这类地址缺了街道名，先去掉孤立前缀，稍后再补街道
    value = re.sub(r"^街道(?=.)", "", value)
    # 地址内部重复的行政/道路后缀（「姜镇镇」「广顺街道街道」「邮电路路」）；
    # 只处理 core，前缀街道在之后拼接，不会误伤「汝溪镇 + 镇江路」这种正常边界。
    value = re.sub(r"(街道办事处|街道|镇|乡|路|街)\1+", r"\1", value)
    value = re.sub(r"(区|县)\1+", r"\1", value)
    return value


def starts_with_area(core: str, area: str) -> bool:
    for name in AREA_NAMES:
        if core.startswith(name) and area_equivalent(name, area):
            return True
    return False


def city_for(area: str) -> str:
    """优先传区县 adcode（任务 A 的口径）；无 adcode 的功能区/缺失值传重庆。"""
    value = norm(area)
    if value in {"高新区", "经开区"}:
        return "重庆"
    if value in AREA_ADCODE:
        return AREA_ADCODE[value]
    for name, adcode in AREA_ADCODE.items():
        if area_equivalent(name, value):
            return adcode
    return "重庆"


def strip_chongqing(address: str) -> str:
    value = norm(address)
    for prefix in ("重庆市", "重庆"):
        if value.startswith(prefix):
            return value[len(prefix):]
    return value


def build_queries(area: str, street: str, address: str) -> list[tuple[str, str]]:
    """返回 [(查询串, city), ...]，按优先级排列；首个失败才尝试后面的。"""
    area_n, street_n = norm(area), norm(street)
    core = clean_address_tokens(strip_chongqing(address))
    if not core:
        core = area_n
    has_area = starts_with_area(core, area_n)

    stem = re.sub(r"(街道办事处|街道|镇|乡)$", "", street_n)
    street_is_standard = bool(street_n) and street_n.endswith(("街道", "镇", "乡"))
    need_street = street_is_standard and bool(stem) and stem not in core

    if has_area:
        primary = "重庆市" + core
    elif need_street:
        primary = "重庆市" + area_n + street_n + core
    else:
        primary = "重庆市" + area_n + core

    candidates: list[tuple[str, str]] = [(primary, city_for(area_n))]

    def add(query: str, city: str | None = None) -> None:
        query = query.strip()
        if query and all(query != existing[0] for existing in candidates):
            candidates.append((query, city or city_for(area_n)))

    if not has_area:
        # 不带街道
        add("重庆市" + area_n + core)
        # 不带区县
        add("重庆市" + core, "重庆")
        # 纯地址 + city
        add(core)
    else:
        add("重庆市" + core, "重庆")
        add(core)
    return candidates


# ---------------------------------------------------------------- 高德客户端
class AmapClient:
    def __init__(self, key: str, interval: float = 0.30):
        self.key = key
        self.interval = interval
        self.conn = http.client.HTTPSConnection("restapi.amap.com", timeout=20)
        self.calls = 0

    def geocode(self, address: str, city: str) -> dict | None:
        params = urllib.parse.urlencode({
            "key": self.key, "address": address, "city": city, "output": "json",
        })
        for attempt in range(4):
            try:
                self.conn.request("GET", f"{GEOCODE_PATH}?{params}")
                response = self.conn.getresponse().read().decode("utf-8")
                self.calls += 1
                data = json.loads(response)
                code = str(data.get("infocode", ""))
                if code == "10000":
                    time.sleep(self.interval)
                    return data
                if code in ENGINE_ERRORS:
                    # 不原地长退避；交给调用方换查询式
                    time.sleep(self.interval)
                    return data
                if code in ABORT:
                    raise SystemExit(f"ABORT infocode={code} info={data.get('info')}（key/配额问题，缓存已保留）")
                time.sleep(1.5 * (attempt + 1) if code in TRANSIENT else 1.0 * (attempt + 1))
            except SystemExit:
                raise
            except Exception:
                self.conn.close()
                self.conn = http.client.HTTPSConnection("restapi.amap.com", timeout=20)
                time.sleep(1.2 * (attempt + 1))
        return None

    def close(self) -> None:
        self.conn.close()


def pick_geocode(data: dict | None, area: str) -> dict | None:
    if not data or str(data.get("status")) != "1":
        return None
    codes = data.get("geocodes") or []
    if not codes:
        return None
    matching = [item for item in codes if area_equivalent(item.get("district"), area)]
    pool = matching or codes
    return min(pool, key=lambda item: LEVEL_PRIORITY.get(clean(item.get("level")), 99))


# ---------------------------------------------------------------- 任务构建
def build_records(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], dict[str, object]]:
    """把工作簿行展开成 56,202 条侧记录，并分配唯一记录 ID。"""
    seen_coll: Counter[str] = Counter()
    records: list[dict[str, str]] = []
    for row in rows:
        coll_id = clean(row["coll_id"])
        seen_coll[coll_id] += 1
        coll_id_uid = coll_id if seen_coll[coll_id] == 1 else f"{coll_id}#{seen_coll[coll_id]}"
        records.append({
            "表": "征收处", "记录ID": coll_id_uid, "名称": clean(row["coll_addr"]),
            "区县": clean(row["coll_area"]), "街道或地址": clean(row["coll_street"]),
            "地址": clean(row["coll_addr"]), "excel_row": row["excel_row"],
        })
        records.append({
            "表": "奥格", "记录ID": clean(row["auge_id"]), "名称": clean(row["auge_addr"]),
            "区县": clean(row["auge_area"]), "街道或地址": clean(row["auge_street"]),
            "地址": clean(row["auge_addr"]), "excel_row": row["excel_row"],
        })
    meta = {
        "rows_workbook": len(rows),
        "records_side": len(records),
        "rows_by_table": dict(Counter(record["表"] for record in records)),
        "coll_id_duplicates": {key: value for key, value in seen_coll.items() if value > 1},
        "unique_addresses": len({record["地址"] for record in records}),
    }
    return records, meta


def build_tasks(records: list[dict[str, str]]) -> dict[str, dict[str, object]]:
    """按「首个查询串 + city」去重；一个 task 可服务多条记录。"""
    tasks: dict[str, dict[str, object]] = {}
    for record in records:
        queries = build_queries(record["区县"], record["街道或地址"], record["地址"])
        key = queries[0][0] + "||" + queries[0][1]
        task = tasks.setdefault(key, {
            "key": key, "queries": queries, "records": 0,
            "area": record["区县"], "street": record["街道或地址"], "address": record["地址"],
        })
        task["records"] = int(task["records"]) + 1
    return tasks


# ---------------------------------------------------------------- 缓存
def load_cache(path: Path) -> dict[str, dict]:
    done: dict[str, dict] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                done[item["key"]] = item
    return done


def append_cache(path: Path, items: list[dict]) -> None:
    if not items:
        return
    with path.open("a", encoding="utf-8") as handle:
        for item in items:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 判信
def evaluate_trust(record: dict[str, str], geocode: dict | None) -> dict[str, object]:
    reasons: list[str] = []
    lng = lat = None
    level = district = adcode = formatted = ""
    if not geocode:
        reasons.append("missing_geocode")
    else:
        location = clean(geocode.get("location"))
        level = clean(geocode.get("level"))
        district = clean(geocode.get("district"))
        adcode = clean(geocode.get("adcode"))
        formatted = clean(geocode.get("formatted_address"))
        try:
            lng_text, lat_text = location.split(",", 1)
            lng, lat = float(lng_text), float(lat_text)
        except (TypeError, ValueError):
            reasons.append("missing_coordinate")
        if lng is not None and not in_bbox(lng, lat):
            reasons.append("outside_chongqing_bbox")
        if level not in TRUSTED_LEVELS:
            reasons.append(f"untrusted_level({level or 'empty'})")
        if not district:
            reasons.append("district_unresolved")
        elif not area_equivalent(district, record["区县"]):
            reasons.append(f"district_mismatch({district})")

    extended = [reason for reason in reasons if not reason.startswith("untrusted_level")]
    if geocode and level not in TRUSTED_LEVELS_EXT:
        extended.append(f"untrusted_level({level or 'empty'})")
    return {
        "lng": lng, "lat": lat, "level": level, "district": district,
        "adcode": adcode, "formatted": formatted,
        "trusted": not reasons, "reasons": ";".join(reasons),
        "trusted_ext": not extended, "reasons_ext": ";".join(extended),
    }


# ---------------------------------------------------------------- 输出
def write_asset(records: list[dict[str, str]], responses: dict[str, dict], tasks: dict[str, dict], path: Path) -> tuple[dict[str, object], list[dict[str, object]]]:
    rows: list[dict[str, object]] = []
    level_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    trusted_by_table: Counter[str] = Counter()
    ext_by_table: Counter[str] = Counter()
    review: list[dict[str, object]] = []
    missing = 0
    cache_hits = 0

    for record in records:
        queries = build_queries(record["区县"], record["街道或地址"], record["地址"])
        primary_key = queries[0][0] + "||" + queries[0][1]
        item = responses.get(primary_key)
        attempts = (item or {}).get("attempts") or []
        chosen_query, chosen = "", None
        best_any: tuple[str, dict] | None = None
        for attempt in attempts:
            cache_hits += 1
            candidate = pick_geocode(attempt.get("response"), record["区县"])
            if candidate is None:
                continue
            if best_any is None:
                best_any = (str(attempt.get("query", "")), candidate)
            if area_equivalent(candidate.get("district"), record["区县"]):
                chosen_query, chosen = str(attempt.get("query", "")), candidate
                break
        if chosen is None and best_any is not None:
            chosen_query, chosen = best_any
        if chosen is None:
            missing += 1
        trust = evaluate_trust(record, chosen)
        level_counts[trust["level"] or "(empty)"] += 1
        for reason in str(trust["reasons"]).split(";"):
            if reason:
                reason_counts[reason.split("(")[0]] += 1
        if trust["trusted"]:
            trusted_by_table[record["表"]] += 1
        if trust["trusted_ext"]:
            ext_by_table[record["表"]] += 1
        row = {
            "表": record["表"], "记录ID": record["记录ID"], "名称": record["名称"],
            "区县": record["区县"], "街道或地址": record["街道或地址"], "查询串": chosen_query,
            "经度": f"{trust['lng']:.6f}" if trust["lng"] is not None else "",
            "纬度": f"{trust['lat']:.6f}" if trust["lat"] is not None else "",
            "坐标来源": "高德地理编码API", "level": trust["level"], "adcode": trust["adcode"],
            "坐标系": "GCJ-02", "规范地址": trust["formatted"], "高德区县": trust["district"],
            "可信": str(bool(trust["trusted"])), "不可信原因": trust["reasons"],
            "采集时间": time.strftime("%Y-%m"), "乡镇街道": record["街道或地址"],
            "行政区划来源": "业务字段+地理编码", "定位方式": "高德地理编码",
            "可信_扩展": str(bool(trust["trusted_ext"])), "不可信原因_扩展": trust["reasons_ext"],
        }
        rows.append(row)
        if not trust["trusted"]:
            review.append({
                "表": record["表"], "记录ID": record["记录ID"], "区县": record["区县"],
                "街道或地址": record["街道或地址"], "名称": record["名称"], "查询串": chosen_query,
                "level": trust["level"], "高德区县": trust["district"],
                "不可信原因": trust["reasons"], "excel_row": record["excel_row"],
            })

    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        # 与任务 A 的资产顺序一致：征收处整块在前，奥格整块在后
        rows.sort(key=lambda row: 0 if row["表"] == "征收处" else 1)
        writer.writerows(rows)

    meta = {
        "rows": len(rows),
        "rows_by_table": dict(Counter(row["表"] for row in rows)),
        "trusted_by_table": dict(trusted_by_table),
        "trusted_ext_by_table": dict(ext_by_table),
        "trusted_total": sum(trusted_by_table.values()),
        "trusted_ext_total": sum(ext_by_table.values()),
        "level_counts": dict(level_counts.most_common()),
        "untrusted_reason_counts": dict(reason_counts.most_common()),
        "missing_geocode_records": missing,
        "review_rows": len(review),
        "cache_hits": cache_hits,
    }
    return meta, review


def write_readme(path: Path, manifest: dict[str, object]) -> None:
    assets = manifest["assets"]  # type: ignore[index]
    asset1 = assets["asset1"]  # type: ignore[index]
    source = manifest["source"]  # type: ignore[index]
    trust = manifest["trust"]  # type: ignore[index]
    lines = [
        "# 任务 B 外源数据资产说明",
        "",
        "本目录与 `数据/任务A外源数据` 对应，服务任务 B（征收处 ↔ 奥格科技，房屋级）。",
        "规范资产是两个 CSV：`asset1_poi_coord.csv`（两侧房屋地址的坐标与行政区划属性）、",
        "`asset2_admin_geo.csv`（行政区划 → 中心坐标，与任务 A 同一份重庆区划表）。",
        "",
        "## 1 资产一：`asset1_poi_coord.csv`",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 行数 | {asset1['rows']:,}（征收处 {asset1['rows_by_table'].get('征收处', 0):,} + 奥格 {asset1['rows_by_table'].get('奥格', 0):,}） |",
        f"| 可信（任务 A 口径） | {asset1['trusted_total']:,} / {asset1['rows']:,} = {asset1['trusted_total'] / max(1, asset1['rows']):.1%} |",
        f"| 可信_扩展（村庄/乡镇计入） | {asset1['trusted_ext_total']:,} / {asset1['rows']:,} = {asset1['trusted_ext_total'] / max(1, asset1['rows']):.1%} |",
        f"| 坐标系 | GCJ-02 |",
        f"| 采集时间 | {source['fetched_at'][:7]} |",
        "",
        "### 1.1 字段血缘",
        "",
        "| # | 列 | 含义 | 征收处来源 | 奥格来源 |",
        "|---:|---|---|---|---|",
        "| 1 | `表` | 源表名 | 常量「征收处」 | 常量「奥格」 |",
        "| 2 | `记录ID` | 源内记录 ID | `征收处_填报编码`；重复编码第二行加 `#2` | `id` |",
        "| 3 | `名称` | B 无独立名称字段，复用房屋地址 | `征收处_房屋地址` | `fwxxdz` |",
        "| 4 | `区县` | 登记区县 | `征收处_房屋所属区县` | `fwssqx` |",
        "| 5 | `街道或地址` | 登记街道（原值） | `征收处_房屋所属街道` | `fwssjd` |",
        "| 6 | `查询串` | 实际发出的地理编码查询串 | 本地拼接 | 本地拼接 |",
        "| 7-8 | `经度` / `纬度` | 高德地理编码坐标 | 高德接口 | 高德接口 |",
        "| 9 | `坐标来源` | 常量 | 高德地理编码API | 同 |",
        "| 10 | `level` | 高德精度等级 | 高德接口 | 同 |",
        "| 11 | `adcode` | 高德行政区划代码 | 高德接口 | 同 |",
        "| 12 | `坐标系` | 常量 | GCJ-02 | 同 |",
        "| 13 | `规范地址` | `formatted_address` | 高德接口 | 同 |",
        "| 14 | `高德区县` | `district` | 高德接口 | 同 |",
        "| 15 | `可信` | 任务 A 物业处口径：level 白名单 + 区县等价 + 重庆 bbox | 本地规则 | 同 |",
        "| 16 | `不可信原因` | 逐条原因 | 本地规则 | 同 |",
        "| 17 | `采集时间` | 常量 | — | — |",
        "| 18 | `乡镇街道` | B 无 regeo，取登记街道 | 业务字段 | 同 |",
        "| 19 | `行政区划来源` | 常量 | 业务字段+地理编码 | 同 |",
        "| 20 | `定位方式` | 常量 | 高德地理编码 | 同 |",
        "| 21 | `可信_扩展` | 在 `可信` 基础上把 村庄/乡镇 视为可信 | 本地规则 | 同 |",
        "| 22 | `不可信原因_扩展` | 扩展口径的逐条原因 | 本地规则 | 同 |",
        "",
        "### 1.2 可信分布",
        "",
        "| level | 记录数 |",
        "|---|---:|",
    ]
    for level, count in trust["level_counts"].items():  # type: ignore[union-attr]
        lines.append(f"| {level} | {count:,} |")
    lines.extend([
        "",
        "不可信原因（任务 A 口径）：",
        "",
        "| 原因 | 记录数 |",
        "|---|---:|",
    ])
    for reason, count in trust["untrusted_reason_counts"].items():  # type: ignore[union-attr]
        lines.append(f"| {reason} | {count:,} |")
    lines.extend([
        "",
        "## 2 资产二：`asset2_admin_geo.csv`",
        "",
        "与 `数据/任务A外源数据/asset2_admin_geo.csv` **逐字节相同**：它是重庆行政区划与行政中心",
        "参考表，不是任务 A 或任务 B 的业务记录表。任务 B 的 992 个 `(区县, 街道)` 组合按",
        "「等价区县 + 精确/去后缀/最长前缀」全部可匹配（992/992），见模块规格 §3。",
        "",
        "## 3 与任务 A 资产的关键差异",
        "",
        "1. **两侧坐标都由地址地理编码得到**：B 的两侧都没有业务坐标（不像任务 A 房交侧面坐标质心）。",
        "   因此本资产坐标是「地址的派生量」，不是独立外源证据。",
        "2. **同址记录坐标相同**：393 组、1,347 行同址记录共享同一条地址，地理编码后坐标相同；",
        "   POI 距离无法区分同址组内的不同房屋，这是 B 任务的固有上限。",
        "3. **遮蔽地址时必须同时屏蔽本资产坐标**：否则 `rho>0` 时坐标会把被遮蔽的地址泄漏回模型。",
        "4. **新增 `可信_扩展`**：B 有 13.96% 的村/组类地址，地理编码通常只能到 `村庄/乡镇`；",
        "   任务 A 的严格白名单会把这些判为不可信，扩展列供 B 侧敏感性分析使用。",
        "",
        "## 4 目录结构",
        "",
        "```text",
        "数据/任务B外源数据/",
        "├── asset1_poi_coord.csv        ← 两侧坐标长表（56,202 行）",
        "├── asset2_admin_geo.csv        ← 行政区划 → 中心坐标（与任务 A 同一份）",
        "├── raw_cache_b.zip             ← 高德原始响应全量（zip 内 geocode_b.jsonl）",
        "├── geocode_b_sample.jsonl      ← 原始响应前 200 行样本",
        "├── review_needed.csv           ← 不可信记录清单",
        "├── manifest.json               ← 哈希、行数、可信计数、方法、调用次数",
        "├── README_资产说明.md           ← 本文件",
        "└── 模块规格_外源数据接入.md      ← B 版实现与复现说明",
        "```",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- 主流程
def main() -> None:
    parser = argparse.ArgumentParser(description="构建任务 B 外源地理资产")
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--work-dir", type=Path, default=WORK_DIR)
    parser.add_argument("--interval", type=float, default=0.30)
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 个唯一查询（冒烟）")
    parser.add_argument("--max-calls", type=int, default=0, help="本次最多新增调用数；0=不限")
    parser.add_argument("--dry-run", action="store_true", help="只构建目标与查询串，不调用 API")
    parser.add_argument("--fresh", action="store_true", help="忽略已有 geocode 缓存")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)

    rows = read_workbook(cache_dir=args.work_dir)
    records, record_meta = build_records(rows)
    tasks = build_tasks(records)
    print(f"[plan] records={len(records)} tasks={len(tasks)}", flush=True)

    if args.dry_run:
        samples = []
        for task in list(tasks.values())[:2000]:
            samples.append({
                "records": task["records"], "area": task["area"], "street": task["street"],
                "address": task["address"], "queries": task["queries"],
            })
        sample_path = args.work_dir / "query_samples.txt"
        with sample_path.open("w", encoding="utf-8") as handle:
            for item in samples:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        stats = {
            "records": len(records),
            "tasks": len(tasks),
            "unique_addresses": record_meta["unique_addresses"],
            "query_forms": dict(Counter(len(task["queries"]) for task in tasks.values())),
            "query_length_max": max(len(task["queries"][0][0]) for task in tasks.values()),
            "query_length_avg": round(sum(len(task["queries"][0][0]) for task in tasks.values()) / len(tasks), 1),
            "tasks_multi_record": sum(1 for task in tasks.values() if task["records"] > 1),
            "samples": str(sample_path),
        }
        print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)
        (args.work_dir / "dry_run_stats.json").write_text(
            json.dumps({**record_meta, **stats}, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return

    if not KEY:
        raise SystemExit("AMAP_KEY 未设置：请设置环境变量后重跑（key 不会写入仓库）")

    cache_path = args.work_dir / "geocode_b.jsonl"
    if args.fresh and cache_path.exists():
        cache_path.unlink()
    done = load_cache(cache_path)
    print(f"[cache] loaded={len(done)}", flush=True)

    # 只对尚未缓存的 task 发请求；按 task 的首个查询串去重
    pending = [task for key, task in tasks.items() if key not in done]
    if args.limit:
        pending = pending[: args.limit]
    print(f"[geocode] pending={len(pending)}", flush=True)

    client = AmapClient(KEY, args.interval)
    new_calls = 0
    failures = 0
    buffer: list[dict] = []
    t0 = time.time()

    def flush() -> None:
        nonlocal buffer
        append_cache(cache_path, buffer)
        buffer = []

    try:
        for index, task in enumerate(pending, 1):
            if args.max_calls and new_calls >= args.max_calls:
                print(f"[geocode] reached max-calls={args.max_calls}", flush=True)
                break
            key = str(task["key"])
            responses: list[dict] = []
            for query, city in task["queries"]:  # type: ignore[union-attr]
                if args.max_calls and new_calls >= args.max_calls:
                    break
                data = client.geocode(query, city)
                new_calls += 1
                if not data:
                    failures += 1
                    break
                responses.append({"query": query, "city": city, "response": data})
                candidate = pick_geocode(data, str(task["area"]))
                if candidate is not None and area_equivalent(candidate.get("district"), task["area"]):
                    break
            buffer.append({"key": key, "attempts": responses, "source": "api"})
            done[key] = buffer[-1]
            if index % 25 == 0:
                flush()
            if index % 200 == 0:
                elapsed = time.time() - t0
                print(f"[geocode] {index}/{len(pending)} calls={new_calls} {elapsed:.0f}s ({new_calls / max(elapsed, 1e-9):.2f}/s)", flush=True)
    finally:
        flush()
        client.close()

    print(f"[geocode] done calls={new_calls} failures={failures}", flush=True)

    # 重新载入缓存（可能包含历史批次的 task），再组装资产
    done = load_cache(cache_path)
    responses = {key: item for key, item in done.items()}
    asset_path = args.out_dir / "asset1_poi_coord.csv"
    asset_meta, review = write_asset(records, responses, tasks, asset_path)
    print(f"[asset] {json.dumps(asset_meta, ensure_ascii=False)}", flush=True)

    # asset2 原样复制
    asset2_path = args.out_dir / "asset2_admin_geo.csv"
    asset2_path.write_bytes(A_ASSET2.read_bytes())

    # review 清单
    review_path = args.out_dir / "review_needed.csv"
    with review_path.open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["表", "记录ID", "区县", "街道或地址", "名称", "查询串", "level", "高德区县", "不可信原因", "excel_row"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(review)

    # 原始缓存：完整 JSONL 放进 zip（约 5 MB），目录里只留前 200 行样本，
    # 避免 50 MB 的明文 JSONL 进版本库；断点续跑用的完整缓存在 .audit_work。
    raw_sample = args.out_dir / "geocode_b_sample.jsonl"
    cache_bytes = cache_path.read_bytes()
    sample_lines = cache_bytes.splitlines()[:200]
    raw_sample.write_bytes(b"\n".join(sample_lines) + (b"\n" if sample_lines else b""))
    with zipfile.ZipFile(args.out_dir / "raw_cache_b.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(cache_path, arcname="geocode_b.jsonl")

    # 原始缓存统计：重试/引擎错误/最终无坐标
    all_attempts = [attempt for item in done.values() for attempt in item.get("attempts", [])]
    geocode_stats = {
        "attempts_total": len(all_attempts),
        "attempts_with_geocode": sum(
            1 for attempt in all_attempts if (attempt.get("response") or {}).get("geocodes")
        ),
        "engine_error_attempts": sum(
            1 for attempt in all_attempts
            if str((attempt.get("response") or {}).get("infocode")) in ENGINE_ERRORS
        ),
        "tasks_with_geocode": sum(
            1 for item in done.values()
            if any((attempt.get("response") or {}).get("geocodes") for attempt in item.get("attempts", []))
        ),
    }

    manifest = {
        "directory": _relative_label(args.out_dir),
        "task": "B",
        "assets": {
            "asset1": {
                "file": "asset1_poi_coord.csv",
                "sha256": sha256(asset_path),
                "rows": asset_meta["rows"],
                "columns": CSV_FIELDS,
                "rows_by_table": asset_meta["rows_by_table"],
                "trusted_by_table": asset_meta["trusted_by_table"],
                "trusted_ext_by_table": asset_meta["trusted_ext_by_table"],
                "trusted_total": asset_meta["trusted_total"],
                "trusted_ext_total": asset_meta["trusted_ext_total"],
                "missing_geocode_records": asset_meta["missing_geocode_records"],
                "review_rows": asset_meta["review_rows"],
            },
            "asset2": {
                "file": "asset2_admin_geo.csv",
                "sha256": sha256(asset2_path),
                "rows": sum(1 for _ in asset2_path.open("r", encoding="utf-8-sig")) - 1,
                "source": str(A_ASSET2.relative_to(ROOT)),
                "note": "与任务 A 同一份重庆行政区划表，逐字节复制",
            },
            "raw_cache": {
                "file": "raw_cache_b.zip",
                "sha256": sha256(args.out_dir / "raw_cache_b.zip"),
                "jsonl_in_zip": "geocode_b.jsonl",
                "sample": "geocode_b_sample.jsonl",
                "sample_sha256": sha256(raw_sample),
                "cache_items": len(done),
            },
        },
        "source": {
            "workbook": str(B_WORKBOOK.relative_to(ROOT)),
            "sha256": sha256(B_WORKBOOK),
            "rows": record_meta["rows_workbook"],
            "records_side": record_meta["records_side"],
            "unique_addresses": record_meta["unique_addresses"],
            "unique_query_tasks": len(tasks),
            "coll_id_duplicates": record_meta["coll_id_duplicates"],
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        },
        "geocode": {
            "endpoint": "https://restapi.amap.com" + GEOCODE_PATH,
            "method": "geocode(address, city) -> location/level/adcode/district/formatted_address",
            "query_forms": dict(Counter(len(task["queries"]) for task in tasks.values())),
            "api_calls_this_run": new_calls,
            "cache_items": len(done),
            "city_rule": "优先传区县 adcode（与任务 A 一致）；高新区/经开区/缺失值传重庆",
            "address_rule": "重庆市 + 区县 + (街道) + 地址；地址已带区县则不再重复区县",
            "interval_seconds": args.interval,
            "failures": failures,
            **geocode_stats,
        },
        "trust": {
            "strict_rule": "level in {住宅区,兴趣点,门址,门牌号,单元,商务大厦} + 区县等价 + 重庆 bbox",
            "extended_rule": "strict + {村庄,乡镇}",
            "level_counts": asset_meta["level_counts"],
            "untrusted_reason_counts": asset_meta["untrusted_reason_counts"],
        },
        "external_used_for_label": False,
        "external_used_for_candidate": False,
        "external_used_as_feature": True,
        "caveats": [
            "两侧坐标均由同一条房屋地址地理编码得到，坐标是地址的派生量，不是独立业务坐标。",
            "393 组、1,347 行同址记录共享地址，地理编码坐标相同；POI 距离无法区分同址组内不同房屋。",
            "做地址遮蔽（rho>0）时必须同时屏蔽本资产坐标，否则会通过坐标泄漏被遮蔽的地址。",
            "村/组类地址通常只能落到 村庄/乡镇，坐标精度低于门牌号；可信_扩展 列供敏感性分析。",
        ],
    }
    manifest_path = args.out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    write_readme(args.out_dir / "README_资产说明.md", manifest)
    print(f"[done] {manifest_path}", flush=True)


if __name__ == "__main__":
    main()
