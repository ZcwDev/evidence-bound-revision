# Citation & Fact Verification Skill (`citation-fact-verification`, R2)

面向科研论文与科研材料的**引用与事实核验** Skill，围绕论断-引文语义对齐、结构化双坐标证据定位、词元边界安全双源逐字摘录、缺失文献零编造路径约束、SHA-256 来源清单与可操作结构化不确定性报告，产出可逐条回查复核的结构化审查结果。

## 目录结构

- `SKILL.md`：Skill 本体与核心审查流程（供 Agent 加载执行）。
- `scripts/fact_verify_audit.py`：确定性引用与事实核验审计 CLI（纯 Python 3.9+ 标准库），提供 `inventory`、`verify-checks`、`verify-result` 三个子命令。
- `references/scorecard.md`：五档支持判定、结构化双坐标定位契约、六类审查面、严重度分级与全字段 `uncertainties` 规范。
- `example/`：完全合成的最小调用示例（仅用于演示接口与工作流，不代表正式评测案例）。

## 环境依赖

- Python 3.9+（仅使用标准库，零第三方依赖）。
- 处理 PDF 原稿或参考文献时，建议使用系统已安装的 `pdftotext -layout` 转换为带换页符 `\f` 的 UTF-8 文本后再运行校验。

## 快速使用流程

### 1. 材料清点与缺失文献识别（`inventory`）
对原稿与全部可用参考文献计算 64 位小写十六进制 SHA-256（可移植相对路径），并将不在快照中的预期参考文献显式标记为 `path: null`、`available: false`：
```bash
python3 scripts/fact_verify_audit.py inventory \
  --root example \
  --expected-refs example/expected_refs.json \
  --output /tmp/inventory.json
```

### 2. 论断-引文双源核验（`verify-checks`）
校验每条核查记录的结构化双坐标定位（`{document_page, document_line, file_line}` 或 `{section, page, line, file_line}`）、词元边界安全双源逐字摘录、五档判定合法性；拒绝裸字符串定位、拦截编造摘录，并严禁对不可获取来源编造不存在的文件名或越界判定：
```bash
python3 scripts/fact_verify_audit.py verify-checks \
  --checks example/checks.json \
  --root example \
  --output /tmp/checks-audit.json
```

### 3. 交付结果契约核验（`verify-result`）
校验 `result.json` 的 `case_id`、`status`、可移植相对 `sources` 及实测 64-hex `sha256`、缺失来源 `path: null` 约束与全字段结构化 `uncertainties`（`{id, type, severity, affected_items, description, resolution_needed}`）；只要存在任意不可获取文献，强制要求 `status: "partial"` 且包含 `type: "source_unavailable"`：
```bash
python3 scripts/fact_verify_audit.py verify-result \
  --result example/result.json \
  --root example \
  --output /tmp/result-audit.json
```

## 适用边界与异常处理

- **适用场景**：论文引文支持判定、事实与数值跨区/跨文献核对、过度外推与引文扭曲识别、来源版本与撤稿线索核查、论证链与学术规范审查。
- **不适用场景**：论文语言润色、文献综述撰写、数据分析建模、替代作者下最终学术结论。
- **异常处理**：当引文全文不在输入快照中或不可解析时，对应条目必须标记 `unverifiable_source_unavailable` 且 `source_file`/`path` 置为 `null`（严禁推测文件名），最终 `result.json` 必须设为 `status: "partial"` 并在结构化 `uncertainties` 中写明 `severity` 与 `resolution_needed`。

## 自查清单

1. 先执行 `inventory`，确认所有可用文件已记录可移植相对路径与 64-hex SHA-256，缺失文献 `path` 为 `null`。
2. 所有论断-引文核查条目使用结构化双坐标定位并通过 `verify-checks`（退出码 `0`）。
3. 最终 `result.json` 保留原 `output_contract` 字段并通过 `verify-result --root ...`（退出码 `0`）。
