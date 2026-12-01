# -*- coding: utf-8 -*-
"""Legacy entry point for the Task A external baselines (YAML driven)."""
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
    parser = argparse.ArgumentParser(description="全库协议下运行新增基线（YAML 驱动）")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--methods", default=None)
    parser.add_argument("--ratios", default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--split-seed", type=int, default=None)
    args = parser.parse_args()

    cfg = load_config(ROOT / "configs" / "task_a.yaml")
    if args.data_dir:
        cfg["data"]["assets_dir"] = str(args.data_dir)
        cfg["data"]["split_manifest"] = str(args.data_dir.parent / "split_manifest_full" / "split_manifest.json")
    if args.output_dir:
        cfg["output"]["baseline_dir"] = str(args.output_dir)
    if args.seed is not None:
        cfg["masking"]["seed"] = int(args.seed)
    if args.split_seed is not None:
        cfg["data"]["split_seed"] = int(args.split_seed)
    methods = [name.strip() for name in args.methods.split(",") if name.strip()] if args.methods else None
    ratios = tuple(float(value) for value in args.ratios.split(",")) if args.ratios else None
    run_baselines(cfg, load_task(cfg), methods=methods, ratios=ratios)


if __name__ == "__main__":
    main()
