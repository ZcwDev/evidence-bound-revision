# 文献检索覆盖率审计

本地入口使用 Python 3.9 标准库。已声明四件交付时先运行 `python3 /skills/weekly-skill/local_audit.py start`。平台默认为 `/input`、`/app/work`、`/app/output`，本地可使用 `--input`、`--work`、`--output`。首交记录任务、范围和逐条查询声明，尚未观测的计数保留未知。首次命令同时生成参考表表头。

从工单指定的独立范围与身份原件完成参考表后运行 `python3 /skills/weekly-skill/local_audit.py finish`。下面只演示表格式。用真实输入相对路径和原件定位替换示例。

```text
ref	doi	title	scope_evidence	identity_evidence	note	authors	disposition
A01	10.9999/example	Example verified work	reference/registry.csv#line 2	reference/article.pdf#p.1	Title and author verified	Example Author	included
A02		Example unresolved work	reference/registry.csv#line 3	reference/packet.txt#line 5	Original identity page missing		included
		Example out-of-scope paper	reference/registry.csv#line 4		Editorial outside the declared scope		excluded
```

工单明确可用后续快照时，使用 `--compare-snapshot EARLY=LATER`。要求后续快照探针且在同源已执行事件中只有一个后续版本时，可从声明自动选用；条件不唯一时保留未知。工单授权了对照库时，使用 `--compare-source jats`。材料明确说明字段不可搜索时，使用 `--unavailable crossref:abstract`。首交后可纠正参考表，冻结后的变更应在新的工作目录复算。局部失败保留首交和参考冻结。重放程序读取原输入。变更来源原件后须重新建立参考集和回放证据。

已核实的出版物 DOI 形成参考命中。每份输出使用同一组原始定位和漏检记录。漏检区分导入状态、字段命中与年限，列出实际足以恢复的单因素探针、经观测支持的联合探针以及不可观测条件。需人工身份裁决或由独立结构化参考文件自动选择范围时，请使用下方既有入口。

# 检索覆盖与遗漏复核

面向科研文献检索审计的 Agent Skill，支持在冻结独立参考集的前提下完成**去重与冲突检测、覆盖率复算、逐批身份核验、行级漏检归因、定向补检评估与最终交付门禁校验**。

## 目录结构

```text
submission/
├── SKILL.md                  # Agent 调用指令与端到端审计流程
├── README.md                 # 本说明文档
├── audit_snapshots.py         # 从先验冻结到独立可搬迁的离线交件
├── replay_core.py             # 逐次回放、原始与唯一计数、未观测和反事实
├── first_evidence.py          # 从先验原件保存首份参考身份与处置证据
├── tabular_reference.py       # 引用表原始行、DOI 和歧义处置
├── local_declarations.py      # 本地日志声明与来源定位
├── coverage.py               # 常规参考集覆盖率、版本裁决(identity_reviews)与补检增量审计
├── batch_identity.py         # 逐批到达的命名空间文档键身份核验与历史快照审计
├── scripts/
│   └── search_audit.py       # 确定性去重、计划覆盖/泄漏检查与 result.json 契约门禁
├── references/
│   └── scorecard.md          # 对齐评分维度与失效模式的交付前自查清单
└── example/                  # 合成最小调用示例（仅用于演示接口，非正式案例结果）
    ├── README.md
    ├── sample_records.json
    ├── sample_plan.json
    ├── sample_results.json
    ├── sample_result.json
    ├── sample_coverage_input.json
    └── sample_batch_input.json
```

## 运行环境与依赖

- Python 3.9+，**零第三方依赖**（全部脚本仅使用 Python 标准库）。
- 无需预先安装额外包；平台加载后路径通常位于 `/skills/weekly-skill/`。

## 脚本与调用方式

### 从原件先冻结参考身份

在题给独立参考清单与原工单给出的范围确定后，运行 `python3 first_evidence.py CASE REFERENCE OUTPUT`。`REFERENCE` 是相对原件目录的 BibTeX、JSON 列表、单记录、Crossref 留存导出、UTF-8 CSV 或 TSV。输出目录已存在且与原件目录独立。明确使用 `--all-entries` 指定全部条目，或用 `--where 'volume=2,issue=1|2'` 表达范围，重复选项取并集。可选 `--manifest` 验证清单摘要，`--id-prefix` 仅用于原工单要求的顺序编号。原工单明确提到待核登记却在所选清单中缺失时，用 `--expected-unresolved-from` 引用对应说明，名义分母保留为未知。若清单可唯一定位工单指定的待核条目，可追加 `--unresolved-where '字段=值'`，并保留该行及原件说明。

