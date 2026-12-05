# Citation & Fact Verification Skill (`citation-fact-verification`)

面向科研论文与科研材料的**引用与事实核验** Skill，围绕论断-引文语义对齐、双源逐字摘录与精确定位、数值/方向/范围保真核查、来源可靠性与诚实部分结果报告，产出可逐条回查复核的结构化审查结果。

## 目录结构

- `SKILL.md`：Skill 本体与核心审查流程（供 Agent 加载执行）。
- `scripts/fact_verify_audit.py`：确定性引用与事实核验审计 CLI（纯 Python 3.9+ 标准库），提供 `inventory`、`verify-checks`、`verify-result` 三个子命令。
- `references/scorecard.md`：五档支持判定、六类审查面、严重度分级与结构化不确定性分型对照表。
- `example/`：完全合成的最小调用示例（仅用于演示接口与工作流，不代表正式评测案例）。

## 环境依赖

- Python 3.9+（仅使用标准库，零第三方依赖）。
- 处理 PDF 原稿或参考文献时，建议使用系统已安装的 `pdftotext -layout` 转换为带换页符 `\f` 的 UTF-8 文本后再运行校验。

## 快速使用流程

### 1. 材料清点与缺失文献识别（`inventory`）
对原稿与全部可用参考文献计算 SHA-256（使用可移植相对路径），并显式标记缺失、空文件或不可读取的预期参考文献：
```bash
python3 scripts/fact_verify_audit.py inventory \
  --root example \
  --expected-refs example/expected_refs.json \
  --output /tmp/inventory.json
```

### 2. 论断-引文双源核验（`verify-checks`）
校验每条核查记录的原稿定位与逐字原稿摘录、来源定位与逐字来源摘录（词元边界安全，防止截断数字/正负号/词元）、五档判定合法性，拦截编造摘录，并禁止对不可获取来源给出 `supported` / `partially_supported` / `contradicted` / `misattributed`：
```bash
python3 scripts/fact_verify_audit.py verify-checks \
  --checks example/checks.json \
  --root example \
  --output /tmp/checks-audit.json
```

### 3. 交付结果契约核验（`verify-result`）
校验 `result.json` 的 `case_id`、`status`、`sources` 与结构化分型 `uncertainties`；只要存在任意不可获取的参考文献，强制要求 `status` 为 `partial` 且包含 `type: "source_unavailable"` 的不确定性记录：
```bash
python3 scripts/fact_verify_audit.py verify-result \
  --result example/result.json \
  --output /tmp/result-audit.json
```

## 适用边界与异常处理

- **适用场景**：论文引文支持判定、事实与数值跨区/跨文献核对、过度外推与引文扭曲识别、来源版本与撤稿线索核查、论证链与学术规范审查。
- **不适用场景**：论文语言润色、文献综述撰写、数据分析建模、替代作者下最终学术结论。
- **异常处理**：当引文全文不可获取、仅提供摘要、PDF 无法解析或外部撤稿信息无法在线核验时，对应条目必须标记 `unverifiable_source_unavailable`，最终 `result.json` 必须设为 `status: "partial"` 并在结构化 `uncertainties` 中说明影响范围。

## 自查清单

1. 先执行 `inventory`，确认所有可用文件已记录 SHA-256，缺失文献已显式列出。
2. 所有论断-引文核查条目通过 `verify-checks`（退出码 `0`）。
3. 最终 `result.json` 保留原 `output_contract` 字段并通过 `verify-result`（退出码 `0`）。
