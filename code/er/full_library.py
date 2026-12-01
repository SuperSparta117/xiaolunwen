"""Compatibility facade for the A-task evaluation helpers.

The executable A pipeline now lives in ``er.runner`` / ``er.tasks`` with
``configs/task_a.yaml``. This module only keeps the small helper API used by
``analyze_thresholds.py``, ``ditto_geo_fusion.py`` and ``run_ditto_geo.py`` so
they do not import the old duplicated runner.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

from . import eval as ev

HISTOGRAM_BINS = ev.HISTOGRAM_BINS
SUMMARY_FIELDS = ev.summary_fields(candidate_pool=False)
entity_is_masked = ev.entity_is_masked
threshold_from_histogram = ev.threshold_from_histogram
threshold_from_score_csv = ev.threshold_from_score_csv


def _aggregate_test_scores(
    score_path: Path,
    threshold: float,
    query_output_path: Path,
    rho: float,
    method: str,
    test_ids: Sequence[str],
    gold_by_query: Mapping[str, set[str]],
    candidate_count: int,
) -> dict[str, object]:
    """Legacy A aggregation over a query-major score CSV (delegates to ``er.eval``)."""
    predictions = ev.iter_predictions_from_score_csv(score_path, test_ids, gold_by_query)
    return ev.aggregate_predictions(
        predictions,
        threshold=threshold,
        rho=rho,
        method=method,
        pool_sizes={query_id: candidate_count for query_id in test_ids},
        output_path=query_output_path,
        model_type="rule" if method in {"主字段精确匹配", "TF-IDF-like Cosine"} else "lightgbm",
        candidate_count_per_query=candidate_count,
        query_label_state="complete_positive_set_from_existing_mapping",
        evaluation_label_caveat="conditional_on_current_mapping_completeness",
    )
