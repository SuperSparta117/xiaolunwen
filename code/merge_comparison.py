# -*- coding: utf-8 -*-
"""Merge the Task A main comparison and baseline comparison (YAML driven)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

from er.pipeline_config import load_config  # noqa: E402
from er.runner import merge_comparisons  # noqa: E402


def main() -> None:
    cfg = load_config(ROOT / "configs" / "task_a.yaml")
    main_csv = Path(cfg["output"]["dir"]) / cfg["output"]["comparison"]
    baseline_csv = Path(cfg["output"]["baseline_dir"]) / "baseline_comparison.csv"
    output = Path(cfg["output"]["merged"])
    order = cfg["output"].get("merge_order") or [model["name"] for model in cfg["models"]]
    merge_comparisons(main_csv, baseline_csv, output, order)
    print(f"merged -> {output}")


if __name__ == "__main__":
    main()
