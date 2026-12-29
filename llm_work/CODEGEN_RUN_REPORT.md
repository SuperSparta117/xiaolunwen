# Three-model A/B code-generation run

Date: 2026-12-28. This report covers code generation only; no training,
validation, or test evaluation was run.

## Final shared configuration

All three runners used the same A/B prompt files and the same tool set:

- no system prompt;
- `tool_choice=auto`;
- max 16 tool turns, followed by one forced code-only turn if needed;
- tool result cap 6,500 characters;
- max 10,000 output tokens;
- temperature 0;
- source access only through the cleaned tool protocol;
- no workspace/filesystem access for the model.

The first attempt used max 6,000 output tokens and had no forced final turn;
it is retained separately in `tool_generation_attempt_6k_20261228/`.

## Final generation results

| Model | Task | Time | API cost | Output tokens |
|---|---|---:|---:|---:|
| GPT-6 Sol | A | 123.27 s | $0.131108 | 6,294 |
| GPT-6 Sol | B | 128.77 s | $0.152226 | 6,300 |
| DeepSeek V4.1-Flash | A | 31.78 s | $0.107753 peak / $0.053877 offpeak | 8,992 |
| DeepSeek V4.1-Flash | B | 29.88 s | $0.156914 peak / $0.078457 offpeak | 8,343 |
| Qwen3.5-4B (local) | A | 36.26 s | 0 API | 2,532 |
| Qwen3.5-4B (local) | B | 89.11 s | 0 API | 6,192 |

Per-model totals:

| Model | Total time | API cost |
|---|---:|---:|
| GPT-6 Sol | 252.04 s | $0.283334 (≈¥2.04) |
| DeepSeek V4.1-Flash | 61.66 s | $0.264667 peak (≈¥1.91) / $0.132334 offpeak (≈¥0.95) |
| Qwen3.5-4B | 125.37 s | 0 API; local electricity not measured |

Total successful-generation wall-clock sum: **439.07 s** (≈7.3 min), excluding
Qwen electricity. GPT-6 Sol token totals: 78,697 input / 12,594 output.
DeepSeek token totals: 812,883 prompt / 17,335 completion. Qwen token totals:
4,625 prompt eval / 8,724 eval.

## First 6k-budget attempt (retained for cost accounting)

| Model | Total time | API cost | Outcome |
|---|---:|---:|---|
| GPT-6 Sol | 248.61 s | $0.289972 | A/B generated |
| DeepSeek V4.1-Flash | 36.17 s | $0.291234 peak / $0.145618 offpeak | both hit 16 tool turns; no code |
| Qwen3.5-4B | 238.15 s | 0 API | A generated; B truncated |

Cumulative generation cost including the first attempt:

| Model | Total time | API cost |
|---|---:|---:|
| GPT-6 Sol | 500.65 s | $0.573306 (≈¥4.13) |
| DeepSeek V4.1-Flash | 97.83 s | $0.555901 peak (≈¥4.00) / $0.277952 offpeak (≈¥2.00) |
| Qwen3.5-4B | 363.52 s | 0 API; local electricity not measured |

DeepSeek rates use the same peak/offpeak assumptions as the earlier API
benchmark ($0.30/$1.20 and $0.15/$0.60 per million tokens); the API account
balance is in CNY. GPT rate is $2/M input + $10/M output.

## Generated program status

All six `code.py` files parse with Python's AST and define the requested
`run(task, split, rho, workdir)` entry point.

- GPT-6 Sol A/B: one top-level `run` definition each.
- DeepSeek V4.1-Flash A/B: one top-level `run` definition each; generated via
  the DeepSeek API (not the workspace subagent).
- Qwen3.5-4B A/B: one `run` in A; **two top-level `run` definitions in B**.
  Qwen A also contains a data-loading helper that uses a `data/...` path and
  reads the A SQL file as CSV; this is a static red flag. The generated Qwen
  code therefore needs inspection before any runtime use.

No generated program had been trained or evaluated at the time of the original
code-generation report. A subsequent Task A evaluation was run for the table
update:

| Model | rho=0 F1 | rho=0.3 F1 | rho=0.6 F1 | rho=1.0 F1 | validation+test time |
|---|---:|---:|---:|---:|---:|
| GPT-6 Sol | 96.49 | 62.52 | 26.40 | 1.91 | 388.5 s |
| DeepSeek V4.1-Flash | 96.40 | 63.03 | 26.10 | 10.12 | 642.9 s |
| Qwen3.5-4B | — | — | — | — | runtime error |

Qwen3.5-4B failed with `ValueError: too many values to unpack (expected 2)` in
its generated Task A program, and with `FileNotFoundError` on its relative
`数据/protocol_safe/B_query_records.csv` path in Task B. The DeepSeek Task A
result required raising the `source_tools` page limit from 200 to 10,000 rows
so its generated code could page through the SQL/candidate files; GPT-6 Sol
pages at 200 rows and is unaffected. For Task B, the GPT-6 Sol program requests
1,000,000 rows from the 28,101-row side tables in one call, so the shared limit
was raised to 1,000,000; the DeepSeek Task B program pages in 5,000-row chunks.

Task B results (all four rho values):

| Model | rho=0 F1 | rho=0.3 F1 | rho=0.6 F1 | rho=1.0 F1 | validation+test time |
|---|---:|---:|---:|---:|---:|
| GPT-6 Sol | 98.19 | 76.88 | 58.19 | 47.24 | 12,160.5 s |
| DeepSeek V4.1-Flash | 99.34 | 76.00 | 60.03 | 53.78 | 4,914.7 s |
| Qwen3.5-4B | — | — | — | — | FileNotFoundError |

Task B evaluation was run after the initial Task A report. Qwen's B result is
treated as a failure. Task B uses the separate sanitized query/candidate
tables and district-blocked candidate pools.

## Artifacts

- Final code: `tool_generation/{gpt6sol_a,gpt6sol_b,deepseek_api_a,deepseek_api_b,qwen35_4b_a,qwen35_4b_b}/code.py`
- First attempt snapshot: `tool_generation_attempt_6k_20261228/`
- Legacy pre-clean snapshot: `tool_generation_legacy_old_protocol_20261228/`
