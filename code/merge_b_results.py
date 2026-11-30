# -*- coding: utf-8 -*-
"""合并任务 B 的 Full/消融与四个基线，生成主对比表和消融表。"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from run_b_full_experiment import SUMMARY_FIELDS  # noqa: E402
FULL = ROOT / "code" / "b_results_v2" / "full_candidate_comparison.csv"
BASE = ROOT / "code" / "b_baseline_results" / "baseline_comparison.csv"
A_CONFIG = ROOT / "code" / "b_results_v1" / "full_candidate_comparison.csv"
OUT = ROOT / "code" / "b_results_v2"
RATIOS = (0.0, 0.3, 0.6, 1.0)


def read(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def index(rows: list[dict[str, str]]) -> dict[tuple[str, float], dict[str, str]]:
    result = {}
    for row in rows:
        try:
            rho = float(row["rho"])
        except (KeyError, ValueError):
            continue
        result[(row["method"], rho)] = row
    return result


def cell(row: dict[str, str] | None) -> str:
    if not row:
        return "—"
    return f"{float(row['precision']) * 100:.2f} / {float(row['recall']) * 100:.2f} / {float(row['f1']) * 100:.2f}"


def table(title: str, methods: list[str], data: dict[tuple[str, float], dict[str, str]]) -> str:
    lines = [f"### {title}", "", "| 方法 | rho=0 P/R/F1 | rho=0.3 P/R/F1 | rho=0.6 P/R/F1 | rho=1.0 P/R/F1 |", "|---|---:|---:|---:|---:|"]
    for method in methods:
        cells = " | ".join(cell(data.get((method, rho))) for rho in RATIOS)
        lines.append(f"| {method} | {cells} |")
    return "\n".join(lines)


def main() -> None:
    full = index(read(FULL))
    base = index(read(BASE))
    a_config = index(read(A_CONFIG))
    data = {**a_config, **full, **base}
    for (method, _rho), row in data.items():
        if method == "主字段精确匹配":
            row["model_type"] = "rule"
        elif method.startswith(("Full Model", "E1", "E2", "E3", "E4b")):
            row["model_type"] = "lightgbm"
        else:
            row["model_type"] = "baseline"

    main_methods = [
        "Full Model + structure",
        "主字段精确匹配",
        "Fellegi-Sunter",
        "BM25F",
        "BGE-M3",
        "Ditto (Chinese RoBERTa)",
    ]
    ablation_methods = [
        "Full Model + structure",
        "E1 remove admin center",
        "E2 remove POI",
        "E3 remove structure",
        "E4b 全特征关闭",
    ]
    sections = [
        "# 任务 B 主对比与消融（区县阻断候选池）",
        "",
        "协议：每个 test query 对同区县的奥格候选打分（平均约 1,134 条），"
        "validation 直方图选阈值，test 只汇报；金标准为 28,101 行 1:1 配对，"
        "区县 100% 相同，因此区县阻断的候选召回率为 100%。",
        "",
        "Full Model + structure = 任务 A 的 16 维 + B 的 6 个结构匹配特征"
        "（建成年份、层数、管理单位、建设单位、所属单位、业务状态）。",
        "",
        table("主对比（6 个方法，4 档 rho）", main_methods, data),
        "",
        table("消融（Full Model + structure）", ablation_methods, data),
        "",
    ]

    if a_config:
        sections.extend([
            "### 附录：严格任务 A 16 维配置（不含结构特征，仅作口径对照）",
            "",
            table("A 配置对照", ["Full Model", "E1 remove admin center", "E2 remove POI", "E4b 全特征关闭"], a_config),
            "",
        ])

    sections.extend([
        "## 口径与限制",
        "",
        "1. **候选池是区县阻断，不是 28,101 x 28,101 全库**：每个 test query 对同区县奥格候选打分，平均 1,134 条；"
        "金标准 28,101 行 1:1 配对且 100% 同区县，因此候选召回率按构造为 100%。",
        "2. **B 的 name 是完整房屋地址，address 为空**：与任务 A 查询侧 address 恒空的结构一致；"
        "BM25F / BGE-M3 / Ditto 只使用名称/地址/区县/街道/类型，不使用 POI 与结构字段。",
        "3. **BM25F 在 rho=0 偏低**：完整地址含区县/街道前缀，同区同街候选共享大量 bigram，"
        "词法分数被前缀稀释；这是 B 数据形态下的基线弱点，不是索引实现错误。",
        "4. **BGE-M3 在 rho>0 快速退化**：地址遮蔽后只剩区县/街道/类型，同街候选大量同分，"
        "单一阈值切分退化；任务 A 的 BGE 也有同类退化，B 更明显。",
        "5. **E2（去 POI）在 rho>0 的差异含地址泄漏成分**：B 的 POI 坐标由同一条房屋地址地理编码得到，"
        "rho>0 时保留坐标等于保留被遮蔽地址的数值副本，不能把 E2 的差异解释为“纯地理证据贡献”。",
        "6. **E1 无增量**：行政中心由区县/街道解析，与 area_match/street_match 高度共线。",
        "7. **Ditto 为成本受限的子样本行**：用 A 的 8,454 训练对预算 + 500/500 validation/test query，"
        "候选池仍为区县块；该行不与其余方法的 4,175 query 直接比较，仅作深度基线参考。"
        "Ditto 在 rho=0.6 的 validation 阈值退化为 0（输出全部候选），rho=1.0 几乎不输出；"
        "这两格与任务 A 的 rho=1.0 阈值退化同类，不代表区分能力。",
        "",
    ])

    markdown = "\n".join(sections)
    (OUT / "b_tables.md").write_text(markdown, encoding="utf-8")
    print(markdown)

    # 全量 comparison（所有方法 × rho，含 A 配置附录），便于二次排版
    all_methods = main_methods + ["E3 remove structure", "E4b 全特征关闭",
                                  "Full Model", "E1 remove admin center", "E2 remove POI"]
    seen = set()
    with (OUT / "b_full_candidate_comparison_all.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for method in all_methods:
            if method in seen:
                continue
            seen.add(method)
            for rho in RATIOS:
                row = data.get((method, rho))
                if row:
                    writer.writerow({field: row.get(field, "") for field in SUMMARY_FIELDS})

    # 同时落两张 CSV，便于后续排版
    for name, methods in (("b_main_comparison.csv", main_methods), ("b_ablation.csv", ablation_methods)):
        with (OUT / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["method"] + [f"rho={rho}" for rho in RATIOS])
            for method in methods:
                writer.writerow([method] + [cell(data.get((method, rho))) for rho in RATIOS])

    # 严格 A 16 维配置的消融单独落盘，避免与 22 维 E1/E2/E4b 同名覆盖
    with (OUT / "b_a_config_ablation.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["method"] + [f"rho={rho}" for rho in RATIOS])
        for method in ("Full Model", "E1 remove admin center", "E2 remove POI", "E4b 全特征关闭"):
            writer.writerow([method] + [cell(a_config.get((method, rho))) for rho in RATIOS])


if __name__ == "__main__":
    main()
