# -*- coding: utf-8 -*-
"""任务 B 的 Full Model / 消融全候选池实验（区县阻断候选池）。

复用任务 A 的：
- 16 维特征顺序 ``er.experiments.FEATURES`` 与 ``vector`` 的开关语义；
- LightGBM 训练函数 ``er.lightgbm_model.train_lightgbm``；
- validation 直方图阈值 ``er.full_library.threshold_from_histogram``；
- 主对比/消融的方法清单与指标口径。

与 A 的差异（B 数据形态决定）：
- 候选池按区县阻断：每个 query 只对“同区县”的奥格记录打分（平均 ~685 条）；
  金标准 100% 同区县，因此候选召回率 100%；
- B 没有小区名：``name`` = 房屋地址，``address`` = 空，address_similarity 恒 0；
- 名称遮蔽同时作用于 name_exact / name_similarity，与 A 的实体级遮蔽规则一致。

输出：code/b_results_v1/
- full_candidate_comparison.csv（5 配置 × 4 rho）
- query_sets/rho_{rho}_{method}.csv
- manifest.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "数据"
sys.path.insert(0, str(ROOT / "code"))

from er.b_data import B_WORKBOOK, B_POI, B_FEATURE_FIELDS, build_records, read_workbook  # noqa: E402
from er.experiments import FEATURES, _float  # noqa: E402
from er.full_library import threshold_from_histogram  # noqa: E402
from er.geo import haversine_m  # noqa: E402
from er.geo_asset import _area_equivalent  # noqa: E402
from er.lightgbm_model import NativeLightGBMModel, train_lightgbm  # noqa: E402
from er.normalize import normalize_name, street_key, tokens  # noqa: E402
from er.training_data import FEATURE_FIELDS  # noqa: E402

ASSET_DIR = ROOT / "code" / "b_assets_v1"
OUT_DIR = ROOT / "code" / "b_results_v2"
HISTOGRAM_BINS = 20_000

STRUCTURE_FEATURES = [
    "year_match", "floors_match", "manager_match", "builder_match", "owner_match", "status_match",
]
B_FEATURES = FEATURES + STRUCTURE_FEATURES

METHODS = [
    ("Full Model + structure", True, True, True, True, True, None),
    ("E1 remove admin center", True, True, True, False, True, None),
    ("E2 remove POI", False, True, True, True, True, None),
    ("E3 remove structure", True, True, True, True, False, None),
    ("E4b 全特征关闭", False, False, False, False, False, None),
]

SUMMARY_FIELDS = [
    "rho", "method", "model_type", "threshold_validation", "query_count",
    "candidate_count_per_query", "TP", "FP", "FN", "TN", "precision", "recall",
    "f1", "positive_query_count", "query_macro_precision", "query_macro_recall",
    "query_macro_f1", "any_hit_rate", "positive_false_reject_rate",
    "candidate_pool", "evaluation_label_caveat",
]


def entity_is_masked(entity_id: str, seed: int, ratio: float) -> bool:
    return random.Random(f"{seed}:{entity_id}").random() < ratio


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class Context:
    def __init__(self) -> None:
        rows = read_workbook()
        self.queries, self.candidates, self.gold, self.stats = build_records(rows)
        self.split = json.loads((ASSET_DIR / "split_manifest.json").read_text(encoding="utf-8"))
        self.query_splits = self.split["query_splits"]
        self.candidate_splits = self.split["candidate_splits"]
        self.block_by_area: dict[str, list[dict]] = defaultdict(list)
        for candidate in self.candidates:
            self.block_by_area[candidate["area"]].append(candidate)
        self.candidate_pos = {candidate["id"]: index for index, candidate in enumerate(self.candidates)}

        self.pre: dict[str, dict] = {}
        for record in list(self.queries.values()) + self.candidates:
            name_norm = normalize_name(record.get("name"))
            point = None
            if record.get("coords_trust") and record.get("lng") is not None and record.get("lat") is not None:
                point = (float(record["lng"]), float(record["lat"]))
            admin_point = None
            if record.get("admin_resolved") and record.get("admin_lng") is not None:
                admin_point = (float(record["admin_lng"]), float(record["admin_lat"]))
            self.pre[record["id"]] = {
                "name": name_norm,
                "tokens": tokens(name_norm),
                "street": street_key(record.get("street")),
                "type": record.get("type", ""),
                "point": point,
                "trust": bool(record.get("coords_trust")),
                "poi_district": record.get("poi_district", ""),
                "admin_point": admin_point,
                "admin_unit": record.get("admin_unit_id"),
                "year": record.get("year", ""),
                "floors": record.get("floors", ""),
                "manager": record.get("manager", ""),
                "builder": record.get("builder", ""),
                "owner": record.get("owner", ""),
                "status": record.get("status", ""),
            }

        self.validation_ids = sorted(qid for qid, part in self.query_splits.items() if part == "validation" and qid in self.gold)
        self.test_ids = sorted(qid for qid, part in self.query_splits.items() if part == "test" and qid in self.gold)

    def block(self, query_id: str) -> list[dict]:
        return self.block_by_area[self.queries[query_id]["area"]]


def _raw_features(ctx: Context, query_id: str, candidate: dict) -> list[float]:
    q = ctx.pre[query_id]
    c = ctx.pre[candidate["id"]]
    same_name = bool(q["name"] and q["name"] == c["name"])
    if same_name:
        name_sim = 1.0
    elif q["tokens"] and c["tokens"]:
        name_sim = len(q["tokens"] & c["tokens"]) / (len(q["tokens"] | c["tokens"]) or 1)
    else:
        name_sim = 0.0
    area_match = 1.0 if _area_equivalent(ctx.queries[query_id].get("area"), candidate.get("area")) else 0.0
    street_match = 1.0 if (q["street"] and q["street"] == c["street"]) else 0.0
    distance = haversine_m(q["point"], c["point"])
    coords_available = 1.0 if distance is not None else 0.0
    trust_both = 1.0 if (q["trust"] and c["trust"]) else 0.0
    poi_distance = min(distance / 2000.0, 10.0) if distance is not None else 0.0
    poi_district = 1.0 if _area_equivalent(q["poi_district"], c["poi_district"]) else 0.0
    type_match = 1.0 if (q["type"] and q["type"] == c["type"]) else 0.0
    admin_distance = haversine_m(q["admin_point"], c["admin_point"])
    admin_scaled = -1.0 if admin_distance is None else min(admin_distance / 2000.0, 10.0)
    admin_same = 1.0 if (q["admin_unit"] and q["admin_unit"] == c["admin_unit"]) else 0.0
    return [
        float(same_name), name_sim, 0.0, area_match, street_match,
        coords_available, trust_both, poi_distance,
        1.0 if distance is not None and distance < 100 else 0.0,
        1.0 if distance is not None and 100 <= distance < 300 else 0.0,
        1.0 if distance is not None and 300 <= distance < 1000 else 0.0,
        1.0 if distance is not None and distance >= 1000 else 0.0,
        poi_district, type_match, admin_scaled, admin_same,
        1.0 if (q["year"] and q["year"] == c["year"]) else 0.0,
        1.0 if (q["floors"] and q["floors"] == c["floors"]) else 0.0,
        1.0 if (q["manager"] and q["manager"] == c["manager"]) else 0.0,
        1.0 if (q["builder"] and q["builder"] == c["builder"]) else 0.0,
        1.0 if (q["owner"] and q["owner"] == c["owner"]) else 0.0,
        1.0 if (q["status"] and q["status"] == c["status"]) else 0.0,
    ]


def build_matrix(ctx: Context, ids: list[str]) -> dict[str, object]:
    total = sum(len(ctx.block(query_id)) for query_id in ids)
    x = np.empty((total, len(B_FEATURES)), dtype=np.float32)
    labels = np.empty(total, dtype=np.int8)
    qidx = np.empty(total, dtype=np.int32)
    cidx = np.empty(total, dtype=np.int32)
    spans: list[tuple[str, int, int]] = []
    offset = 0
    for query_index, query_id in enumerate(ids):
        block = ctx.block(query_id)
        start = offset
        gold_id = ctx.gold[query_id]
        for candidate in block:
            x[offset] = _raw_features(ctx, query_id, candidate)
            labels[offset] = 1 if candidate["id"] == gold_id else 0
            qidx[offset] = query_index
            cidx[offset] = ctx.candidate_pos[candidate["id"]]
            offset += 1
        spans.append((query_id, start, offset))
    return {"x": x, "labels": labels, "spans": spans, "qidx": qidx, "cidx": cidx}


def apply_flags(matrix: dict[str, object], *, use_poi: bool, use_text: bool, use_admin_center: bool,
                use_structure: bool, mask_q: dict[str, bool], mask_c: dict[str, bool], ctx: Context) -> np.ndarray:
    x = np.array(matrix["x"], dtype=np.float32, copy=True)  # type: ignore[arg-type]
    if not use_poi:
        for index, field in enumerate(FEATURES):
            if field.startswith("poi_") or field == "coords_trust_both":
                x[:, index] = 0.0
    if not use_text:
        for index, field in enumerate(FEATURES):
            if field in {"name_exact", "name_similarity", "address_similarity", "street_match", "type_match"}:
                x[:, index] = 0.0
    if not use_admin_center:
        x[:, FEATURES.index("admin_center_distance_m")] = 0.0
        x[:, FEATURES.index("admin_center_same")] = 0.0
    if not use_structure:
        x[:, len(FEATURES):] = 0.0
    qidx = matrix["qidx"]  # type: ignore[assignment]
    cidx = matrix["cidx"]  # type: ignore[assignment]
    query_ids = [span[0] for span in matrix["spans"]]  # type: ignore[index]
    q_mask = np.asarray([mask_q[qid] for qid in query_ids], dtype=bool)
    c_mask = np.asarray([mask_c[candidate["id"]] for candidate in ctx.candidates], dtype=bool)
    masked = q_mask[qidx] | c_mask[cidx]
    if masked.any():
        x[masked, 0] = 0.0
        x[masked, 1] = 0.0
    return x


def predict_scores(model, x: np.ndarray, rule: str | None) -> np.ndarray:
    if rule == "exact":
        return x[:, 0].astype(np.float64)
    probabilities = model.predict_proba(x)
    return np.asarray([row[1] for row in probabilities], dtype=np.float64)


def threshold_from_matrix(scores: np.ndarray, labels: np.ndarray) -> float:
    index = np.minimum(HISTOGRAM_BINS - 1, (scores * HISTOGRAM_BINS).astype(np.int64))
    positive = np.bincount(index[labels == 1], minlength=HISTOGRAM_BINS)
    negative = np.bincount(index[labels == 0], minlength=HISTOGRAM_BINS)
    return threshold_from_histogram(positive, negative)


def aggregate(ctx: Context, ids: list[str], scores: np.ndarray, matrix: dict[str, object],
              threshold: float, rho: float, method: str, query_output: Path, block_sizes: list[int]) -> dict[str, object]:
    tp = fp = fn = tn = positive_queries = any_hit = false_reject = 0
    macro_p = macro_r = macro_f = 0.0
    with query_output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "rho", "method", "query_id", "gold_candidate_ids", "predicted_candidate_ids",
            "prediction_count", "gold_count", "query_label_state",
        ])
        writer.writeheader()
        for query_id, start, end in matrix["spans"]:  # type: ignore[index]
            block = ctx.block(query_id)
            predicted = {block[i - start]["id"] for i, score in enumerate(scores[start:end], start) if score >= threshold}
            gold = {ctx.gold[query_id]}
            local_tp = len(gold & predicted)
            local_fp = len(predicted - gold)
            local_fn = len(gold - predicted)
            tp += local_tp; fp += local_fp; fn += local_fn
            tn += max(0, len(block) - len(gold) - local_fp)
            positive = bool(gold)
            if positive:
                positive_queries += 1
                precision = local_tp / len(predicted) if predicted else 0.0
                recall = local_tp / len(gold)
                f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
                macro_p += precision; macro_r += recall; macro_f += f1
                any_hit += bool(gold & predicted)
                false_reject += not bool(predicted)
            writer.writerow({
                "rho": rho, "method": method, "query_id": query_id,
                "gold_candidate_ids": json.dumps(sorted(gold), ensure_ascii=False),
                "predicted_candidate_ids": json.dumps(sorted(predicted), ensure_ascii=False),
                "prediction_count": len(predicted), "gold_count": len(gold),
                "query_label_state": "complete_positive_set_from_gold_row",
            })
    denominator = max(1, positive_queries)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "rho": rho, "method": method,
        "model_type": "rule" if method == "主字段精确匹配" else "lightgbm",
        "threshold_validation": threshold, "query_count": len(ids),
        "candidate_count_per_query": round(sum(block_sizes) / max(1, len(block_sizes)), 2),
        "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "precision": precision, "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "positive_query_count": positive_queries,
        "query_macro_precision": macro_p / denominator,
        "query_macro_recall": macro_r / denominator,
        "query_macro_f1": macro_f / denominator,
        "any_hit_rate": any_hit / denominator,
        "positive_false_reject_rate": false_reject / denominator,
        "candidate_pool": "district_block",
        "evaluation_label_caveat": "gold_is_1to1_row_pair; non-gold candidates in same district treated as negatives",
    }


def mask_pairs(pairs: list[dict[str, str]], mask_q: dict[str, bool], mask_c: dict[str, bool]) -> list[dict[str, str]]:
    masked_pairs = []
    for row in pairs:
        masked = mask_q.get(row["query_id"], False) or mask_c.get(row["candidate_id"], False)
        masked_pairs.append({**row, "name_exact": "0" if masked else row["name_exact"],
                             "name_similarity": "0" if masked else row["name_similarity"]})
    return masked_pairs


def b_vector(row: dict[str, str], *, use_poi: bool, use_text: bool, use_admin_center: bool, use_structure: bool) -> list[float]:
    from er.experiments import vector

    base = vector(row, use_poi=use_poi, use_text=use_text, use_admin_center=use_admin_center)
    if use_structure:
        base.extend(_float(row.get(field)) for field in STRUCTURE_FEATURES)
    else:
        base.extend(0.0 for _ in STRUCTURE_FEATURES)
    return base


def train_b_lightgbm(train_rows: list[dict[str, str]], validation_rows: list[dict[str, str]], *,
                     use_poi: bool, use_text: bool, use_admin_center: bool, use_structure: bool,
                     seed: int = 42) -> NativeLightGBMModel:
    import lightgbm as lgb

    x_train = np.asarray([
        b_vector(row, use_poi=use_poi, use_text=use_text, use_admin_center=use_admin_center, use_structure=use_structure)
        for row in train_rows
    ], dtype=float)
    y_train = np.asarray([_float(row.get("label")) for row in train_rows], dtype=float)
    x_valid = np.asarray([
        b_vector(row, use_poi=use_poi, use_text=use_text, use_admin_center=use_admin_center, use_structure=use_structure)
        for row in validation_rows
    ], dtype=float)
    y_valid = np.asarray([_float(row.get("label")) for row in validation_rows], dtype=float)
    train_set = lgb.Dataset(x_train, label=y_train, feature_name=B_FEATURES, free_raw_data=False)
    valid_set = lgb.Dataset(x_valid, label=y_valid, feature_name=B_FEATURES, reference=train_set, free_raw_data=False)
    params = {
        "objective": "binary",
        "metric": "binary_logloss",
        "learning_rate": 0.04,
        "num_leaves": 31,
        "min_child_samples": 20,
        "feature_fraction": 0.9,
        "bagging_fraction": 0.9,
        "bagging_freq": 1,
        "seed": seed,
        "feature_fraction_seed": seed,
        "bagging_seed": seed,
        "data_random_seed": seed,
        "verbosity": -1,
        "num_threads": 1,
    }
    booster = lgb.train(
        params, train_set, num_boost_round=300,
        valid_sets=[valid_set], valid_names=["validation"],
        callbacks=[lgb.early_stopping(30, verbose=False)],
    )
    return NativeLightGBMModel(booster)


def main() -> None:
    parser = argparse.ArgumentParser(description="任务 B Full Model / 消融（区县阻断候选池）")
    parser.add_argument("--ratios", type=str, default="0,0.3,0.6,1.0")
    parser.add_argument("--methods", type=str, default="", help="逗号分隔的方法名；空=全部")
    parser.add_argument("--output-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    ratios = tuple(float(value) for value in args.ratios.split(","))
    methods = [method for method in METHODS if not args.methods or method[0] in args.methods.split(",")]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "query_sets").mkdir(parents=True, exist_ok=True)

    ctx = Context()
    print(f"[b] queries={len(ctx.queries)} candidates={len(ctx.candidates)} validation={len(ctx.validation_ids)} test={len(ctx.test_ids)}", flush=True)
    train_pairs = read_rows(ASSET_DIR / "pairs_train.csv")
    validation_pairs = read_rows(ASSET_DIR / "pairs_validation.csv")
    print(f"[b] pairs train={len(train_pairs)} validation={len(validation_pairs)}", flush=True)

    validation_matrix = build_matrix(ctx, ctx.validation_ids)
    test_matrix = build_matrix(ctx, ctx.test_ids)
    block_sizes = [len(ctx.block(qid)) for qid in ctx.test_ids]
    print(f"[b] matrices validation={validation_matrix['x'].shape} test={test_matrix['x'].shape}", flush=True)

    comparison_path = args.output_dir / "full_candidate_comparison.csv"
    with comparison_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for rho in ratios:
            mask_q = {qid: entity_is_masked(qid, args.seed, rho) for qid in ctx.queries}
            mask_c = {candidate["id"]: entity_is_masked(candidate["id"], args.seed, rho) for candidate in ctx.candidates}
            masked_train = mask_pairs(train_pairs, mask_q, mask_c)
            masked_validation = mask_pairs(validation_pairs, mask_q, mask_c)
            for method, use_poi, use_admin, use_text, use_admin_center, use_structure, rule in methods:
                print(f"[b2] rho={rho} method={method} train...", flush=True)
                model = train_b_lightgbm(
                    masked_train, masked_validation,
                    use_poi=use_poi, use_text=use_text, use_admin_center=use_admin_center,
                    use_structure=use_structure, seed=args.seed,
                )
                x_validation = apply_flags(
                    validation_matrix, use_poi=use_poi, use_text=use_text,
                    use_admin_center=use_admin_center, use_structure=use_structure,
                    mask_q=mask_q, mask_c=mask_c, ctx=ctx,
                )
                scores_validation = predict_scores(model, x_validation, rule)
                threshold = threshold_from_matrix(scores_validation, validation_matrix["labels"])  # type: ignore[arg-type]
                x_test = apply_flags(
                    test_matrix, use_poi=use_poi, use_text=use_text,
                    use_admin_center=use_admin_center, use_structure=use_structure,
                    mask_q=mask_q, mask_c=mask_c, ctx=ctx,
                )
                scores_test = predict_scores(model, x_test, rule)
                safe = method.replace(" ", "_").replace("/", "_")
                row = aggregate(
                    ctx, ctx.test_ids, scores_test, test_matrix, threshold, rho, method,
                    args.output_dir / "query_sets" / f"rho_{rho:g}_{safe}.csv", block_sizes,
                )
                writer.writerow(row)
                handle.flush()
                print(f"[b] rho={rho} {method} F1={row['f1']:.4f} P={row['precision']:.4f} R={row['recall']:.4f} tau={threshold:.4f}", flush=True)
                del model, x_validation, scores_validation, x_test, scores_test

    manifest = {
        "task_id": "B", "protocol": "district_block_candidate_pool",
        "candidate_pool": "same 区县 as query; gold 100% same 区县 -> candidate recall 100%",
        "features": B_FEATURES, "methods": [method[0] for method in methods],
        "ratios": list(ratios), "seed": args.seed, "split_seed": ctx.split["seed"],
        "query_counts": {"validation": len(ctx.validation_ids), "test": len(ctx.test_ids)},
        "block_size": {"mean": round(sum(block_sizes) / max(1, len(block_sizes)), 2),
                       "min": min(block_sizes) if block_sizes else 0,
                       "max": max(block_sizes) if block_sizes else 0},
        "data": {
            "workbook_sha256": hashlib.sha256(B_WORKBOOK.read_bytes()).hexdigest(),
            "poi_sha256": hashlib.sha256(B_POI.read_bytes()).hexdigest(),
            "pairs_train_rows": len(train_pairs),
            "pairs_validation_rows": len(validation_pairs),
        },
        "caveats": [
            "B 的 POI 坐标由房屋地址地理编码得到；rho>0 时坐标保留地址的数值副本，名称遮蔽结果应解释为压力测试，不是纯名称缺失鲁棒性。",
            "候选池是区县阻断，不是 28,101×28,101 全库；跨区县候选被阻断，金标准 100% 同区县。",
            "B 没有独立小区名，name=房屋地址，address=空，address_similarity 恒 0。",
        ],
    }
    (args.output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[b] done {comparison_path}", flush=True)


if __name__ == "__main__":
    main()
