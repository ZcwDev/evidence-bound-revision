# Evidence-First Academic Discussion Drafting Skill (`evidence-first-discussion`)

面向科研论文讨论部分的**有据起草与确定性完稿审计** Skill。在起草阶段严格分层研究记录、已确认提纲、待核实问题与未来建议，并在交付前通过纯 Python 3.9+ 标准库审计工具拦截无据防御性套话、来源/时间归属偏移、证据力度越界与输出契约泄漏。

## 目录结构

- `SKILL.md`：Skill 本体、来源定级表、四项起草准则与三步审计门禁（供 Agent 加载执行）。
- `scripts/drafting_audit.py`：确定性讨论草稿审计工具（纯 Python 3.9+ 标准库，无第三方依赖、无网络与个人凭据），提供 `check-hedging`、`verify-attribution`、`check-contract` 三个子命令。
- `references/scorecard.md`：R1–R4 质量维度校准、证据状态对照表（含“未报告 vs 明确未做”）与审计违规码清单。
- `example/`：原创合成的最小可运行示例（仅用于演示接口与审计脚本调用，不代表官方案例或正式答案）。

## 环境依赖

- Python 3.9+（仅使用标准库，无需安装任何第三方包）。

## 快速使用流程

先依据真实输入起草 `/app/work/draft.md` 并整理 `/app/work/sources.json` 与 `/app/work/contract.json`，随后依次执行三项确定性检查（以 `example/` 为例）：

### 1. 防御性表达与提纲漂移检查（`check-hedging`）
检测无依据的防御性套话、空洞叠词及“提纲待核实疑问 → 已证实研究缺陷”漂移，同时显式保留并豁免必要的科学设计边界与阴性结果限定：
```bash
python3 scripts/drafting_audit.py check-hedging \
  --draft example/draft.md \
  --sources example/sources.json \
  --output hedging-audit.json
```

### 2. 来源覆盖、时间归属与证据力度检查（`verify-attribution`）
核验正文引文（作者、年份、方法）、关键数值及等义写法（如 `1 小时` 与 `60 分钟`、`0.40` 与 `0.4`）、必需核心发现与阴性结果覆盖、实体-测量时点绑定（支持跨句衔接）以及“未报告”不得越界写成“明确未做”：
```bash
python3 scripts/drafting_audit.py verify-attribution \
  --draft example/draft.md \
  --sources example/sources.json \
  --output attribution-audit.json
```

### 3. 交付契约与缺口披露检查（`check-contract`）
核验最终正文为可直接编辑的纯散文（无 JSON 包裹、无来源清单/自评表/占位符/`case_id` 等元数据泄漏）、字数符合范围，并在存在缺失或冲突输入时确认正文已如实披露缺口（若同时生成 `result.json`，强制校验 `status: "partial"` 与 `uncertainties`）：
```bash
python3 scripts/drafting_audit.py check-contract \
  --draft example/draft.md \
  --contract example/contract.json \
  --output contract-audit.json
```

## 开发运行记录（DRF-HO-01）

`example/DRF-HO-01/` 是一份自建开发夹具，不是官方案例或平台 A/B 成绩。

| 项目 | 值 |
| --- | --- |
| 案例 | DRF-HO-01，自建讨论起草夹具 |
| 输出 | `discussion.md`，1,278 字节 |
| 原始 sources | `sources.json`，`findings[].citation` 形式 |
| 归一化 sources | `sources.normalized.json`，只补 `studies`/`required_findings`/`temporal_bindings`/`allowed_numbers` 等审计结构字段，事实和数值未改 |
| `check-hedging` | `passed=true`，0 violation，保留 2 个限定 |
| `verify-attribution` | `passed=true`，F1/F2 覆盖，F1/F2 时间绑定验证，0 violation |
| 运行记录 | `run_record_archived_r3.json`，含 Skill/输入/输出哈希、限制 |
| 模型/随机设置 | 未报告；运行记录如实标注 |

原始 `sources.json` 与审计脚本 schema 不兼容：脚本只从 `studies[].author/year` 读引文，原始记录用 `findings[].citation` 字符串。归一化夹具证明“输入按脚本 schema 补齐结构字段后”审计可通过；不证明脚本能直接解析任意 `findings[].citation` 输入。

## 适用边界与异常处理

- **适用场景**：根据给定研究记录与带来源状态的提纲起草论文讨论正文，要求发现明确、限定有据、时间与引文归属准确。
- **不适用场景**：联网文献检索、补造实验数据、验证原始研究真伪或替代作者作投稿决策。
- **异常处理**：当材料存在实质缺失或记录冲突时，如实说明具体缺口与可完成范围，绝不私自选值或编造数据；审计报告仅留在工作目录，绝不附入最终讨论正文。

## 交付前自查清单

1. `check-hedging` 返回退出码 `0`，且必要的科学设计边界与阴性结果均被保留。
2. `verify-attribution` 返回退出码 `0`，所有引文、数值、主要终点测量时点与“未报告”表述均与源材料一致。
3. `check-contract` 返回退出码 `0`，最终主响应仅为干净、连贯、可直接继续编辑的论文讨论正文。
