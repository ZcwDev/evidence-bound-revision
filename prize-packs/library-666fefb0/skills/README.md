# 文献与资料自动分类 Skill (`literature-auto-classify`)

本 Skill 面向科研文献库与混合资料目录，提供**内容驱动的层次自动分类、受控多标签标注、跨学科消歧边界、置信度校准、SHA-256 精确去重、版本链区分、可逆规范落盘及非阻塞 Harbor 契约审计**。

## 1. 适用范围与事实边界

- **适用场景**：批量盘点多类型科研资料（Markdown/TXT/CSV/JSON、真实 PDF 文本提取与扫描件 OCR、Office 归档）；依据工单或资料库声明的 taxonomy 分配唯一 `primary_label` 目录归属与受控 `secondary_labels`；基于 SHA-256 识别精确重复；保留预印本/正式版/修订版/补充材料版本关系；按模板可逆命名并真实落盘到 `/app/output`。
- **明确不负责**：单篇文献精读、全文翻译、论文写作润色及外部文献检索发现。
- **事实铁律**：严禁仅凭文件名猜类，严禁编造缺失作者/年份/DOI、未提供的原始 PDF、私有 Zotero 记录或出版商修订历史；空文件、损坏/加密/无文本层扫描件及边界模糊文件必须诚实标为 `unreadable` / `unclassified` / `needs_review`，并将顶层 `status` 设为 `partial`。

## 2. 运行依赖与目录结构

- **运行环境**：Python 3.9+ 标准库，**零第三方依赖**，UTF-8 / 中文路径安全。
- **包结构**：
  - `SKILL.md`：Agent 执行指令（使用 `/skills/weekly-skill/scripts/classify_audit.py` 绝对路径，原样保留原生 `output_contract`）。
  - `scripts/classify_audit.py`：默认非阻塞（退出码 `0`，加 `--strict` 返回非零）的盘点、分类与契约审计 CLI。
  - `references/scorecard.md`：覆盖 5 大评分维度、跨学科消歧与置信度校准的交付前自查清单。
  - `example/`：明确标注为**合成数据**的最小端到端示例。

## 3. CLI 命令参考 (`/skills/weekly-skill/scripts/classify_audit.py`)

所有子命令**默认退出码为 `0`**，输出包含 `ok`、`strict`、`summary`、`errors`、`warnings` 的结构化 JSON；传入 `--strict` 时若 `errors` 非空则返回退出码 `1`（用于 CI 与单元测试）。

### 3.1 `inventory`

```bash
python3 /skills/weekly-skill/scripts/classify_audit.py inventory \
  --root <SOURCE_DIR> \
  --output /app/work/inventory.json
```

### 3.2 `verify-classification`

```bash
python3 /skills/weekly-skill/scripts/classify_audit.py verify-classification \
  --taxonomy /app/work/taxonomy.json \
  --assignments /app/work/assignments.json \
  --root <SOURCE_DIR> \
  --min-confidence 0.7 \
  --output /app/work/classification_audit.json
```

核验核心缺陷（记入 `errors`）：
1. **100% 文件守恒**：零遗漏（`dropped_file`）、零重复分配（`duplicate_assignment`）、零虚构或越界路径（`fabricated_file` / `unsafe_or_invalid_path`）。
2. **词表与多标签合规**：零词表外标签（`invented_primary_label` / `invented_secondary_label`）、主标签必须标量、主副不重复。
3. **置信度、理由与逐字证据**：已分类可读文件须提供非空 `rationale` 与逐字匹配原文的 `evidence`（支持 `locator` 及整数 `line_start`/`line_end`），阻断无证据高置信度（`confidence_without_evidence`）与虚构引文（`unverified_evidence_quote`）。
   - 每份 assignment（含 `needs_review`）至少 **2 条** evidence：L1 标题行逐字引文 + 正文行逐字引文。少于 2 条报 `single_evidence_snippet`，缺标题行/正文行分别报 `missing_title_line_evidence` / `missing_body_evidence`（warning，不阻塞）。
   - `verified_metadata.title_source` 必须是 `locator` + 逐字引文；只有 locator 报 `title_source_without_quote`，引文与原文不符报 `unverified_title_quote`（error，防伪造标题）。
4. **不可读/空/损坏文件诚实处置**：阻断对空文件、二进制损坏文件或未提取正文的容器文件强行标注 `classified`（`unreadable_claimed_classified`）；真实 PDF/DOCX 须声明 `extraction_method` 与提取引文。
5. **边界与低置信度不确定性**：支持结构化对象或纯字符串 `uncertainties`，兼容 `/input/...` 绝对路径与相对路径。

### 3.3 `verify-result`

```bash
python3 /skills/weekly-skill/scripts/classify_audit.py verify-result \
  --result /app/output/result.json \
  --root <SOURCE_DIR> \
  --output /app/work/result_audit.json
```

兼容原生 `output_contract`（支持 `completed`/`complete`/`partial`/`failed`/`insufficient_evidence`，支持纯字符串或对象 `sources`/`uncertainties`，支持 `/input/...` 与 `/app/...` 路径，可选 `sha256` 在声明时严格核验），同时严格阻断存在未解项时的虚报完成（`dishonest_completed_status`）及 `recovery_steps` 泄漏内部脚本路径。

### 3.4 `verification-summary`

```bash
python3 /skills/weekly-skill/scripts/classify_audit.py verification-summary \
  --classification-audit /app/work/classification_audit.json \
  --result-audit /app/work/result_audit.json \
  --inputs-root <SOURCE_DIR> \
  --output-root /app/output \
  --output-artifact /app/output/result.json \
  --output-artifact /app/output/report.md \
  --output-artifact /app/output/organized \
  --placeholder /app/output=<OUTPUT_DIR> \
  --output /app/output/verification_summary.json
```

生成可复核的最终交付件 `verification_summary.json`：两套审计的命令、退出码、errors/warnings 计数、脚本 SHA-256，以及输入语料与输出交付物的逐文件 SHA-256/字节数。它不是 work 日志，不放在 `audit/` 子目录；报告只引用它，不引用缺失路径。

## 4. 最小自查

```bash
python3 /skills/weekly-skill/scripts/classify_audit.py inventory --root example/corpus --strict
python3 /skills/weekly-skill/scripts/classify_audit.py verify-classification \
  --taxonomy example/taxonomy.json --assignments example/assignments.json --root example/corpus --strict
python3 /skills/weekly-skill/scripts/classify_audit.py verify-result \
  --result example/result.json --root example/corpus --strict
```
