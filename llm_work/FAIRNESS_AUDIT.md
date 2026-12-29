# 多模型 A/B 代码生成公平性检查

检查日期：2026-12-28。只检查协议和生成入口，没有启动训练/验证。

## 1. 模型共享的接口

Claude Opus 5 使用同一配置（见 §7），下表的 6,000 上限已按最终 10,000
配置更新。

| 项目 | GPT-6 Sol | DeepSeek V4.1-Flash | Qwen3.5-4B |
|---|---|---|---|
| 代码生成入口 | `generate_tools_gpt.py` | `generate_tools_deepseek.py` | `generate_tools_qwen.py` |
| 调用方式 | API，仅工具返回 | API，仅工具返回 | 本地 Ollama，仅工具返回 |
| 用户 prompt | `codegen_prompt_tool_{A,B}.txt` | 同一文件 | 同一文件 |
| 系统 prompt | 无 | 无 | 无 |
| 工具集合 | `TOOL_SCHEMAS` | 同一集合 | 同一集合 |
| 工具返回截断 | 6,500 chars | 6,500 chars | 6,500 chars |
| tool_choice | auto | auto | auto |
| 最大轮数 | 16 | 16 | 16 |
| 最大输出 token | 10,000 | 10,000 | 10,000 |
| temperature | 0.0 | 0.0 | 0.0 |
| 推理开关 | 未显式设置 | thinking disabled | think=false |
| 工作区文件访问 | 否 | 否 | 否 |
| test gold | 工具拒绝 | 工具拒绝 | 工具拒绝 |

Prompt 文件当前 hash：

- A：`15366b275ac6f756…`
- B：`6f564563929508ab…`

三个 runner 都从同一个随任务变化的 prompt 文件读取内容；它们都只通过
`llm_work.tool_dispatch.dispatch_tool` 取得工具结果，没有把项目目录作为
工具暴露给模型。

## 2. 数据协议

- A：`source_tools` 只开放拆分后的
  `数据/protocol_safe/A_mapping_train_validation.csv`、候选 CSV 和 SQL；
  映射中 test 侧 query/candidate 行已删除。
- B：只开放 `B_query_records.csv` 和 `B_candidate_records.csv`；两表独立
  打乱、无配对列、无标签列，原始逐对合并 xlsx 不在 allowlist 中。
- `get_gold_candidates(task, "test", ...)` 直接抛 `PermissionError`；
  validation gold 只用于验证集选阈值。
- Full Model 特征矩阵/特征 schema/特征缓存均未进入 `source_tools` 或 prompt。
- 校验脚本 `llm_work/verify_clean_protocol.py` 当前结果：`clean protocol checks: OK`。

## 3. 模型固有差异（需要保留但应在论文中说明）

这些不是数据泄漏，但也不能声称多个系统完全同构：

- GPT-6 Sol 通过第三方 Responses API；provider 会注入额外系统指令。
- DeepSeek V4.1-Flash 通过官方 chat-completions API。
- Claude Opus 5 通过 mzlone 的 Anthropic-compatible `/v1/messages`；provider 也可能注入额外系统指令。
- Qwen3.5-4B 是本地量化模型（Ollama，24,576 context），推理速度和
  tokenization/上下文能力与 API 模型不同。
- 各模型的服务端实现、tokenizer、模型规模和价格不同；本检查保证的是
  **同一数据、同一 prompt、同一工具接口、同一输出契约、无测试标签**，
  不是把不同模型强行变成同一个模型。

## 4. 当前 A/B 生成产物状态

2026-12-28 已用当前干净配置重新生成六个程序（3 个模型 × A/B）：

- GPT-6 Sol：`tool_generation/gpt6sol_a/code.py`、`gpt6sol_b/code.py`。
- DeepSeek V4.1-Flash：`tool_generation/deepseek_api_a/code.py`、
  `deepseek_api_b/code.py`，通过官方 API 生成，不使用工作区子代理。
- Qwen3.5-4B：`tool_generation/qwen35_4b_a/code.py`、
  `qwen35_4b_b/code.py`。

六份 `code.py` 都通过语法解析并列出目标 `run(task, split, rho, workdir)`
接口。但静态检查发现 Qwen B 有两个顶层 `run` 定义；Qwen A 包含读取
`data/...` 路径并把 SQL 当 CSV 的辅助函数；这些程序还没有全部运行验证。
旧协议/非公平访问下的程序已快照到
`tool_generation_legacy_old_protocol_20261228/`，首轮 6k 预算尝试保存在
`tool_generation_attempt_6k_20261228/`，不得混入新结果。

