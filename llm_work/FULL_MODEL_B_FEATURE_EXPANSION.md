# Full Model B feature-expansion test

Date: 2026-12-28. Task B only.

**Attribution note:** the 34-dimensional B-side internal feature schema is the
team's feature-engineering work: it was independently induced from B source
columns using the same paired-feature construction method as the 12 added
A-side features. “DeepSeek-34” in the historical tables below is a shorthand
for the same schema, because the DeepSeek B generated program also implements
these 34 internal features; it does not assign design authorship of the
feature schema to DeepSeek.

**Adopted outcome:** the B-34 internal + 10 external variant (44
features) is now the main Task B Full Model. The original 22-dimensional
Full Model, its ablation table, and the GPT-25 expansion are retained only as
legacy/experimental references; README §6.2, §6.3, §6.4 and §7.1-2 use the 44
dimensional Full Model.

## Question

If Full Model B keeps its ten external features and uses the internal source
fields selected by the two clean-protocol programs, does it become stronger
than the original B 22-dimensional Full Model?

## Feature sets tested

- **Base22**: original Full Model B: 16 base + 6 B structure fields.
  Contains 10 external POI/admin-center features and 6 internal structure
  fields.
- **GPT-25 internal + 10 external (35 features)**: the 25 features computed by
  the GPT-6 Sol B program, plus the Full Model's ten external features.
  The old six internal base features were not added again.
- **B-34 internal + 10 external (44 features)**: the team-defined 34 B-side internal features (same schema used by the DeepSeek V4.1-Flash B program), plus the same ten external
  features. The old six internal base features were not added again.

All internal features come from the two cleaned B side tables
(`B_query_records.csv` / `B_candidate_records.csv`); no test gold label was
used for training. The external ten are the Full Model's own POI/admin-center
features. When the query or candidate is name-masked, the generated-code
address features are zeroed, matching the two B programs' masking behavior.
The external features are not masked.

## Protocol

- B train pairs: the existing generated B training pairs.
- B validation/test: all 4,206 validation queries and 4,175 test queries,
  using the district-blocked candidate pool.
- Same LightGBM parameters as the original Full Model B configuration
  (`code/configs/task_b.yaml`): 300 rounds with early stopping, validation
  threshold; test used only for reporting.
- Pair-level P/R/F1.
- Base22 reproduced the existing Table 7.1-2 values exactly
  (95.75 / 64.61 / 45.89 / 38.93), which is a pipeline check.
- Validation/test feature arrays had 4,657,246 / 4,734,788 rows.

## Results (P/R/F1, %)

| Feature set | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| Base22 (22) | 92.67 / 99.04 / 95.75 | 60.46 / 69.37 / 64.61 | 37.95 / 58.04 / 45.89 | 31.93 / 49.87 / 38.93 |
| GPT-25 internal + 10 external (35) | 96.82 / 99.83 / 98.30 | 75.24 / 79.62 / 77.37 | 61.81 / 67.33 / 64.45 | 56.35 / 60.77 / 58.48 |
| B-34 internal + 10 external (44) | 99.40 / 100.00 / 99.70 | 89.82 / 86.01 / 87.87 | 83.90 / 77.87 / 80.77 | 63.88 / 94.61 / 76.27 |

F1 gains over base22:

| Feature set | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| GPT-25 + external | +2.55 | +12.76 | +18.56 | +19.55 |
| B-34 + external | +3.95 | +23.26 | +34.88 | +37.34 |

## Interpretation

1. Adding more internal B source fields improves the Full Model substantially,
   especially after name masking (rho=0.6/1.0).
2. B-34 feature set plus external features is stronger than GPT's
   25-feature set plus external features at all four rho values.
3. This does **not** mean 34 is the theoretical limit: it is one selected
   feature set. Full Model with nearly all legitimate B internal fields may
   improve further, but needs feature selection/ablation and regularization.
4. The comparison uses legitimate internal B fields plus Full Model's external
   fields. No external feature was given to the GPT/DeepSeek generated-program
   rows. No test label was used for fitting or threshold selection.

## Ablation of the adopted 44-dimensional Full Model

