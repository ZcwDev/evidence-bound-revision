# Evidence-First Academic Discussion Drafting Skill (`evidence-first-discussion`)

面向科研论文讨论部分的**有据起草与确定性完稿审计** Skill。起草阶段严格分层研究记录、已确认提纲、待核实问题与未来建议；交付前用纯 Python 3.9+ 标准库审计工具拦截无据防御性套话、来源/时间归属偏移、证据力度越界与输出契约泄漏。

## 目录结构

- `SKILL.md`：Skill 本体、来源定级表、四项起草准则与三步审计门禁（供 Agent 加载执行）。
- `drafting_audit.py`（本包 `scripts/` 目录）：确定性讨论草稿审计工具（纯 Python 3.9+ 标准库，无第三方依赖、无网络与个人凭据），提供 `check-hedging`、`verify-attribution`、`check-contract` 三个子命令。
- `references/scorecard.md`：R1–R4 质量维度校准、证据状态对照表（含“未报告 vs 明确未做”）与审计违规码清单。
- `example/`：原创合成的最小可运行示例，仅演示接口与审计调用，不代表官方案例或正式答案。
- `example/DRF-HO-01/`：自建开发夹具，用原始 `findings[].citation` 输入直接演示引文核验，不是平台 A/B 成绩。

## 环境依赖

- Python 3.9+（仅使用标准库，无需安装第三方包）。

## 输入结构

`verify-attribution` 同时接受两种引文记录，不需要预先归一化：

1. **`studies[]` 旧 schema**：每项含 `author`、`year`，可选 `aliases`、`method`、`forbidden_methods`、`doi`。
2. **`findings[].citation` 原生 schema**：`citation` 可以是字符串、字符串列表，或 `{author, year}` 对象。支持 `"Chen et al. (2023)"`、`"Chen et al., 2023"`、`"Chen and Wang (2023)"`、`"陈等（2023）"` 等写法，脚本解析首个作者与年份后匹配。

其余可选结构字段包括 `required_findings`、`temporal_bindings`、`allowed_numbers`、`unit_equivalences`、`not_reported_items`、`outline_unverified`、`reported_limitations`、`future_recommendations`。输入只提供 `findings[].citation` 时，脚本可核验引文作者/年份；数值保真、必需发现覆盖与实体-时点绑定等结构化核验需要输入中同时提供对应字段，缺失时不会伪造通过结论。

## 快速使用流程

先依据真实输入起草 `/app/work/draft.md`，并整理 `/app/work/sources.json` 与 `/app/work/contract.json`，随后依次执行三项检查：

### 1. 防御性表达与提纲漂移检查（`check-hedging`）

检测无依据的防御性套话、空洞叠词及“提纲待核实疑问 → 已证实研究缺陷”漂移，同时显式保留并豁免必要的科学设计边界与阴性结果限定：

```bash
python3 /skills/weekly-skill/scripts/drafting_audit.py check-hedging \
  --draft /app/work/draft.md \
  --sources /app/work/sources.json \
  --output /app/work/hedging-audit.json
```

### 2. 来源覆盖、时间归属与证据力度检查（`verify-attribution`）

核验正文引文（作者、年份、方法）、关键数值及等义写法（如 `1 小时` 与 `60 分钟`、`0.40` 与 `0.4`）、必需核心发现与阴性结果覆盖、实体-测量时点绑定（支持跨句衔接）以及“未报告”不得越界写成“明确未做”：

```bash
python3 /skills/weekly-skill/scripts/drafting_audit.py verify-attribution \
  --draft /app/work/draft.md \
  --sources /app/work/sources.json \
  --output /app/work/attribution-audit.json
```

### 3. 交付契约与缺口披露检查（`check-contract`）

核验最终正文为可直接编辑的纯散文（无 JSON 包裹、无来源清单/自评表/占位符/`case_id` 等元数据泄漏）、字数符合范围，并在存在缺失或冲突输入时确认正文已如实披露缺口（若同时生成 `result.json`，强制校验 `status: "partial"` 与 `uncertainties`）：

```bash
python3 /skills/weekly-skill/scripts/drafting_audit.py check-contract \
  --draft /app/work/draft.md \
  --contract /app/work/contract.json \
  --output /app/work/contract-audit.json
```

## 退出码与报告

- **默认非阻塞**：三项子命令默认退出码 `0`，无论是否检出问题，都在标准输出和 `--output` 文件中给出结构化 JSON。
- **`--strict` 可选**：加上 `--strict` 后，`error_count > 0` 时退出码为 `2`，便于单元测试或 CI 门禁。是否严格退出不改变正文交付格式。
- 报告同时保留 `errors`/`warnings` 与兼容字段 `violations`/`violation_count`。`passed` 表示 `error_count == 0`。

## 开发运行记录（DRF-HO-01）

`example/DRF-HO-01/` 是自建开发夹具，不是官方案例或平台 A/B 成绩。原始 `sources.json` 使用 `findings[].citation = "Chen et al. (2023)"`，不经任何归一化即可运行：

| 项目 | 值 |
| --- | --- |
| 案例 | DRF-HO-01，自建讨论起草夹具 |
| 输出 | `discussion.md`，三段式，390 汉字 |
| 原始 sources | `sources.json`，`findings[].citation` 形式 |
| `check-hedging` | `passed=true`，0 violation，保留 2 个限定 |
| `verify-attribution` | `passed=true`，Chen 2023 引文解析成功，0 violation |
| `check-contract` | `passed=true`，470 非空白字符，位于 350–550 范围 |

r7 讨论稿按“设计+主要结果+Chen 对比 / 次要终点+功效 / 局限+6 个月内皮缺口+后续方向”三段展开，并写全物种、离体与在体条件、材料配方三项差异。审计输出保存在 `checks/antigravity-contest-ops-20261205/drafting-b54a152b-r7-rsi/holdout/arm_r7/work/`，不随 `submission/` 打包。原始 schema 只含 `findings[].citation`，不含 `required_findings`/`temporal_bindings`/`allowed_numbers`，因此该次 `verify-attribution` 只核验引文；完整数值与时点覆盖需在 `/app/work/sources.json` 中补充对应结构字段。

## 适用边界与异常处理

- **适用场景**：根据给定研究记录与带来源状态的提纲起草论文讨论正文，要求发现明确、限定有据、时间与引文归属准确。
- **不适用场景**：联网文献检索、补造实验数据、验证原始研究真伪或替代作者作投稿决策。
- **异常处理**：当材料存在实质缺失或记录冲突时，如实说明具体缺口与可完成范围，绝不私自选值或编造数据；审计报告仅留在工作目录，绝不附入最终讨论正文。

## 交付前自查清单

1. `check-hedging` 的 `error_count == 0`，且必要的科学设计边界与阴性结果均被保留。
2. `verify-attribution` 的 `error_count == 0`，所有引文、数值、主要终点测量时点与“未报告”表述均与源材料一致。
3. `check-contract` 的 `error_count == 0`，最终主响应仅为干净、连贯、可直接继续编辑的论文讨论正文。
