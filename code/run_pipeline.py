# -*- coding: utf-8 -*-
"""Unified YAML-driven runner for Task A / Task B.

Examples:
    py code/run_pipeline.py --config configs/task_a.yaml
    py code/run_pipeline.py --config configs/task_b.yaml --stages main
    py code/run_pipeline.py --config configs/task_a.yaml --stages baselines --methods fs,bm25f
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

from er.assets import build_assets  # noqa: E402
from er.pipeline_config import load_config  # noqa: E402
from er.runner import merge_comparisons, run_baselines, run_main  # noqa: E402
from er.tasks import load_task  # noqa: E402


def _ratios(value: str | None) -> tuple[float, ...] | None:
    if not value:
        return None
    return tuple(float(item) for item in value.split(",") if item.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="YAML-driven A/B pipeline")
    parser.add_argument("--config", required=True, type=Path, help="task YAML (configs/task_a.yaml, configs/task_b.yaml)")
    parser.add_argument("--stages", default="all", help="comma list: assets,main,baselines,merge (default main+baselines+merge)")
    parser.add_argument("--ratios", default=None, help="override masking ratios, e.g. 0,0.6")
    parser.add_argument("--models", default=None, help="comma list of model names (main stage)")
    parser.add_argument("--methods", default=None, help="comma list of baseline keys: fs,bm25f,bge,ditto")
    parser.add_argument("--output-dir", default=None, type=Path, help="override output.dir")
    parser.add_argument("--baseline-dir", default=None, type=Path, help="override output.baseline_dir")
    parser.add_argument("--seed", default=None, type=int, help="override masking seed")
    args = parser.parse_args()

    cfg = load_config(args.config)
    if args.output_dir:
        cfg["output"]["dir"] = str(args.output_dir)
    if args.baseline_dir:
        cfg["output"]["baseline_dir"] = str(args.baseline_dir)
    if args.seed is not None:
        cfg["masking"]["seed"] = int(args.seed)
    ratios = _ratios(args.ratios)
    stages = {stage.strip() for stage in args.stages.split(",") if stage.strip()}
    if "all" in stages:
        stages = {"main", "baselines", "merge"}

    task = load_task(cfg)
    print(f"[pipeline] task={task.task_id} mode={task.candidate_mode} candidates={len(task.candidates)}", flush=True)

    results: dict[str, object] = {}
    if "assets" in stages:
        # explicit opt-in: rebuilding assets is versioned and slow
        results["assets"] = build_assets(cfg)
        task = load_task(cfg)
    if "main" in stages:
        model_names = [name.strip() for name in (args.models or "").split(",") if name.strip()] or None
        results["main"] = run_main(cfg, task, ratios=ratios, models=model_names)
    if "baselines" in stages:
        methods = [name.strip() for name in (args.methods or "").split(",") if name.strip()] or None
        results["baselines"] = run_baselines(cfg, task, methods=methods, ratios=ratios)
    if "merge" in stages:
        merged = cfg["output"].get("merged")
        if not merged:
            print("[pipeline] merge skipped: output.merged is empty", flush=True)
        else:
            main_csv = Path(cfg["output"]["dir"]) / cfg["output"]["comparison"]
            baseline_csv = Path(cfg["output"].get("baseline_dir") or "") / "baseline_comparison.csv"
            order = cfg["output"].get("merge_order") or [model["name"] for model in cfg["models"]]
            output = merge_comparisons(main_csv, baseline_csv, Path(merged), order)
            results["merged"] = str(output)
            print(f"[pipeline] merged -> {output}", flush=True)

    print(json.dumps({key: (value if isinstance(value, (str, int, float)) else "<result>") for key, value in results.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
