# Three-model A/B code-generation run (+ Claude Opus 5 addendum)

Date: 2026-12-28. This report covers code generation only; no training,
validation, or test evaluation was run.

> The original Task A/B result tables below are retained as historical records.
> The current audited/corrected results (including Claude Opus 5 and the
> DeepSeek 1,000-pair training-pagination fix) are in the 2026-12-29 addendum
> at the end of this file.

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

## Addendum: Claude Opus 5 and uniform protocol audit (2026-12-29)

Claude Opus 5 was added with the same clean protocol as GPT/DeepSeek:
no system prompt, same A/B prompts, same tools, `tool_choice=auto`, max 16
tool turns, 6,500-char tool-result cap, max 10,000 output tokens, temperature
0, and one forced code-only turn after budget exhaustion. Claude used the
Anthropic-compatible endpoint `https://mzlone.top/v1/messages`. It generated
both tasks in three turns each.

### Claude cost (actual provider logs)

Cost is taken from `/api/log/token` actual `quota` values; the provider's
dashboard logs 500,000 quota = US$1 (and 7.2 CNY/USD).

| Model | Task | Time | quota | USD | CNY | Output tokens |
|---|---:|---:|---:|---:|---:|---:|
| Claude Opus 5 | A | 108.72 s | 31,530 | $0.063060 | ¥0.4540 | 5,393 |
| Claude Opus 5 | B | 69.87 s | 19,139 | $0.038278 | ¥0.2756 | 3,172 |
| **Claude Opus 5 total** | A+B | **178.59 s** | **50,669** | **$0.101338** | **¥0.7296** | **8,565** |

Token totals: 62,100 input / 8,565 output (plus cache reads were included in
the provider's billing quota). Tool-use/model-availability verification calls
cost another 3,000 quota (US$0.006 / ¥0.0432) and are not counted in the
generation rows. Cost log: `.audit_work/llm_exp/tool_generation/claude_opus5_codegen_cost.json`.

### Evaluation after uniform protocol audit

The audit found and minimally repaired only protocol/runtime issues:

| Program | Audit finding | Repair |
|---|---|---|
| GPT A | Training features used unmasked names | Apply query/candidate masks in training |
| GPT B | Already masked in training and inference | No change |
| DeepSeek A | Training features used unmasked names; train-pair page limit 2,000 exceeded the tool's 1,000 cap, so only the first 1,000 pairs were used | Apply masks in training; use 1,000-row training pages |
| DeepSeek B | Training used `mask_name=False`; train-pair page limit 5,000 exceeded the tool's 1,000 cap, so only the first 1,000 pairs were used | Apply masks in training; use 1,000-row training pages |
| Claude A | SQL parser expected 21 columns; actual SQL has 20 | Fix column count and lng/lat indexes |
| Claude B | Only query masks; candidate masks ignored; scientific-notation IDs converted to ints; per-row sklearn scoring | Preserve string IDs, mask both IDs, batch predictions (mathematically equivalent) |

The repaired programs are in each generation directory as `code_repaired.py`;
the original generated code remains `code.py`. Repairs do not change the
classifier family, feature definitions, or access to external features.
GPT B already satisfied the protocol and was directly rerun unchanged.
DeepSeek A/B were rerun from `code_repaired.py` after fixing training-mask
and 1,000-row training-pair pagination. Claude A/B were rerun from their
repaired programs after the SQL/ID fixes.

| Task | Model | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|---:|
| A | GPT-6 Sol | 96.49 | 62.52 | 26.40 | 1.91 |
| A | DeepSeek V4.1-Flash | 97.49 | 62.91 | 26.80 | 8.29 |
| A | Claude Opus 5 | 97.38 | 63.13 | 26.94 | 16.58 |
| B | GPT-6 Sol | 98.19 | 76.88 | 58.19 | 47.24 |
| B | DeepSeek V4.1-Flash | 99.39 | 81.21 | 71.80 | 69.04 |
| B | Claude Opus 5 | 99.10 | 76.41 | 62.78 | 60.30 |

Claude B's invalid intermediate run (before the ID fix) is archived under
`tool_generation_eval/claude_opus5_b_repaired_rho*_invalid_ids/`; it had
`gold_positive=0` and is not used.
