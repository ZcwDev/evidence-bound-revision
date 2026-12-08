---
name: literature-auto-classify
description: Content-grounded scientific literature and research-artifact auto-classification with hierarchical taxonomy, controlled multi-label tags, confidence calibration, interdisciplinary disambiguation, SHA-256 deduplication, version-lineage preservation, reversible disk organization, and non-blocking Harbor contract auditing.
---

# 文献与资料自动分类 (Literature & Research-Artifact Auto-Classification)

面向科研文献库与混合资料目录的真实内容分类、受控标签生成、可逆规范命名、SHA-256 去重、版本链区分及批量落盘整理（审计脚本纯 Python 3.9+ 标准库，无第三方依赖）。

## 1. 读取工单、原生契约与全量盘点

1. 完整读取 `/input/case.json`、`task.md` 及源目录，锁定 `case_id`、目标分类体系（taxonomy）、命名/目录规范与全部原生 `output_contract` 字段（原样保留其键名与路径格式，不擅自改写）。
2. 先对源目录执行确定性盘点（UTF-8/中文路径安全，计算 SHA-256、字节大小与 POSIX 权限，识别精确重复、潜在版本族、符号链接与不可读/二进制文件）：
   `python3 /skills/weekly-skill/scripts/classify_audit.py inventory --root <SOURCE_DIR> --output /app/work/inventory.json`
3. **多格式真实正文核验（严禁凭文件名猜类）**：
   - UTF-8 文本/Markdown/CSV/JSON 直接读原文；真实 PDF 用 `pdftotext` 或 Python PDF 库提取正文（无文本层扫描件用 `pdf-render` + `tesseract` OCR 并标注 `extraction_method`）；Office/归档先检结构再判可读性。
   - **严禁**仅凭文件名关键词猜类别，也**严禁**编造缺失的作者、年份、DOI、未提供的原始 PDF、私有 Zotero 记录或出版商修订历史。

## 2. 层次分类、受控多标签与跨学科消歧边界

1. **单一主类 + 受控副标签**：将工单或资料库声明的词表固化到 `/app/work/taxonomy.json`（含 `primary_labels` 与可选 `secondary_labels`）。
   - 每份已分类文件赋且仅赋 **1 个** `primary_label`（决定唯一物理目录层级）；`secondary_labels` 标注正交维度（研究对象/方法/材料/文献类型），合并同义词、控制粒度、严禁词表外自造标签或主副重复。
2. **跨学科论文消歧规则（Decision Rules）**：
   - 依**核心科研贡献与主要交付物**定 `primary_label`（例：提出新模型/基准评测归方法/基准类，应用现成算法解决特定物理/生物实验表征归对应实验/领域类），将辅助学科或工具放入 `secondary_labels`，并在 `rationale` 中写明边界判定依据。
3. **置信度校准（Confidence Calibration）与逐字证据**：
   - `>= 0.85`：正文目标/方法/结果与单一主类无歧义吻合；`0.70–0.84`：主类明确但存在次级交叉，须补副标签与消歧说明；`< 0.70`：不得强行归类，路由至 `needs_review`。
   - 每条 `classified` 记录必须附非空 `rationale`；每份 assignment（含 `needs_review`）至少 **2 条**原文逐字 `evidence`：**L1 标题行引文 + 正文行引文**，均带 `locator`/`line_start`/`line_end`/`quote`。`verified_metadata.title_source` 必须同时给出 `locator` 与逐字标题引文，不能只写 locator。

## 3. 精确去重、版本链区分与可逆落盘（六要素齐全）

