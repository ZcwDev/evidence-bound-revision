# Manuscript Methods & Statistics Audit Skill (`manuscript-methods-audit`)

面向科研论文与科研材料的**研究方法与统计审查** Skill，围绕研究设计、变量定义、统计方法、样本量与结果报告五个核心维度产出可逐条回查原文、严重度校准且可独立复核的审查单。

## 目录结构

- `SKILL.md`：Skill 本体与核心审查流程说明（供 Agent 加载执行）。
- `anchors.py`：原文锚点索引与词元边界安全的引文核验工具（纯 Python 3.9+ 标准库，支持 JATS XML 与带 `\f` 换页符的 UTF-8 文本）。
- `scripts/review_audit.py`：确定性审稿审计门禁工具（纯 Python 3.9+ 标准库），提供 `verify-issues`、`check-consistency`、`verify-result` 三个子命令。
- `references/scorecard.md`：五维审查清单、缺陷信号类型、严重度分级与总体建议一致性对照表。
- `example/`：最小可运行调用示例（仅用于演示输入/输出接口，不代表正式评测案例）。

## 环境依赖

- Python 3.9+（仅使用标准库，无第三方包依赖）。
- 处理 PDF 原稿时，建议使用系统已安装的 `pdftotext -layout` 转换为带换页符 `\f` 的 UTF-8 文本后再建立锚点索引。

## 快速使用流程

### 1. 原文锚点索引与摘录核验（`anchors.py`）
```bash
python3 anchors.py index manuscript.txt work/anchors.json
python3 anchors.py verify work/anchors.json work/claims.json output/evidence-check.json
```

### 2. 审查条目核验（`scripts/review_audit.py verify-issues`）
检查每条 `critical`/`major`/`minor` 问题是否具备精确原文定位（节/页/行/表/图）、逐字摘录是否在原稿中真实存在（且不截断数字或词元）、是否包含判断依据及可操作修改建议，并拦截编造引文或编造未报告实验结果的建议：
```bash
python3 scripts/review_audit.py verify-issues \
  --review example/review.json \
  --manuscript example/manuscript.txt \
  --output /tmp/issues-audit.json
```

### 3. 结论一致性与完整性核验（`scripts/review_audit.py check-consistency`）
检查总体审稿建议（`accept` / `minor_revision` / `major_revision` / `reject`）是否与已核验的 `critical`/`major` 方法学与统计缺陷数量相匹配，并检查 `strengths`、`limitations` 与 `ethics_reproducibility` 是否齐全：
```bash
python3 scripts/review_audit.py check-consistency \
  --review example/review.json \
  --output /tmp/consistency-audit.json
```

### 4. 交付结果契约核验（`scripts/review_audit.py verify-result`）
验证 `result.json` 包含合法的 `case_id`、`status`、`sources`、`uncertainties`；若补充材料、附录、原始数据或代码不可获取，则强制要求 `status` 为 `partial` 且明确记录不确定性：
```bash
python3 scripts/review_audit.py verify-result \
  --result example/result.json \
  --output /tmp/result-audit.json
```

## 适用边界与异常处理

- **适用场景**：论文或科研材料的实验/研究设计审查、变量与分母路径核对、统计方法适配性检查、效应量与置信区间/p 值复算、结果报告规范审查。
- **不适用场景**：文献检索与系统综述、全文翻译、英文润色、代写最终投稿决策。
- **异常处理**：遇到缺页、扫描件 OCR 低质量、图表无法解析、统计输出或补充材料/代码缺失时，明确记录受影响范围与缺失材料，将结果状态设为 `partial` 并在 `uncertainties` 中列出边界，不凭空补齐缺失信息。

## 自查清单

1. 所有 `critical`/`major`/`minor` 意见均通过 `verify-issues`（退出码 `0`）。
2. 总体建议与缺陷严重度分布通过 `check-consistency`（退出码 `0`）。
3. 最终 `result.json` 保留题给 `output_contract` 字段并通过 `verify-result`（退出码 `0`）。