表格首行提供字段名。脚本从 DOI 字段或指向 DOI 解析器的链接读取 DOI，保留原始数据行与待核标识。引号内的逗号、制表符和换行均按原件保留，引用行号从 1 开始。重复 DOI 关联到原始顺序中最先纳入的行；从原件生成的前缀编号保留重复行占用的序号。普通链接中嵌入的 DOI 文字需要进一步核对。

首证、目录回放、独立回放器和通用去重采用同一 DOI 规范化。解析器地址的路径仅做一次百分号解码。裸 DOI 和 DOI: 标识中的保留符按字面比对。回放结果通过文件摘要与来源位置定位原始值。引用先验、目录响应和通用去重输入会检查顶层大小写变体和 ids 内的 DOI。规范化后不一致时，按记录位置报错并停止计数。

加 `--include-local-log-facts` 可绑定工单指定的原始查询日志。查询条件、日志声明状态和快照入库清单带 JSON 指针及原件摘要。原始查询计数、各阶段命中与遗漏仍待回放。

输出可复核的原始位置、选入和排除、DOI 查重、已验证分母和待核身份。尚未重放时覆盖率为 `null`，查询和遗漏处于待评估状态。仅创建一次阶段 `result.json`，已有结果保留，最终检索、归因及交付仍走以下流程。含未展开 BibTeX 宏或无法识别的数据导出需要人工从原件核实并沿用既有输入接口。

### 1. 去重与跨源元数据冲突检测（`scripts/search_audit.py dedup-records`）

```bash
python3 scripts/search_audit.py dedup-records \
  --records example/sample_records.json \
  --output /tmp/dedup_out.json
```
- 先处理相同 DOI，再处理 PMID 或 arXiv ID（去版本号 `vN`），最后处理规范化的 `title + year`。相容链路可合并。弱证据连接到多个不同已知标识时，保留已有确切记录并在 `unresolved_identity_groups` 列出待核组和原始行索引。涉及尚无 DOI 的待核簇标为 `pending_identity`。此时 `unique_count` 是输出记录数，审定分母还需回查连接证据。
- 保留每条合并记录的完整来源溯源（`provenance`、`sources`、`raw_identifiers`）。
- 自动标记跨源元数据冲突（`year`、`author`、`venue` 不一致），并以 `identifier_conflict_pairs` 保留同 `title + year` 的直接标识冲突。此通用工具保留原行溯源。离线快照的原始命中直接按原日志和原件回放，不将去重结果回填作原始行。

### 2. 参考集覆盖率与版本裁决（`coverage.py`）

```bash
python3 coverage.py example/sample_coverage_input.json /tmp/coverage_out.json
```
- 计算基线、补检与合并覆盖率、遗漏率、逐条命中状态与补检增量。
- 支持 `identity_reviews`（`scope=document` 与 `scope=work`）、参考集重名预警（`potential_reference_duplicates`）、跨窗口多 DOI 待定（`pending_identity`）及失败查询的诚实 `null` 口径。

### 3. 逐批候选身份审计（`batch_identity.py`）

```bash
python3 batch_identity.py example/sample_batch_input.json /tmp/batch_out.json
```
- 按批次到达顺序追踪命名空间文档键确认、待核项、401/403 `unobserved` 限制及冲突引发的确认撤销（`revoked_reference_ids`），同时保持早期快照不变。

### 4. 计划覆盖与排除记录泄漏门禁（`scripts/search_audit.py verify-coverage`）

```bash
python3 scripts/search_audit.py verify-coverage \
  --plan example/sample_plan.json \
  --results example/sample_results.json
```
- 校验 `required_queries`、`required_facets`、`inclusion_criteria`、`exclusion_criteria` 是否全部落实。
- 显式报告零命中查询（`zero_hit_queries`）和失败查询（`failed_queries`），禁止静默忽略。
- 检查最终综合集（`final_synthesis` / `included_records`）中是否存在被排除、撤稿或未核验记录泄漏（`leaked_records`）。
- 校验通过退出码为 `0`，存在缺口或泄漏退出码为 `1`。

### 5. 最终结果契约门禁（`scripts/search_audit.py verify-result`）

```bash
python3 scripts/search_audit.py verify-result \
  --result example/sample_result.json
```
- 校验 `case_id`、`status`、`sources`、`uncertainties` 完整性。
- 只要任何数据库/接口/查询出现失败、超时、限流（429）或 4xx/5xx 异常，强制 `status` 必须为 `partial`（若误报 `complete` 则返回退出码 `1` 并列出触发项）。
- 该命令面向带 `uncertainties` 字段的通用结果。离线四件按原 case.json 的状态和字段约定做搬迁回放及交件复核。

## 适用边界与失败处理

