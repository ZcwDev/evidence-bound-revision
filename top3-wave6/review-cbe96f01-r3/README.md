# Citation & Fact Verification Skill (`citation-fact-verification`, R3)

面向科研论文与科研材料的**引用与事实核验** Skill。R3 在保留 R2 全部核心能力（双坐标定位、词元边界逐字摘录、缺失文献 `path: null` 零编造、SHA-256 清单）的基础上，升级了**原子化论断拆解**、**细微失真分型**、**基于原文摘录的精准替换表述**与**默认非阻塞、兼容原生 `output_contract` 的审计 CLI**。

## 目录结构

- `SKILL.md`：Skill 本体与核心审查流程（供 Agent 加载执行）。
- `scripts/fact_verify_audit.py`：确定性引用与事实核验审计 CLI（纯 Python 3.9+ 标准库），提供 `inventory`、`verify-checks`、`verify-result` 三个子命令；默认非阻塞（退出码 `0`），支持 `--strict` 硬门禁（有 `errors` 时退出码 `2`）。
- `references/scorecard.md`：原子化论断拆解表、五档判定与细微失真分型表、原文锚定改写规范及六类审查面严重度分级。
- `example/`：完全合成的最小调用示例（仅用于演示接口与工作流，不代表正式评测案例）。

## 环境依赖

- Python 3.9+（仅使用标准库，零第三方依赖）。
- 处理 PDF 原稿或参考文献时，建议使用系统已安装的 `pdftotext -layout` 转换为带换页符 `\f` 的 UTF-8 文本。

## 快速使用流程

在 Harbor 运行时容器中，脚本位于 `/skills/weekly-skill/scripts/fact_verify_audit.py`；本地验证可直接用 `scripts/fact_verify_audit.py`。

### 1. 材料清点与缺失文献识别（`inventory`）
```bash
python3 /skills/weekly-skill/scripts/fact_verify_audit.py inventory \
  --root /app/work/materials \
  --expected-refs /app/work/expected_refs.json \
  --output /app/output/inventory.json
```

### 2. 论断-引文与原子子论断核验（`verify-checks`）
校验双源逐字摘录（词元边界安全）、原子 `sub_claims`、`supported` 判定下的数值/方向/显著性一致性及缺失来源零编造约束；兼容 `/input/...` 路径与相对路径：
```bash
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-checks \
  --checks /app/work/checks.json \
  --root /app/work/materials \
  --output /app/output/checks-audit.json
```

### 3. 交付结果契约核验（`verify-result`）
校验 `result.json` 的反编造约束（缺失文献 `path: null`）、真实 SHA-256 校验与诚实不确定性；完全兼容原生 `output_contract` 字段形态（支持 `/input/...` 路径、纯字符串或对象形态的 `sources` 与 `uncertainties`）：
```bash
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-result \
  --result /app/output/result.json \
  --root /app/work/materials \
  --output /app/output/result-audit.json
```

> **默认非阻塞 vs `--strict` 模式**：默认模式始终返回退出码 `0` 并清晰输出 `errors`（真实核验缺陷，必须修复）与 `warnings`（可选质量建议），避免因原生契约形态不同而阻塞 Agent 工作流；在本地 CI 或单元测试中可附加 `--strict`，在存在任意 `error` 时返回退出码 `2`。

## 适用边界与异常处理

- **适用场景**：论文引文支持判定、复合句原子拆解、细微失真识别（范围外推、亚组代总体、相对/绝对风险混淆、方向/数值/显著性反转、张冠李戴）、来源版本与撤稿线索核查、论证链与学术规范审查。
- **不适用场景**：论文语言润色、文献综述撰写、数据分析建模、替代作者下最终学术结论。
- **异常处理**：当引文全文不在输入快照中或不可解析时，对应条目必须标记 `unverifiable_source_unavailable` 且 `source_file`/`path` 为 `null`（严禁编造文件名、摘录或定位），最终 `result.json` 如实标注 `status: "partial"`（或原生契约等价状态）并在 `uncertainties` 中说明影响条目与补核步骤。
