"""刷新 README 中由结果文件生成的数据块。

设计原则：**只改表，不改正文**。锚点是「章节标题 → 表头行 / 段落首句」两级定位，
不再整节重写，因此改章号、改叙述都不会让脚本误伤文档；数据刷新后跑一遍是幂等的。

刷新范围（任务 A）：
- §5.2 主对比表（6 方法 × 4 档 rho，P/R/F1）
- §5.2 末尾「最强基线」结论句
- §5.3 消融表（F1 / 覆盖率 / 正例命中率）
- §5.4 两张阈值表（选定 tau 工作点 + rho=0.6 阈值明细）

不负责：表外的叙述与结论文字、表格标题（如 `**表 5.3 …**`）、任务 B 的表
（B 的两张表由 `code/merge_b_results.py` 产出）。

用法：
    py code/render_readme.py            # 就地刷新表格
    py code/render_readme.py --check    # 只检查漂移，有差异返回 1，不写回
    py code/render_readme.py --readme a.md --output b.md
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
MERGED = ROOT / "code/full_library_results_disk_v6/full_candidate_comparison_all.csv"
THRESHOLD = ROOT / "code/full_library_results_disk_v6/threshold_tables.json"

MAIN_ORDER = ["Full Model", "主字段精确匹配", "Fellegi-Sunter", "BM25F", "BGE-M3", "Ditto (Chinese RoBERTa)"]
# 显示名 → 结果文件中的 method 名；E3 复用主对比的规则行。
ABLATION_ORDER = [
    ("Full Model", "Full Model"),
    ("E1 remove admin center", "E1 remove admin center"),
    ("E2 remove POI", "E2 remove POI"),
    ("E3 去 LightGBM（主字段精确匹配）", "主字段精确匹配"),
]
RATIOS = (0.0, 0.3, 0.6, 1.0)

# 锚点：必须是 README 里行首逐字存在的字符串。
# 章节标题用于把搜索限制在该节内（§6.3 的表头与 §4.3 相同，靠它区分）；
# 表头 / 段落首句用于定位被替换的块本身。
ANCHOR_MAIN_HEAD = "### 5.2 主对比（全候选集合评估）"
ANCHOR_MAIN_TABLE = "| 方法 | rho=0 P/R/F1 |"
ANCHOR_MAIN_ADVANTAGE = "rho=0 时最强基线为"
ANCHOR_ABLATION_HEAD = "### 5.3 消融"
ANCHOR_ABLATION_TABLE = "| 消融设置 | rho=0 |"
ANCHOR_THRESHOLD_HEAD = "### 5.4 阈值选择与工作点"
ANCHOR_THRESHOLD_A = "| rho | 选定 tau |"
ANCHOR_THRESHOLD_B = "| tau | validation F1 |"


# ---------------------------------------------------------------- 数据

def load_rows() -> dict[str, dict[float, dict[str, str]]]:
    with MERGED.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    table: dict[str, dict[float, dict[str, str]]] = {}
    for row in rows:
        table.setdefault(row["method"], {})[float(row["rho"])] = row
    return table


def pct(row: dict[str, str]) -> str:
    return f"{float(row['precision']) * 100:.2f} / {float(row['recall']) * 100:.2f} / {float(row['f1']) * 100:.2f}"


def rho_text(rho: float) -> str:
    """README 的 rho 写法是 0 / 0.3 / 0.6 / 1.0，整数 1 也保留一位小数。"""
    return "0" if rho == 0 else f"{rho:.1f}"


def f1_coverage_hit(row: dict[str, str]) -> str:
    """消融表口径：F1 / 覆盖率 / 正例命中率（any-hit，越高越好）。"""
    hit = float(row["any_hit_rate"]) * 100
    coverage = (1 - float(row["positive_false_reject_rate"])) * 100
    return f"{float(row['f1']) * 100:.2f} / {coverage:.2f} / {hit:.2f}"


# ---------------------------------------------------------------- 建表

def build_main_table(table: dict[str, dict[float, dict[str, str]]]) -> list[str]:
    lines = ["| 方法 | rho=0 P/R/F1 | rho=0.3 P/R/F1 | rho=0.6 P/R/F1 | rho=1.0 P/R/F1 |", "|---|---:|---:|---:|---:|"]
    for method in MAIN_ORDER:
        if method not in table:
            continue
        cells = [pct(table[method][rho]) for rho in RATIOS if rho in table[method]]
        label = f"**{method}**" if method == "Full Model" else method
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines


def build_advantage(table: dict[str, dict[float, dict[str, str]]]) -> str:
    """§4.2 末尾那句「rho=X 时最强基线为 …，Full Model 为 …」。"""
    full = table.get("Full Model", {})
    parts = []
    for rho in RATIOS:
        if rho not in full:
            continue
        best_name, best_f1 = "", -1.0
        for method in MAIN_ORDER[1:]:
            if rho in table.get(method, {}):
                f1 = float(table[method][rho]["f1"])
                if f1 > best_f1:
                    best_name, best_f1 = method, f1
        if not best_name:
            continue
        parts.append(
            f"rho={rho_text(rho)} 时最强基线为 {best_name}（F1 {best_f1 * 100:.2f}），"
            f"Full Model 为 {float(full[rho]['f1']) * 100:.2f}"
        )
    return "；".join(parts) + "。"


def build_ablation_table(table: dict[str, dict[float, dict[str, str]]]) -> list[str]:
    lines = ["| 消融设置 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |", "|---|---:|---:|---:|---:|"]
    for label, method in ABLATION_ORDER:
        if method not in table:
            continue
        cells = [f1_coverage_hit(table[method][rho]) for rho in RATIOS if rho in table[method]]
        shown = f"**{label}**" if label == "Full Model" else label
        lines.append(f"| {shown} | " + " | ".join(cells) + " |")
    return lines


def build_threshold_a(rows: list[dict]) -> list[str]:
    lines = [
        "| rho | 选定 tau | validation F1 | test Precision | test Recall | test F1 | 覆盖率 | 正例误拒率（越低越好） |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        validation_f1 = row.get("validation_f1")
        validation_text = f"{float(validation_f1) * 100:.2f}" if validation_f1 is not None else "—"
        false_reject = float(row["positive_false_reject_rate"]) * 100
        lines.append(
            f"| {rho_text(float(row['rho']))} | {float(row['threshold_validation']):.3f} | {validation_text} | "
            f"{float(row['precision']) * 100:.2f} | {float(row['recall']) * 100:.2f} | {float(row['f1']) * 100:.2f} | "
            f"{100 - false_reject:.1f}% | {false_reject:.1f}% |"
        )
    return lines


def build_threshold_b(rows: list[dict]) -> list[str]:
    lines = ["| tau | validation F1 | test Precision | test Recall | test F1 | 覆盖率 |", "|---:|---:|---:|---:|---:|---:|"]
    for row in rows:
        mark = "（验证集选定）" if row["selected"] else ""
        lines.append(
            f"| {row['threshold']:g}{mark} | {row['validation']['f1'] * 100:.2f} | "
            f"{row['test']['precision'] * 100:.2f} | {row['test']['recall'] * 100:.2f} | "
            f"{row['test']['f1'] * 100:.2f} | {row['test']['coverage'] * 100:.1f}% |"
        )
    return lines


# ---------------------------------------------------------------- 行级定位

def find_line(lines: list[str], prefix: str, start: int = 0, stop: int | None = None, label: str = "") -> int:
    stop = len(lines) if stop is None else stop
    for index in range(start, stop):
        if lines[index].startswith(prefix):
            return index
    raise SystemExit(f"锚点缺失：{label or prefix!r}；README 结构改了就更新顶部的 ANCHOR_* 常量")


def section_bounds(lines: list[str], heading: str) -> tuple[int, int]:
    """本章标题到下一个标题之间的行区间。

    搜索必须止于下一个标题，否则表头被改名时会一路找到下一章的同名表头
    （§4.3 与 §6.3 的消融表表头相同），从而静默改错表。
    """
    start = find_line(lines, heading, label=f"章节标题 {heading}")
    stop = start + 1
    while stop < len(lines) and not lines[stop].startswith("#"):
        stop += 1
    return start, stop


def replace_table(lines: list[str], heading: str, header: str, new_lines: list[str]) -> None:
    start, stop = section_bounds(lines, heading)
    index = find_line(lines, header, start, stop, label=f"表头 {header}（在 {heading} 内）")
    end = index
    while end < stop and lines[end].startswith("|"):
        end += 1
    lines[index:end] = new_lines


def replace_paragraph(lines: list[str], heading: str, prefix: str, new_text: str) -> None:
    start, stop = section_bounds(lines, heading)
    index = find_line(lines, prefix, start, stop, label=f"段落 {prefix!r}（在 {heading} 内）")
    end = index + 1
    while end < stop and lines[end].strip():
        end += 1
    lines[index:end] = [new_text]


# ---------------------------------------------------------------- 入口

def render(text: str) -> str:
    table = load_rows()
    threshold = json.loads(THRESHOLD.read_text(encoding="utf-8"))

    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)

    replace_table(lines, ANCHOR_MAIN_HEAD, ANCHOR_MAIN_TABLE, build_main_table(table))
    replace_paragraph(lines, ANCHOR_MAIN_HEAD, ANCHOR_MAIN_ADVANTAGE, build_advantage(table))
    replace_table(lines, ANCHOR_ABLATION_HEAD, ANCHOR_ABLATION_TABLE, build_ablation_table(table))
    replace_table(lines, ANCHOR_THRESHOLD_HEAD, ANCHOR_THRESHOLD_A, build_threshold_a(threshold["table_a"]))
    replace_table(lines, ANCHOR_THRESHOLD_HEAD, ANCHOR_THRESHOLD_B, build_threshold_b(threshold["table_b"]))

    return newline.join(lines)


def read_document(path: Path) -> str:
    """按原样读入，不做换行归一化（README 是 CRLF，不能悄悄变成 LF）。"""
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_document(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="刷新 README 中由结果文件生成的数据表")
    parser.add_argument("--readme", type=Path, default=README)
    parser.add_argument("--output", type=Path, default=None, help="默认就地写回 --readme")
    parser.add_argument("--check", action="store_true", help="只检查漂移，不写回；有差异返回 1")
    args = parser.parse_args(argv)

    output = args.output or args.readme
    original = read_document(args.readme)
    updated = render(original)

    if updated == original:
        print(f"表格无变化：{args.readme}")
        return 0
    if args.check:
        print(f"表格与结果文件不一致（--check 未写回）：{args.readme}")
        return 1
    write_document(output, updated)
    print(f"已刷新表格：{output}（{len(updated.splitlines())} 行）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
