# 交付前自查评分表 (Scorecard)

对应“文献与资料自动分类”五大评分维度及 Harbor 运行时契约，供交付前逐项核验。

## 1. 实际效果（40 分）

- [ ] **真实落盘（15 分）**：按目录层级与命名规则将文件真实整理至 `/app/output`，保持 `/input` 原样只读，不停留在聊天建议清单。
- [ ] **结果正确性（15 分）**：每份 `classified` 文件均有非空 `rationale` 与逐字 `evidence`（`locator` + `line_start` + `line_end` + `quote`）；每份 assignment 至少 2 条 evidence（L1 标题行 + 正文行）；`verified_metadata.title_source` 含 locator 与逐字标题引文；跨学科文献按核心贡献定主类并写明消歧边界；无词表外标签、无凭空编造元数据/DOI。
- [ ] **六要素完整（5 分）**：100% 覆盖输入批次（零遗漏、零重复），逐一交代（1）文件类型、（2）核实元数据、（3）目录层级、（4）SHA-256 重复组、（5）版本/别名差异、（6）权限与来源路径。
- [ ] **可核验与可回滚（5 分）**：保留输入盘点、SHA-256、版本关系、`change_records` 前后路径对照及自包含 `recovery_steps`。

## 2. 使用增益（25 分）

- [ ] **层次分类与受控标签（15 分）**：单一标量 `primary_label` 决定物理目录，受控 `secondary_labels` 避免标签爆炸；精确去重仅以 SHA-256 为准，版本差异独立保留。
- [ ] **置信度校准与幂等（5 分）**：高（`>=0.85`）、中（`0.70–0.84`）、低（`<0.70` -> `needs_review` + `candidate_labels`）边界清晰，重跑输出一致。
- [ ] **机器核验（5 分）**：`classification_audit.json` 与 `result_audit.json` 均 `ok: true` 且 `error_count: 0`；两者已汇总为随交付的 `verification_summary.json`（命令、退出码、计数、脚本 SHA-256、输入/输出哈希）。

## 3. 创新增益（15 分）

- [ ] **跨学科消歧与逐字证据绑定**：将核心贡献判定规则与精确行号逐字引文绑定，阻断凭文件名猜类与无证据高置信度。
- [ ] **契约友好非阻塞审计**：原样尊重原生 `output_contract` 字段、`/input/...` 路径与纯字符串 `sources`/`uncertainties`，不因格式差异内耗预算，同时精准拦截真实分类缺陷。

## 4. 可靠体验（10 分）

- [ ] **多格式与中文路径**：正确处理 UTF-8/中文路径、PDF 文本提取/OCR 标注、特殊字符清理；缺字段时优先保留原名或单一 `undated` 前缀，不生成双 `unknown` 占位。
- [ ] **异常与诚实 `partial`**：对空文件、损坏/加密/无文本层扫描件、符号链接与边界模糊件诚实标注 `unreadable`/`unclassified`/`needs_review`，绝不虚报 `completed`/`complete`。

## 5. 生态贡献与包卫生（10 分）

- [ ] 仅含安全 UTF-8 文本文件（`.md`、`.py`、`.json`、`.txt`、`.csv`），无符号链接、无二进制、无 `__pycache__`、无 `GITHUB_URL.txt`。
- [ ] `example/` 明确标注为合成数据，不含正式赛题答案。
