# -*- coding: utf-8 -*-
"""Legacy entry point for Task B baselines (district-blocked pool, YAML driven)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

from er.pipeline_config import load_config  # noqa: E402
from er.runner import run_baselines  # noqa: E402
from er.tasks import load_task  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="任务 B 外部基线（YAML 驱动）")
    parser.add_argument("--methods", default=None)
    parser.add_argument("--ratios", default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--ditto-train-limit", type=int, default=None)
    parser.add_argument("--ditto-query-limit", type=int, default=None)
    args = parser.parse_args()

    cfg = load_config(ROOT / "configs" / "task_b.yaml")
    if args.output_dir:
        cfg["output"]["baseline_dir"] = str(args.output_dir)
    if args.seed is not None:
        cfg["masking"]["seed"] = int(args.seed)
    if args.ditto_train_limit is not None:
        cfg["baselines"]["ditto"]["train_limit"] = int(args.ditto_train_limit)
    if args.ditto_query_limit is not None:
        cfg["baselines"]["ditto"]["query_limit"] = int(args.ditto_query_limit)
    methods = [name.strip() for name in args.methods.split(",") if name.strip()] if args.methods else None
    ratios = tuple(float(value) for value in args.ratios.split(",")) if args.ratios else None
    run_baselines(cfg, load_task(cfg), methods=methods, ratios=ratios)


if __name__ == "__main__":
    main()