2026-12-28 已对任务A和任务B执行 validation/test 评测：
GPT-6 Sol 与 DeepSeek V4.1-Flash 均完成四档 rho；Qwen3.5-4B 的任务A
程序抛出 `ValueError: too many values to unpack (expected 2)`，任务B
程序抛出 `FileNotFoundError`，两任务均按失败处理。DeepSeek 的任务A结果
需要在 `source_tools` 单页上限从 200 提高到 10,000 行后才能读取完整的
SQL/候选文件；任务B的 GPT-6 Sol 程序单次请求 1,000,000 行，最终上限统一
提高到 1,000,000 行。时间、费用和每个程序的状态见
[`CODEGEN_RUN_REPORT.md`](CODEGEN_RUN_REPORT.md)。

## 5. 下一步

1. Qwen A/B 的运行时错误需要处理；只有修复或重新生成后，才能加入对照。
2. Full Model 旧结果仍属于旧特征协议，若要和新工具协议比较，需在同一制度下重跑。
3. 如果继续扩展其他模型/任务，需要保持相同的工具上限与协议说明。

## 6. 当前结论

代码生成接口、数据文件和工具协议层面的访问不对称已经修复；
三个模型 × A/B 的程序也已经用当前统一配置生成。任务A和任务B的
GPT-6 Sol、DeepSeek V4.1-Flash 均已完成四档评测并写入表 7.1-1/7.1-2；
Qwen3.5-4B 两个任务都运行失败，按失败记录。该结论对应 2026-12-28 的
三模型状态；2026-12-29 已增加 Claude Opus 5 并统一审计/修复所有程序的
遮蔽协议，见 §7。当前可以报告 GPT-6 Sol、DeepSeek V4.1-Flash、Claude
Opus 5 的 A/B 结果，Qwen3.5-4B 仍按失败记录。

## 7. 2026-12-29 补充：Claude Opus 5 与统一协议审计

Claude Opus 5 的 A/B 代码生成使用与 GPT/DeepSeek 相同的 prompt、工具集合、
无系统 prompt、`tool_choice=auto`、最多 16 轮、6,500 字符工具结果上限、
10,000 output tokens、temperature 0 和强制最终代码轮；入口为
`https://mzlone.top/v1/messages`，两次生成均 3 轮完成。实际生成费用按
网关 `/api/log/token` 的 quota 记录：A 31,530 quota（$0.0631 / ¥0.45），
B 19,139 quota（$0.0383 / ¥0.28），合计 $0.1013 / ¥0.73；验证性调用另计。
费用记录见 `.audit_work/llm_exp/tool_generation/claude_opus5_codegen_cost.json`。

统一审计发现的问题及修复：

- GPT A、DeepSeek A：训练阶段未使用 query/candidate mask；已补为与推理一致。
- DeepSeek A/B：训练对页大小分别为 2,000/5,000，但 `get_train_pairs` 单页上限是 1,000；两程序都只训练了首 1,000 对。已改为 1,000 行分页，恢复全量训练对。
- DeepSeek B：训练阶段 `mask_name=False`；已补为训练遮蔽。
- GPT B：原本训练/推理均遮蔽，无修改。
- Claude A：SQL 实际 20 列，代码按 21 列解析导致空 query；已修列数/lng-lat 索引。
- Claude B：只遮蔽 query；已补 candidate mask；科学计数法 ID 被转成整数；
  已保留原始字符串；逐行 `predict_proba` 改为按 query 批量（等价性能修复）。

修复只改变协议/运行兼容性，不改变分类器、特征定义或外源特征访问。
GPT B 原本合规，直接重跑后结果一致；DeepSeek A/B 在修复训练遮蔽和
1,000 行训练分页后实际重跑；Claude A/B 在修复后实际重跑。四档 F1：

| 任务 | 模型 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|---:|
| A | GPT-6 Sol | 96.49 | 62.52 | 26.40 | 1.91 |
| A | DeepSeek V4.1-Flash | 97.49 | 62.91 | 26.80 | 8.29 |
| A | Claude Opus 5 | 97.38 | 63.13 | 26.94 | 16.58 |
| B | GPT-6 Sol | 98.19 | 76.88 | 58.19 | 47.24 |
| B | DeepSeek V4.1-Flash | 99.39 | 81.21 | 71.80 | 69.04 |
| B | Claude Opus 5 | 99.10 | 76.41 | 62.78 | 60.30 |

Qwen3.5-4B 仍为失败；不将其列入有效结果。完整修复文件和费用日志在
`CODEGEN_RUN_REPORT.md` 的 Claude addendum 与
`.audit_work/llm_exp/tool_generation/`。
