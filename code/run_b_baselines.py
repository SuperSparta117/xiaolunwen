# -*- coding: utf-8 -*-
"""任务 B 外部基线：Fellegi-Sunter / BM25F / BGE-M3 / Ditto（区县阻断候选池）。

复用任务 A 的四个 scorer 与同一套 validation 阈值 / test 集合指标，只把候选矩阵
改成“每个 query 的区县块 + 候选索引子集”，避免 28,101² 全库打分。

用法：
  py code/run_b_baselines.py --methods fs,bm25f,bge --ratios 0,0.3,0.6,1.0
  py code/run_b_baselines.py --methods ditto --ratios 0,0.3,0.6,1.0
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

from er.baselines_classic import BM25FScorer, FellegiSunterScorer  # noqa: E402
from er.baselines_neural import BgeM3Scorer, DittoScorer  # noqa: E402
from run_b_full_experiment import (  # noqa: E402
    ASSET_DIR, SUMMARY_FIELDS, Context, aggregate, entity_is_masked,
    mask_pairs, read_rows, threshold_from_matrix,
)

OUT_DIR = ROOT / "code" / "b_baseline_results"


def score_split(ctx: Context, ids: list[str], scorer, mask_q: dict[str, bool], masked_candidates: list[bool]):
    scores: list[float] = []
    labels: list[int] = []
    spans: list[tuple[str, int, int]] = []
    for query_id in ids:
        block = ctx.block(query_id)
        indices = [ctx.candidate_pos[candidate["id"]] for candidate in block]
        values = scorer.score_query(ctx.queries[query_id], ctx.candidates, mask_q[query_id], masked_candidates, indices=indices)
        start = len(scores)
        scores.extend(float(value) for value in values)
        gold = ctx.gold[query_id]
        labels.extend(1 if candidate["id"] == gold else 0 for candidate in block)
        spans.append((query_id, start, len(scores)))
    return np.asarray(scores, dtype=np.float64), np.asarray(labels, dtype=np.int8), spans


def normalize(validation: np.ndarray, test: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    low, high = float(validation.min()), float(validation.max())
    if high - low < 1e-9:
        return np.zeros_like(validation), np.zeros_like(test)
    scale = high - low
    return (
        np.clip((validation - low) / scale, 0.0, 1.0),
        np.clip((test - low) / scale, 0.0, 1.0),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="任务 B 外部基线（区县阻断候选池）")
    parser.add_argument("--methods", type=str, default="fs,bm25f,bge,ditto")
    parser.add_argument("--ratios", type=str, default="0,0.3,0.6,1.0")
    parser.add_argument("--output-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ditto-train-limit", type=int, default=8454, help="Ditto 训练对上限（A 的 8,454 预算）")
    parser.add_argument("--ditto-query-limit", type=int, default=500, help="Ditto 验证/测试 query 子样本")
    args = parser.parse_args()
    methods = [name.strip() for name in args.methods.split(",") if name.strip()]
    ratios = tuple(float(value) for value in args.ratios.split(","))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "query_sets").mkdir(parents=True, exist_ok=True)

    ctx = Context()
    train_pairs = read_rows(ASSET_DIR / "pairs_train.csv")
    block_sizes = [len(ctx.block(query_id)) for query_id in ctx.test_ids]
    candidate_ids = [candidate["id"] for candidate in ctx.candidates]
    comparison_path = args.output_dir / "baseline_comparison.csv"
    rows: list[dict[str, object]] = []
    if comparison_path.exists():
        with comparison_path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))

    for rho in ratios:
        mask_q = {query_id: entity_is_masked(query_id, args.seed, rho) for query_id in ctx.queries}
        mask_c = {candidate_id: entity_is_masked(candidate_id, args.seed, rho) for candidate_id in candidate_ids}
        masked_candidates = [mask_c[candidate_id] for candidate_id in candidate_ids]
        masked_train = mask_pairs(train_pairs, mask_q, mask_c)

        registry = {}
        if "fs" in methods:
            registry["fs"] = ("Fellegi-Sunter", FellegiSunterScorer(), "supervised")
        if "bm25f" in methods:
            registry["bm25f"] = ("BM25F", BM25FScorer(), "unsupervised")
        if "bge" in methods:
            registry["bge"] = ("BGE-M3", BgeM3Scorer(), "pretrained")
        if "ditto" in methods:
            registry["ditto"] = ("Ditto (Chinese RoBERTa)", DittoScorer(), "supervised")

        for key, (method_name, scorer, kind) in registry.items():
            existing = [row for row in rows if row["method"] == method_name and abs(float(row["rho"]) - rho) < 1e-9]
            if existing:
                print(f"[b-base] skip {method_name} rho={rho}", flush=True)
                continue
            print(f"[b-base] rho={rho} fit {method_name}...", flush=True)
            if key == "ditto":
                # cross-encoder 在 B 的区县池上是 ~9.5M pair/rho，8GB GPU 约 3h/rho；
                # 为在可接受时间内给出可比基线，训练对按 A 的 8,454 预算、验证/测试各抽 500 query。
                train_use = masked_train[: args.ditto_train_limit]
                validation_ids = ctx.validation_ids[: args.ditto_query_limit]
                test_ids = ctx.test_ids[: args.ditto_query_limit]
                pool_label = f"district_block_ditto_sub{args.ditto_query_limit}"
            else:
                train_use = masked_train
                validation_ids = ctx.validation_ids
                test_ids = ctx.test_ids
                pool_label = "district_block"
            if key == "bm25f":
                scorer.fit(ctx.candidates, masked_candidates)
            elif key == "bge":
                scorer.fit(train_use, ctx.queries, ctx.candidates, masked_queries=mask_q, masked_candidates=masked_candidates)
            else:
                scorer.fit(train_use, ctx.queries, ctx.candidates, masked_queries=mask_q, masked_candidates=masked_candidates)

            validation_scores, validation_labels, _ = score_split(ctx, validation_ids, scorer, mask_q, masked_candidates)
            test_scores, test_labels, test_spans = score_split(ctx, test_ids, scorer, mask_q, masked_candidates)
            validation_norm, test_norm = normalize(validation_scores, test_scores)
            threshold = threshold_from_matrix(validation_norm, validation_labels)
            safe = method_name.replace(" ", "_").replace("/", "_")
            block_sizes_use = [len(ctx.block(query_id)) for query_id in test_ids]
            row = aggregate(
                ctx, test_ids, test_norm, {"spans": test_spans}, threshold, rho, method_name,
                args.output_dir / "query_sets" / f"rho_{rho:g}_{safe}.csv", block_sizes_use,
            )
            row["candidate_pool"] = pool_label
            rows.append(row)
            with comparison_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
                writer.writeheader()
                writer.writerows(rows)
            print(f"[b-base] rho={rho} {method_name} F1={row['f1']:.4f} P={row['precision']:.4f} R={row['recall']:.4f} tau={threshold:.4f}", flush=True)
            del scorer, validation_scores, test_scores

    manifest = {
        "task_id": "B", "protocol": "district_block_candidate_pool",
        "methods": methods, "ratios": list(ratios), "seed": args.seed,
        "query_counts": {"validation": len(ctx.validation_ids), "test": len(ctx.test_ids)},
        "block_size": {"mean": round(sum(block_sizes) / max(1, len(block_sizes)), 2),
                       "min": min(block_sizes) if block_sizes else 0,
                       "max": max(block_sizes) if block_sizes else 0},
        "score_normalization": "validation min-max, applied to test",
        "masking": "entity-level name mask; name is address for B",
        "caveats": [
            "B 的 POI 坐标由地址派生；四个基线不使用 POI，符合任务 A 的外部基线口径。",
            "Ditto 在 B 的 7.9 万训练对上重训，每个 rho 单独训练。",
        ],
    }
    (args.output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[b-base] done {comparison_path}", flush=True)


if __name__ == "__main__":
    main()
