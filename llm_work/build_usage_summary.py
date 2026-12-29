from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(".audit_work/llm_exp")


def load(path: str):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


out = {
    "protocol": "tool-based raw-data Code-AutoML; open files + protocol tools; no Full Model feature matrices",
    "codegen": {},
    "training": {},
    "blocked": [],
}

for name, path in [
    ("gpt6sol_a", "tool_generation/gpt6sol_a/summary.json"),
    ("gpt6sol_b", "tool_generation/gpt6sol_b/summary.json"),
    ("gpt6sol_b_fix", "tool_generation/gpt6sol_b/fix_summary.json"),
    ("qwen35_4b_a_seeded", "tool_generation/qwen35_4b_a_seeded/summary.json"),
]:
    p = ROOT / path
    if p.exists():
        out["codegen"][name] = load(path)
    else:
        out["blocked"].append(f"missing {path}")

ds_a = load("tool_generation_eval/deepseek_a_tools_allrho/summary.json")
ds_b0 = load("tool_generation_eval/deepseek_b_tools/summary.json")
ds_b_rest = load("tool_generation_eval/deepseek_b_tools_rest/summary.json")
ds_b = ds_b0 + ds_b_rest
out["training"]["deepseek_a"] = {
    "rho0": ds_a,
    "total_validation_seconds": round(sum(r["validation_seconds"] for r in ds_a), 2),
    "total_test_seconds": round(sum(r["test_seconds"] for r in ds_a), 2),
    "f1_by_rho": {str(r["rho"]): r["test_metrics"]["f1"] for r in ds_a},
}
out["training"]["deepseek_b"] = {
    "rho0": ds_b0,
    "total_validation_seconds": round(sum(r["validation_seconds"] for r in ds_b), 2),
    "total_test_seconds": round(sum(r["test_seconds"] for r in ds_b), 2),
    "f1_by_rho": {str(r["rho"]): r["test_metrics"]["f1"] for r in ds_b},
}
out["training"]["gpt6sol_a"] = load("tool_generation_eval/gpt6sol_a_tools/summary.json")
out["training"]["gpt6sol_b_fixed"] = load("tool_generation_eval/gpt6sol_b_tools_fixed/summary.json")
out["blocked"].extend([
    "Qwen3.5-4B did not produce a syntactically valid program under the new protocol; no training result.",
    "GPT-6 Sol 任务A rho0 result is abnormal (F1 10.08) and needs debugging.",
    "GPT-6 Sol 任务B fixed program takes about 76 min per rho and only rho0 was run.",
])
(ROOT / "tool_generation_eval" / "usage_summary.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
)
print("wrote usage_summary.json")
