"""Shared evaluation helpers for the A/B pipelines.

This module is the single home for pieces that were previously copy-pasted
across ``er.full_library``, ``run_full_library_experiment``, ``run_b_full_experiment``
and ``run_b_full_experiment_v2``:

- deterministic entity-level masking;
- reading pair/score CSV files;
- 20,000-bin validation histograms and threshold selection;
- min-max score normalisation for the baselines;
- set-level aggregation (TP/FP/FN/TN, micro/macro, coverage, false-reject);
- query-set CSV writing and summary rows.
"""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Sequence

import numpy as np

HISTOGRAM_BINS = 20_000

SUMMARY_BASE_FIELDS = [
    "rho",
    "method",
    "model_type",
    "threshold_validation",
    "query_count",
    "candidate_count_per_query",
    "TP",
    "FP",
    "FN",
    "TN",
    "precision",
    "recall",
    "f1",
    "positive_query_count",
    "query_macro_precision",
    "query_macro_recall",
    "query_macro_f1",
    "any_hit_rate",
    "positive_false_reject_rate",
]

QUERY_SET_FIELDS = [
    "rho",
    "method",
    "query_id",
    "gold_candidate_ids",
    "predicted_candidate_ids",
    "prediction_count",
    "gold_count",
    "query_label_state",
]


def summary_fields(*, candidate_pool: bool = False) -> list[str]:
    """Summary header; B inserts a ``candidate_pool`` column before the caveat."""
    fields = list(SUMMARY_BASE_FIELDS)
    if candidate_pool:
        fields.append("candidate_pool")
    fields.append("evaluation_label_caveat")
    return fields


def entity_is_masked(entity_id: str, seed: int, ratio: float) -> bool:
    """Deterministic entity-level mask: same formula for both tasks."""
    return random.Random(f"{seed}:{entity_id}").random() < ratio


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def mask_flags(ids: Iterable[str], seed: int, ratio: float) -> dict[str, bool]:
    return {str(entity_id): entity_is_masked(str(entity_id), seed, ratio) for entity_id in ids}


def threshold_from_histogram(positive: np.ndarray, negative: np.ndarray) -> float:
    total_positive = int(positive.sum())
    if total_positive == 0:
        return 1.0
    # 所有 validation 分数落在同一个桶时没有可区分的工作点；
    # 返回 +inf 让 test 一个都不输出，而不是用“全答”刷出 recall=1。
    occupied = np.flatnonzero(np.asarray(positive) + np.asarray(negative))
    if occupied.size <= 1:
        return float("inf")
    cumulative_positive = np.cumsum(positive[::-1])
    cumulative_negative = np.cumsum(negative[::-1])
    denominator = 2 * cumulative_positive + cumulative_negative + total_positive - cumulative_positive
    f1 = np.divide(
        2 * cumulative_positive,
        denominator,
        out=np.zeros_like(cumulative_positive, dtype=float),
        where=denominator > 0,
    )
    index = int(np.argmax(f1))
    # 最大 F1 切点把 validation 的全部正负例都收进来 = “全答”最优；
    # 这同样是没有区分度的工作点，与单桶一样返回 +inf，避免用全答刷 recall。
    if cumulative_positive[index] == total_positive and cumulative_negative[index] == negative.sum():
        return float("inf")
    return max(0.0, 1.0 - (index + 1) / len(positive))


def histogram_from_scores(
    scores: np.ndarray,
    labels: np.ndarray,
    *,
    bins: int = HISTOGRAM_BINS,
) -> tuple[np.ndarray, np.ndarray]:
    index = np.minimum(bins - 1, (np.asarray(scores) * bins).astype(np.int64))
    labels = np.asarray(labels).astype(bool)
    positive = np.bincount(index[labels], minlength=bins)
    negative = np.bincount(index[~labels], minlength=bins)
    return positive.astype(np.int64), negative.astype(np.int64)


def histogram_from_score_csv(
    path: Path,
    *,
    bins: int = HISTOGRAM_BINS,
    clamp: bool = True,
) -> tuple[np.ndarray, np.ndarray]:
    positive = np.zeros(bins, dtype=np.int64)
    negative = np.zeros(bins, dtype=np.int64)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            probability = float(row["probability"])
            if clamp:
                probability = max(0.0, min(1.0, probability))
            index = min(bins - 1, int(probability * bins))
            if row["label"] == "1":
                positive[index] += 1
            else:
                negative[index] += 1
    return positive, negative


