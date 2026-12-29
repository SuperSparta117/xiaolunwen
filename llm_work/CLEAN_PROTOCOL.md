# Clean Code-AutoML protocol

This document describes the repaired data/tool layer used by the three-model
Code-AutoML experiments. The Full Model feature matrices and feature caches are
still excluded.

## Source files exposed to code-generation models

Task A (`source_tools` allowlist):

- `数据/protocol_safe/A_mapping_train_validation.csv` — A mapping rows whose
  query and candidate are both outside the test split; test-side pairs are
  removed.
- `数据/A_房屋交易中心_合并数据.csv` — candidate attributes.
- `数据/A_物业处_的目标输出数据：小区基础信息数据.sql` — query attributes.

Task B:

- `数据/protocol_safe/B_query_records.csv` — query-side (征收处) records; key is
  `tbbm` / `征收处_填报编码`.
- `数据/protocol_safe/B_candidate_records.csv` — candidate-side (奥格) records;
  key is `id`.

The two B tables are independently shuffled and have no query-candidate pairing
column, no `tbbm` in the candidate table, no candidate `id` in the query table,
and no label column. The original merged B workbook is not exposed.

## Protocol tools

- `get_train_pairs`: train split only.
- `get_gold_candidates`: train and validation; `split="test"` raises
  `PermissionError`.
- `get_split_queries`, `get_candidate_pool`, `get_masks`: no label columns.
- Test gold is not available through `source_tools` either.

## Model access rule

Code generation must receive only the prompt plus tool results. A generation
route with direct workspace/filesystem access is not equivalent.

- GPT-6 Sol: `.audit_work/llm_exp/generate_tools_gpt.py` (API tool loop).
- Qwen3.5-4B: `.audit_work/llm_exp/generate_tools_qwen.py` (local tool loop).
- DeepSeek V4.1-Flash: `.audit_work/llm_exp/generate_tools_deepseek.py`
  (DeepSeek chat-completions API tool loop). It reads `DEEPSEEK_API_KEY` from
  the environment, falling back to the git-ignored file
  `.secrets/deepseek_api_key.txt`; it does not give the model
  workspace/filesystem access.

Do not use the `deepseek-flash` subagent session for code generation: it has
workspace access and would break the access symmetry. The new DeepSeek API
runner is configured with the local git-ignored key file; its `/models`
lookup and a short function-calling smoke test succeeded. Clean three-model
A/B code generation has now completed; timings, costs and static program
status are recorded in `llm_work/CODEGEN_RUN_REPORT.md`.

## Fairness checklist

See `llm_work/FAIRNESS_AUDIT.md` for the shared/API/local runner settings and
the current provenance status of the A/B programs. The interface-level checks
are aligned; existing programs from the earlier protocol remain historical and
must be regenerated before any new comparison.

## Verification

Run:

```powershell
py llm_work/verify_clean_protocol.py
```

Expected checks include: raw labeled files are rejected by `source_tools`,
test gold raises `PermissionError`, validation gold still resolves, A mapping
contains no test rows, and B side tables cover the split manifest IDs without
pairing/label columns.

## Existing repaired programs

- `.audit_work/llm_exp/tool_generation/gpt6sol_a/code_repaired.py`
- `.audit_work/llm_exp/tool_generation/gpt6sol_b/code_repaired.py`
- `.audit_work/llm_exp/tool_generation/deepseek_a/code_repaired.py`
- `.audit_work/llm_exp/tool_generation/deepseek_b/code_repaired.py`

They have been statically compiled. No validation/test run has been started.
