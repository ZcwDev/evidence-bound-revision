# 自查评分表与交付前核验清单（Scorecard）

本清单对应任务书五个评分维度，供 Agent 或用户在生成最终 `/app/output/result.json` 前逐项自检。

## 1. 实际效果（40 分）
- [ ] **任务完成度**：端到端产出可统计的干净数据表、行级变更记录（`changes`）、冲突清单（`conflicts`）与待确认清单（`issues` / `uncertainties`）。
- [ ] **数值与类型正确性**：十进制精确换算无浮点漂移；最终 `value` 使用原生 JSON 数字（`int`/`float`）且在 `raw_value` 或 `changes[].raw.value` 保留原文字符串；真实数值零按数字保留；缺值处保持 `null`，绝不插补或编造。
- [ ] **结果可核验性**：`scripts/reading_audit.py verify-citations` 通过（返回码 0），使用可移植相对路径、`source_id -> sources[].id` 关联、精确行号范围/元素定位，且逐字引文与数值均落在该行号区间内。

## 2. 使用增益（25 分）
- [ ] **规则可配置**：新增字段别名、单位系数与按来源限定的缺失记号通过外部 `rules.json` 声明，无需修改代码。
- [ ] **自动化核验**：通过 `verify-citations` / `check-conflicts` / `verify-result` 自动拦截裸文件名/绝对路径、悬空 `source_id`、伪造引文、越界行号、字符串数字、跨源上下文串味（`context_bleed_warning`）、折叠缺失语义与静默吞并冲突。

## 3. 创新增益（15 分）
- [ ] **段落与分母边界**：明确区分不同分母/队列、更正公告（`superseded` + `superseded_by`）与跨定位冲突；禁止把正文限定词串味到独立表格行。
- [ ] **细分缺失语义与诚实闸门**：将 `not_detected` / `not_reported` / `not_applicable` / `below_loq` / `below_lod` / `pending_clarification` 机器可读细分输出；存在不可读材料或未解冲突/异常时强制降级为 `partial` 或 `insufficient_evidence`。

## 4. 可靠体验（10 分）
- [ ] **幂等与守恒**：同一输入重复运行结果一致，且满足 `input_count == len(normalized) + len(duplicates) + len(issues)`。
- [ ] **异常容错**：未知单位、未声明区域格式、缺省上下文、损坏/缺失源文件均被捕获并结构化报告，不崩溃或静默丢行。

## 5. 生态贡献（10 分）
- [ ] **文档与示例齐全**：`SKILL.md`、`README.md`、`references/scorecard.md`、`example/` 路径与命令一致且全部可独立复现。
- [ ] **示例边界清晰**：`example/` 明确标注为接口示例，不冒充正式评测案例或预制答案。
