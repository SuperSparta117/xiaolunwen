# -*- coding: utf-8 -*-
"""任务 B 外源资产验收（只读）。

检查 数据/任务B外源数据 下的 asset1 / asset2 / manifest / README / review 是否自洽：

1. asset1 行数 = 56,202（征收处 28,101 + 奥格 28,101）；
2. 每张表内记录 ID 唯一；征收处重复编码 800001135 与 800001135#2 各一行；
3. 有坐标的行都在重庆 bbox 内，且没有 (0,0)；
4. asset1 的 可信 / 可信_扩展 计数与 manifest 一致；
5. review_needed.csv 行数 = 可信=False 的行数；
6. asset2 的 SHA-256 与任务 A 的 asset2 一致，且与 manifest 一致；
7. README 中的行数/可信数字与 manifest 一致；
8. 同址记录共享坐标（抽样 20 组）。

用法：py code/external/verify_b_poi.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "数据"
B_DIR = DATA / "任务B外源数据"
A_ASSET2 = DATA / "任务A外源数据" / "asset2_admin_geo.csv"
BBOX = (105.05, 110.45, 27.95, 32.55)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    problems: list[str] = []
    info: list[str] = []

    asset1 = B_DIR / "asset1_poi_coord.csv"
    asset2 = B_DIR / "asset2_admin_geo.csv"
    manifest_path = B_DIR / "manifest.json"
    review_path = B_DIR / "review_needed.csv"
    readme = B_DIR / "README_资产说明.md"

    for path in (asset1, asset2, manifest_path, review_path, readme):
        if not path.exists():
            problems.append(f"missing: {path}")
    if problems:
        print("\n".join(problems))
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    with asset1.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    info.append(f"asset1 rows={len(rows)}")
    if len(rows) != 56_202:
        problems.append(f"asset1 rows={len(rows)} != 56202")

    by_table = Counter(row["表"] for row in rows)
    info.append(f"rows_by_table={dict(by_table)}")
    if by_table.get("征收处") != 28_101 or by_table.get("奥格") != 28_101:
        problems.append(f"rows_by_table={dict(by_table)}")

    ids = defaultdict(list)
    for row in rows:
        ids[(row["表"], row["记录ID"])].append(row)
    dup = {key: len(value) for key, value in ids.items() if len(value) > 1}
    info.append(f"unique_ids={len(ids)} duplicates={len(dup)}")
    if dup:
        problems.append(f"duplicate (表,记录ID): {list(dup)[:5]}")

    coll_ids = [row["记录ID"] for row in rows if row["表"] == "征收处"]
    if coll_ids.count("800001135") != 1 or coll_ids.count("800001135#2") != 1:
        problems.append("800001135 / 800001135#2 not exactly once each")

    coords = 0
    missing = 0
    outside_trusted = 0
    outside_untrusted = 0
    zero = 0
    trusted_missing = 0
    for row in rows:
        lng, lat = row["经度"].strip(), row["纬度"].strip()
        if not lng or not lat:
            missing += 1
            if row["可信"] == "True":
                trusted_missing += 1
            continue
        coords += 1
        try:
            x, y = float(lng), float(lat)
        except ValueError:
            problems.append(f"bad coordinate: {row['表']}/{row['记录ID']} {lng},{lat}")
            continue
        if x == 0 and y == 0:
            zero += 1
        if not (BBOX[0] <= x <= BBOX[1] and BBOX[2] <= y <= BBOX[3]):
            if row["可信"] == "True":
                outside_trusted += 1
            else:
                outside_untrusted += 1
    info.append(
        f"coords={coords} missing={missing} trusted_missing={trusted_missing} "
        f"outside_bbox_trusted={outside_trusted} outside_bbox_untrusted={outside_untrusted} zero={zero}"
    )
    if outside_trusted:
        problems.append(f"{outside_trusted} trusted coordinates outside Chongqing bbox")
    if trusted_missing:
        problems.append(f"{trusted_missing} trusted rows without coordinates")
    if zero:
        problems.append(f"{zero} coordinates are (0,0)")

    trusted = sum(1 for row in rows if row["可信"] == "True")
    trusted_ext = sum(1 for row in rows if row["可信_扩展"] == "True")
    info.append(f"trusted={trusted} trusted_ext={trusted_ext}")
    asset1_manifest = manifest["assets"]["asset1"]
    if trusted != asset1_manifest["trusted_total"]:
        problems.append(f"trusted={trusted} != manifest {asset1_manifest['trusted_total']}")
    if trusted_ext != asset1_manifest["trusted_ext_total"]:
        problems.append(f"trusted_ext={trusted_ext} != manifest {asset1_manifest['trusted_ext_total']}")

    with review_path.open("r", encoding="utf-8-sig", newline="") as handle:
        review = list(csv.DictReader(handle))
    info.append(f"review rows={len(review)}")
    if len(review) != len(rows) - trusted:
        problems.append(f"review rows={len(review)} != untrusted {len(rows) - trusted}")

    a_sha = sha256(A_ASSET2)
    b_sha = sha256(asset2)
    info.append(f"asset2 sha A={a_sha[:12]} B={b_sha[:12]}")
    if a_sha != b_sha:
        problems.append("asset2 differs from task A asset2")
    if b_sha != manifest["assets"]["asset2"]["sha256"]:
        problems.append("asset2 sha != manifest")

    if sha256(asset1) != asset1_manifest["sha256"]:
        problems.append("asset1 sha != manifest")

    readme_text = readme.read_text(encoding="utf-8")
    for needle in (f"{len(rows):,}", f"{trusted:,}", f"{trusted_ext:,}"):
        if needle not in readme_text:
            problems.append(f"README missing number {needle}")

    # 同址记录共享坐标：抽样 20 个多行地址组
    groups = defaultdict(list)
    for row in rows:
        if row["经度"]:
            groups[(row["区县"], row["名称"])].append(row)
    multi = [value for value in groups.values() if len(value) > 1][:20]
    shared = 0
    for group in multi:
        if len({(row["经度"], row["纬度"]) for row in group}) == 1:
            shared += 1
    info.append(f"same_address_groups_checked={len(multi)} shared_coords={shared}")
    if multi and shared != len(multi):
        problems.append("same-address group coordinates differ")

    print("\n".join(info))
    if problems:
        print("\nPROBLEMS:")
        print("\n".join(f"- {item}" for item in problems))
        return 1
    print("\nOK: 任务 B 外源资产验收通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