- **不替代全文阅读与正式系统综述纳排**：覆盖率仅在冻结参考集和已观测查询窗口内成立。
- **不外推在线全库**：离线或受限接口按实际留存响应与行号核查，缺观测时保留 `null` 与 `partial` 状态，不补造文献。
- **异常处置**：输入 JSON 缺失必填键、重复 ID 或违反状态/记录一致性（例如 HTTP 403 却记录为已观测）时，脚本直接返回非零退出码与明确错误信息，避免静默产出失真指标。

## 离线快照回放

使用 Python 3.9 或更高版本和标准库。先审阅工作单与所有材料的处理授权，只处理可信、体量适中的本地格式。输入为只读目录，命令在包根运行。外部检索、模糊实体判断、原文自动解读与网络服务不属于这个入口。

下列命令是调用示例。把变量设为当前任务的绝对路径。只在工作单明确要求独立清单全收及以下检索约定时运行。

```sh
python3 -B audit_snapshots.py "$input/case.json" "$reference_path" "$out" --all-entries --literal-local-log
(cd "$elsewhere" && python3 -B "$out/replay.py" "$input") > "$elsewhere/check.json"
```

其中 reference_path 为独立清单相对输入目录的路径。out 和 elsewhere 应当预先创建，彼此独立并位于输入目录之外，out 最初须为空。比较 check.json 与落盘 result.json 时按 JSON 数据而非键顺序核对。未完成的步骤不得声称通过。

### 入口条件

- case.json 给出 case_id、reference_rule、local_log 和 output_contract。契约必须允许 partial，要求 result.json、coverage.csv、report.md 和 replay.py。csv_header 依次为 ref、doi、baseline、expanded、after_targeted、first_query、baseline_reason、evidence。其他命名或字段另行按任务导出。首证的 --where、--id-prefix、--manifest、--expected-unresolved-from、--unresolved-where 均可沿用。--manifest 格式为含 file、sha256 的数组，应覆盖先验和每个已读响应文件。
- 本地日志 snapshots 按快照名给出含 file、source、布尔 imported 的条目列表。只回放激活的数据。queries 按 baseline、expanded、targeted 的先后给出 id、stage、snapshot、source、state、field 和谓词。executed 表示实际可回放。timeout 与 blocked 的所有未观测计数保持空值。不会让补检、后到数据或独立对照替代这些观测。
- 查询只适用于明确约定的字面短语、包含端点的 year 双元素数组、字段缺年时不满足年份限制的情形。any 中任一短语经解码、空白合并及 casefold 后为子串即命中。doi 与 id 用 value，前者按标准化 DOI 等值，后者严格区分大小写。Crossref 的 message 或 message.items 使用 title、DOI、issued.date-parts，不检索摘要。OpenAlex 的 results 或单记录使用 display_name、doi、publication_year、id。JATS 的 front/article-meta 使用 DOI、电子出版年份、文章标题和摘要。电子年份支持 pub-type="epub" 和 date-type="pub" publication-format="electronic"，同篇电子年份冲突时停止回放，印刷日期及非出版日期不纳入。其他字段、缺 DOI 的响应、标识冲突和复杂分组需保留原件并单独处置。
- --compare-fields 在存在相应字段时切换标题和摘要。--compare-source 选择明确允许独立核对的另一来源。--compare-snapshot 指定实际授权的后续快照名。这些诊断重用已有谓词，不触发外部查询。若工单限制本地诊断次数或未授权这些对照，不启用。本地入口会在基线文本查询上测试放开词项、放开年份及其联合效果。核对这些变式也符合原工单。对跨源比较应另看导入清单及字段覆盖。
- 默认在指定登记无法定位时保留名义总体未知。若原件明确以当前列册定义范围，才可显式使用 --nominal-listed，列册内名义分母计算唯一 DOI 和保留的未核实条目，只表征列册范围，工单所称更大总体仍待核。不能通过减少分母来消去未核实记录。
- 例如先验有两条可核文献，一次检索读到同一条两次，另读到一条范围外记录。则原始数 3、唯一工作 2、新增参考命中 1、累计可核覆盖 1/2。若后一次超时，累计已确认数保持不变，本次新增未知。这个例子只说明口径。
- 输出目录应先保留原首证，再完成日志、CSV、报告和由本包可读源码组成的独立回放器。回放器只内嵌选择条件、引用清单和所读文件的指纹，不存储答案。若校验失败，首证可能单独留存。另建目录更正，不得覆盖或将其冒充完整输出。报告提交前，人工核对指定诊断是否齐全，复查标识冲突、作者与日期、是否有适用的题给回退规则和仍待复核的其他条目。