| Variant | rho=0 F1/cov/hit | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| Full Model 44 | 99.70 / 100.00 / 100.00 | 87.87 / 86.06 / 86.01 | 80.77 / 77.96 / 77.87 | 76.27 / 94.61 / 94.61 |
| E1 remove admin center (42) | 99.70 / 100.00 / 100.00 | 87.89 / 86.08 / 86.04 | 80.83 / 78.08 / 77.99 | 76.29 / 94.63 / 94.63 |
| E2 remove POI (36) | 99.69 / 99.98 / 99.98 | 82.07 / 97.27 / 97.27 | 72.81 / 94.13 / 94.13 | 69.90 / 93.29 / 93.29 |
| E3 remove LightGBM (exact rule) | 90.73 / 100.00 / 100.00 | 61.07 / 49.99 / 48.29 | 26.25 / 17.29 / 15.64 | 0.00 / 0.00 / 0.00 |
| E4a remove DS structure group (33) | 99.22 / 99.43 / 99.43 | 76.79 / 88.55 / 88.53 | 63.15 / 81.77 / 81.77 | 59.50 / 78.01 / 78.01 |
| E5 remove all external (34) | 99.69 / 99.98 / 99.98 | 82.05 / 97.25 / 97.25 | 72.80 / 94.13 / 94.13 | 69.90 / 93.32 / 93.32 |

Filled cells are F1 / coverage / positive-hit (%); E3 is the unchanged exact
rule baseline. E4a removes the 11 DeepSeek features for the legacy six
structure fields (year/floors/manager/builder/owner/status). E5 is the same
B-34 internal feature set with LightGBM and no external features.

## Feature richness vs LightGBM/HGB

The DeepSeek B generated program used HGB on B-34 with no external features,
but its `_train_model` used `mask_name=False` for training while inference
masked addresses. GPT B masked training. A corrected HGB run was made on the
same B-34 features with address masking in training as well:

| Method | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| DeepSeek B HGB (34 internal, no external; unmasked training, first 1,000 pairs only) | 99.34 | 76.00 | 60.03 | 53.78 |
| LightGBM (34 internal, no external; masked training, full 78,880 pairs) | 99.69 | 82.05 | 72.80 | 69.90 |
| HGB (34 internal, no external; masked training, full 78,880 pairs) | 99.70 | 82.06 | 72.79 | 69.93 |
| DeepSeek B HGB (34 internal, no external; repaired pagination + masks, direct rerun) | 99.39 | 81.21 | 71.80 | 69.04 |
| LightGBM (34 internal + 10 external) | 99.70 | 87.87 | 80.77 | 76.27 |

LightGBM and HGB are essentially identical in the controlled full-data,
masked-training experiment (99.69–69.90 versus 99.70–69.93). The apparent
~16-point advantage over DeepSeek's original HGB code was not a
LightGBM-vs-HGB library difference: the generated code asked for 5,000-row
training pages although the tool caps a page at 1,000 rows, so it trained on
only the first 1,000 of 78,880 pairs and also used unmasked training. After
fixing pagination and masks, the direct DeepSeek code rerun is
99.39 / 81.21 / 71.80 / 69.04, still about 0.3–0.9 below LightGBM; that
residual is implementation-level, not the prior 16-point gap.

At rho=1.0, the original 53.78 run improved to 69.04 after the pagination
and training-mask fixes (15.26 points); the controlled full-data HGB result
is 69.93. The main table's DeepSeek B row now uses the direct repaired code
(99.39 / 81.21 / 71.80 / 69.04), so the Full44 gap is
0.31 / 6.66 / 8.97 / 7.23 (the controlled same-feature HGB gap is
0.00 / 5.81 / 7.98 / 6.34). The remaining difference is mainly the ten
external features plus less than one point of code-implementation residual.
The original 99.34 / 76.00 / 60.03 / 53.78 result is retained here as the
historical as-generated code record, not the current main-table row. B uses
the same 78,880 training pairs, so no extra training rows were introduced.

LightGBM/HGB library choice is not the new advantage. The new advantage is
the 44-dimensional feature schema (34 B internal fields plus 10 external
features), correct train/inference masking, and the external features kept
exclusively by Full Model.

## Artifacts

- Experiment script: `.audit_work/llm_exp/full_model_expanded_b.py`
- Sharded feature builder: `.audit_work/llm_exp/full_model_expanded_b_shard.py`
- Combine script: `.audit_work/llm_exp/full_model_expanded_b_combine.py`
- Full metrics: `.audit_work/llm_exp/full_model_ext_b/comparison.json`
- Ablation metrics: `.audit_work/llm_exp/full_model_ext_b/ablation_comparison.json`
- Matched masked-training HGB comparison: `.audit_work/llm_exp/full_model_ext_b/hgb_masked_comparison.json`
- Feature matrices: `.audit_work/llm_exp/full_model_ext_b/features/`
