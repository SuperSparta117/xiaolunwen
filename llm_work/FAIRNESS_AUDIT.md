# 三模型 A/B 代码生成公平性检查

检查日期：2026-12-28。只检查协议和生成入口，没有启动训练/验证。

## 1. 三个模型共享的接口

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
| 最大输出 token | 6,000 | 6,000 | 6,000 |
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

这些不是数据泄漏，但也不能声称三个系统完全同构：

- GPT-6 Sol 通过第三方 Responses API；provider 会注入额外系统指令。
- DeepSeek V4.1-Flash 通过官方 chat-completions API。
- Qwen3.5-4B 是本地量化模型（Ollama，24,576 context），推理速度和
  tokenization/上下文能力与两个 API 模型不同。
- 三个模型的服务端实现、tokenizer、模型规模和价格不同；本检查保证的是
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
Qwen3.5-4B 两个任务都运行失败，按失败记录。当前可以报告两个模型的
A/B 结果，但不能宣称“三个模型已经完成公平的 A/B 评测”。