1. **SHA-256 精确去重 vs 版本保留**：仅 **SHA-256 完全相同** 判为精确重复（保留 1 份规范副本并记录 `duplicate_of`）；同名/同族但哈希不同的预印本、正式版、修订版、补充材料与别名须独立保留，写明 `version_role` 与差异依据，绝不静默覆盖或误删。
2. **真实落盘与命名降级**：保持 `/input` 只读不变，将整理后的目录与文件真实写入 `/app/output`（非仅给建议清单）。只使用工单明确给出的命名模板；工单没有模板时不要自造 `<YYYY>_<FirstAuthor>_<ShortTitle>` 规则，保留原文件名 stem 或用单个 `undated` 前缀，清理非法字符并记入 `naming_policy`；缺失字段不得生成双 `unknown` 占位。
3. **六要素与可回滚记录**：交付清单逐一交代（1）文件类型、（2）核实后元数据、（3）目录层级、（4）精确重复组、（5）版本/别名差异、（6）权限与来源路径；`change_records` 完整记录 `source_path -> target_path`、`sha256`、`action` 及回滚映射，保证重跑幂等。

## 4. 不可读/损坏/模糊文件处置与诚实 `partial`

- 遇空文件、损坏/加密/无文本层扫描 PDF、权限不足或跨主题边界模糊文件，**绝不静默强行归类**：优先使用输入 `taxonomy.json` 已定义的标签；若 `unclassified` 不在该词表中，不得自造，改用 `needs_review` 或 `null` 并在 `uncertainties` 说明（`primary_label` 置 `needs_review` 或 `null`）。
- 在 `uncertainties` 中明确记录受影响文件、`candidate_labels`、**逐文件 `locator` 与逐字短引文**（不要用 `all_corpus_files:L1-L2` 这类合成定位）、原因，并在 `recovery_steps` 给出自包含恢复/复核步骤（不引用内部脚本路径）。`missing_metadata` 的引文必须是“该字段确实缺席”的证据（全文档 absence locator 或明确空字段声明），不能拿标题行/结论行冒充。
- 交付件与 `report.md` 中不得出现内部臂名/版本标签（如 `arm_A`、`r2-candidate`）；标题只描述资料库任务本身。`report.md` 必须自包含：不得引用 `/app/work`、`audit/` 或未随交付的审计文件；审计只写“两套审计 exit 0 / 0 error”并指向随交付的 `verification_summary.json`。报告保持简短，不重复 `result.json` 已有机字段。
- 只要存在任何不可读、未分类、待复核、低置信度、跳过、失败或未解冲突项，顶层 `status` **必须**为 `"partial"`（或 `"failed"`/`"insufficient_evidence"`），严禁虚报 `"completed"` / `"complete"`。

## 5. 预算检查点与非阻塞机器审计

在 Harbor 预算（64 requests / 900s）内，盘点后尽早写出诚实 `partial` 版 `/app/output/result.json`（完整保留 `case_id` 与原生 `output_contract` 字段），再增量完善。审计 CLI 默认返回退出码 `0` 并输出结构化 `errors`/`warnings`（加 `--strict` 可在有错误时返回非零），绝不因原生契约格式差异阻塞工作流：

1. 核验 100% 文件守恒（零遗漏/零重复）、词表合规、逐字证据与理由、边界不确定性：
   `python3 /skills/weekly-skill/scripts/classify_audit.py verify-classification --taxonomy /app/work/taxonomy.json --assignments /app/work/assignments.json --root <SOURCE_DIR> --output /app/work/classification_audit.json`
2. 核验最终结果契约、路径与可选 SHA-256 真实性、诚实 `partial` 规则：
   `python3 /skills/weekly-skill/scripts/classify_audit.py verify-result --result /app/output/result.json --root <SOURCE_DIR> --output /app/work/result_audit.json`
3. 把两套审计汇总为最终交付件 `verification_summary.json`（输出根目录，不要放 `audit/`）：记录命令、退出码、errors/warnings 计数、脚本 SHA-256 与输入/输出哈希摘要：
   `python3 /skills/weekly-skill/scripts/classify_audit.py verification-summary --classification-audit /app/work/classification_audit.json --result-audit /app/work/result_audit.json --inputs-root <SOURCE_DIR> --output-root /app/output --output-artifact /app/output/result.json --output-artifact /app/output/report.md --output-artifact /app/output/organized --placeholder /app/output=<OUTPUT_DIR> --output /app/output/verification_summary.json`