def threshold_from_score_csv(path: Path, *, bins: int = HISTOGRAM_BINS) -> float:
    positive, negative = histogram_from_score_csv(path, bins=bins)
    return threshold_from_histogram(positive, negative)


def normalize_scores(validation: np.ndarray, test: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Validation min-max normalisation applied to both splits (baseline protocol)."""
    low, high = float(validation.min()), float(validation.max())
    if high - low < 1e-9:
        return np.zeros_like(validation), np.zeros_like(test)
    scale = high - low
    return (
        np.clip((validation - low) / scale, 0.0, 1.0),
        np.clip((test - low) / scale, 0.0, 1.0),
    )


def iter_predictions_from_score_csv(
    score_path: Path,
    test_ids: Sequence[str],
    gold_by_query: Mapping[str, set[str]],
) -> Iterator[tuple[str, set[str], list[str], list[float]]]:
    """Stream a query-major score CSV as ``(query_id, gold, candidate_ids, scores)``."""
    test_set = set(test_ids)
    current: str | None = None
    ids: list[str] = []
    scores: list[float] = []
    with score_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            query_id = row["query_id"]
            if query_id not in test_set:
                continue
            if query_id != current:
                if current is not None:
                    yield current, gold_by_query.get(current, set()), ids, scores
                current = query_id
                ids = []
                scores = []
            ids.append(str(row["candidate_id"]))
            scores.append(float(row["probability"]))
    if current is not None:
        yield current, gold_by_query.get(current, set()), ids, scores


def aggregate_predictions(
    predictions: Iterable[tuple[str, set[str], Sequence[str], Sequence[float]]],
    *,
    threshold: float,
    rho: float,
    method: str,
    pool_sizes: Mapping[str, int],
    output_path: Path,
    model_type: str,
    candidate_count_per_query: float,
    query_label_state: str,
    evaluation_label_caveat: str,
    candidate_pool: str | None = None,
) -> dict[str, object]:
    """Set-level aggregation over per-query candidate scores.

    ``predictions`` must yield ``(query_id, gold_ids, candidate_ids, scores)`` with
    one score per candidate id. ``pool_sizes`` gives the candidate-pool size for
    each query (full library or district block) and is used for TN.
    """
    tp = fp = fn = tn = positive_queries = any_hit = false_reject = 0
    macro_precision = macro_recall = macro_f1 = 0.0
    query_count = 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=QUERY_SET_FIELDS)
        writer.writeheader()
        for query_id, gold, candidate_ids, scores in predictions:
            query_count += 1
            predicted = {
                candidate_id
                for candidate_id, score in zip(candidate_ids, scores)
                if float(score) >= threshold
            }
            intersection = gold & predicted
            local_tp = len(intersection)
            local_fp = len(predicted - gold)
            local_fn = len(gold - predicted)
            tp += local_tp
            fp += local_fp
            fn += local_fn
            tn += max(0, int(pool_sizes.get(query_id, len(candidate_ids))) - len(gold) - local_fp)
            if gold:
                positive_queries += 1
                precision = local_tp / len(predicted) if predicted else 0.0
                recall = local_tp / len(gold)
                f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
                macro_precision += precision
                macro_recall += recall
                macro_f1 += f1
                any_hit += bool(intersection)
                false_reject += not bool(predicted)
            writer.writerow(
                {
                    "rho": rho,
                    "method": method,
                    "query_id": query_id,
                    "gold_candidate_ids": json.dumps(sorted(gold), ensure_ascii=False),
                    "predicted_candidate_ids": json.dumps(sorted(predicted), ensure_ascii=False),
                    "prediction_count": len(predicted),
                    "gold_count": len(gold),
                    "query_label_state": query_label_state,
                }
            )

    denominator = max(1, positive_queries)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    row: dict[str, object] = {
        "rho": rho,
        "method": method,
        "model_type": model_type,
        "threshold_validation": threshold,
        "query_count": query_count,
        "candidate_count_per_query": candidate_count_per_query,
        "TP": tp,
        "FP": fp,
        "FN": fn,
        "TN": tn,
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "positive_query_count": positive_queries,
        "query_macro_precision": macro_precision / denominator,
        "query_macro_recall": macro_recall / denominator,
        "query_macro_f1": macro_f1 / denominator,
        "any_hit_rate": any_hit / denominator,
        "positive_false_reject_rate": false_reject / denominator,
    }
    if candidate_pool is not None:
        row["candidate_pool"] = candidate_pool
    row["evaluation_label_caveat"] = evaluation_label_caveat
    return row
