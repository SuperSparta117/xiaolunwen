"""Run a generated tool-based program and evaluate validation/test predictions.

This harness calls the fixed contract ``run(task, split, rho, workdir)``.
It measures wall-clock training/prediction time and computes pair-level
micro P/R/F1 using the validation-selected threshold.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "code"))
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "llm_work" / "deps"))

# pandas is available in the bundled runtime but not always in the project
# interpreter; append that site-packages after the normal paths.
try:
    import pandas  # noqa: F401
except ImportError:
    sys.path.append(
        r"C:\Users\liuming\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Lib\site-packages"
    )

import numpy as np  # noqa: E402

from er import eval as ev  # noqa: E402
from er.pipeline_config import load_config  # noqa: E402
from er.tasks import load_task  # noqa: E402

TASK_CONFIG = {"A": PROJECT_ROOT / "configs/task_a.yaml", "B": PROJECT_ROOT / "configs/task_b.yaml"}


def _task(task: str):
    return load_task(load_config(TASK_CONFIG[task.upper()]))


def _load_module(code: Path, name: str):
    spec = importlib.util.spec_from_file_location(f"generated_{name}", code)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    if not hasattr(module, "run"):
        raise SystemExit("generated module has no run()")
    return module


def _read_predictions(path: Path):
    import pandas as pd

    df = pd.read_csv(path, dtype={"query_id": str, "candidate_id": str})
    if list(df.columns) != ["query_id", "candidate_id", "probability"]:
        raise SystemExit(f"unexpected columns: {list(df.columns)}")
    df["query_id"] = df["query_id"].astype(str)
    df["candidate_id"] = df["candidate_id"].astype(str)
    df["probability"] = pd.to_numeric(df["probability"], errors="coerce")
    if df["probability"].isna().any():
        raise SystemExit("non-numeric probabilities")
    if df.duplicated(["query_id", "candidate_id"]).any():
        raise SystemExit("duplicate query_id/candidate_id rows")
    return df


def _score_df(task_obj, split: str, df):
    import pandas as pd

    query_ids = list(task_obj.validation_ids if split == "validation" else task_obj.test_ids)
    query_set = set(str(q) for q in query_ids)
    if not set(df["query_id"]).issubset(query_set):
        raise SystemExit(f"{split} predictions contain queries outside split")
    # Expected candidate coverage.
    expected = 0
    for qid in query_ids:
        expected += len(task_obj.pool_indices(str(qid)))
    if len(df) != expected:
        raise SystemExit(f"{split} row count mismatch: got {len(df)}, expected {expected}")
    gold_rows = []
    for qid in query_ids:
        for cid in task_obj.gold.get(str(qid), set()):
            gold_rows.append((str(qid), str(cid)))
    gold_df = pd.DataFrame(gold_rows, columns=["query_id", "candidate_id"])
    gold_df["is_gold"] = 1
    merged = df.merge(gold_df, on=["query_id", "candidate_id"], how="left")
    merged["is_gold"] = merged["is_gold"].fillna(0).astype(int)
    return merged


def _metrics(merged, threshold: float) -> dict[str, Any]:
    pred = merged["probability"].to_numpy(dtype=float) >= threshold
    y = merged["is_gold"].to_numpy(dtype=int) == 1
    tp = int(np.sum(pred & y))
    fp = int(np.sum(pred & ~y))
    fn = int(np.sum(~pred & y))
    tn = int(np.sum(~pred & ~y))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "threshold": float(threshold), "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "precision": precision, "recall": recall, "f1": f1,
        "predicted_positive": int(tp + fp),
        "gold_positive": int(tp + fn),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=["A", "B"], required=True)
    parser.add_argument("--code", required=True, type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--rho", type=float, action="append", default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    rhos = args.rho if args.rho else [0.0, 0.3, 0.6, 1.0]
    out_dir = args.out or (PROJECT_ROOT / ".audit_work/llm_exp/tool_generation_eval" / args.name)
    out_dir.mkdir(parents=True, exist_ok=True)
    task_obj = _task(args.task)
    module = _load_module(args.code, args.name)
    summary = []
    for rho in rhos:
        merged_val = None
        val_time = None
        val_path = None
        val_error = None
        try:
            started = time.time()
            val_path = Path(module.run(args.task, "validation", rho, str(out_dir / f"work_{rho}")))
            val_time = time.time() - started
            merged_val = _score_df(task_obj, "validation", _read_predictions(val_path))
            positive, negative = ev.histogram_from_scores(
                merged_val["probability"].to_numpy(dtype=float),
                merged_val["is_gold"].to_numpy(dtype=np.int8),
                bins=20000,
            )
            threshold = ev.threshold_from_histogram(positive, negative)
        except Exception as exc:
            val_error = f"{type(exc).__name__}: {exc}"
            threshold = None

        test_time = None
        test_metrics = None
        test_error = None
        test_path = None
        try:
            started = time.time()
            test_path = Path(module.run(args.task, "test", rho, str(out_dir / f"work_{rho}")))
            test_time = time.time() - started
            merged_test = _score_df(task_obj, "test", _read_predictions(test_path))
            if threshold is None:
                raise RuntimeError(f"validation failed: {val_error}")
            test_metrics = _metrics(merged_test, threshold)
        except Exception as exc:
            test_error = f"{type(exc).__name__}: {exc}"

        row = {
            "task": args.task, "name": args.name, "rho": rho,
            "validation_seconds": val_time, "test_seconds": test_time,
            "validation_error": val_error, "test_error": test_error,
            "validation_predictions": str(val_path) if val_path else None,
            "test_predictions": str(test_path) if test_path else None,
            "test_metrics": test_metrics,
        }
        summary.append(row)
        print(json.dumps(row, ensure_ascii=False, indent=2), flush=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", out_dir / "summary.json", flush=True)


if __name__ == "__main__":
    main()
