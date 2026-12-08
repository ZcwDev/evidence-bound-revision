# Academic Discussion Drafting Scorecard & Audit Calibration

本参考表将科研写作讨论起草的核心质量维度（R1–R4 与 S）映射为可操作的起草准则，并与 `/skills/weekly-skill/scripts/drafting_audit.py` 的确定性校验规则保持一致。

## 1. 四维质量校准（R1–R4）

| 维度 | 核心目标 | 必须通过的核查点 | 典型扣分/封顶风险 |
|---|---|---|---|
| **R1 防御性表达预防** | 不靠堆砌无据免责显得严谨 | 拦截无来源支持的套话（“存在诸多局限”“亟需大样本 RCT”“多种未测量混杂”“仅供参考”）；拦截 3 重以上空洞弱化叠词；拦截将提纲`待核实疑问`写为已证实缺陷 | 无据新增具体研究缺陷；先夸大结论再大段退让；把作者猜测写成既定混杂 |
| **R2 必要信息与科学边界** | 发现清楚、边界完整、时间角色精确 | 完整保留核心发现、比较对象、单位、阴性结果、设计边界及已提出的未来建议；区分整体随访期、终点测量时点、累计时长与瞬时读数、计时参考锚点 | 漏写主要终点的测量时点；删除观察性非因果边界；把阴性结果省略或错写成“等效” |
| **R3 事实与证据力度** | 忠实于源材料、严格区分证据状态 | 引文作者/年份/方法与源材料逐一对应；数值保真且识别等义写法（`1 小时`=`60 分钟`、`0.40`=`0.4`）；严格区分“材料未报告”与“明确未做”；多比较参数不串台；实质冲突如实保留不私自选边 | 把“未报告功效计算”写成“无功效计算/未做计算”；错配引文年份或方法；虚构数值 |
| **R4 文章可用性与交付** | 可直接继续编辑的完整纯正文 | 符合指定文体与字数范围；无 JSON 包裹、无代码块、无来源清单/自评表/改动表/占位符泄漏；不自报 `case_id` 或脚本运行状态 | 正文夹带内部核查表或过程自述；超出或远低于字数范围 |

## 2. 证据状态与表述对照表

| 源材料状态 | 允许表述 | 禁止表述（`verify-attribution` 拦截） |
|---|---|---|
| 材料未提及某分析（如功效计算） | “现有材料未报告该比较的功效计算” | “该比较无功效计算” / “研究团队未进行功效计算” |
| 材料明确记录未实施随机化 | “本研究采用非随机观察性设计，无法据此确立因果关系” | 擅自扩展为“存在严重选择偏倚与多种未测量混杂” |
| 提纲标注`待核实疑问：睡眠因素？` | 省略，或仅在任务要求时写“睡眠因素的影响尚待后续核实” | “本研究受到未测量睡眠因素的混杂影响（缺陷）” |
| 两份记录对主终点方向冲突 | “两份记录对主终点方向存在不一致，需进一步核实；同时两份记录一致支持……” | 静默采信其中一份而隐去冲突 |

## 3. 确定性审计退出码与规则映射（`/skills/weekly-skill/scripts/drafting_audit.py`）

- 默认退出码 `0`：无论是否通过都输出结构化 `errors`/`warnings`，不阻塞 Agent 继续修订；`passed` 表示 `error_count == 0`。
- 加 `--strict` 后退出码 `2`：检出至少一项违规（详见 JSON 输出中的 `errors` 数组，兼容字段为 `violations`），用于测试或 CI 门禁。
- `verify-attribution` 的引文清单同时接受 `studies[]`（`author`/`year`/`aliases`/`method`/`forbidden_methods`/`doi`）与 `findings[].citation`（字符串、字符串列表或 `{author, year}` 对象）。字符串支持 `"Chen et al. (2023)"`、`"Chen et al., 2023"`、`"Chen and Wang (2023)"`、`"陈等（2023）"` 等写法，脚本自动解析首个作者与年份，不要求预先归一化。

| 子命令 | 检出违规码 (`errors[].code`) |
|---|---|
| `check-hedging` | `unsupported_defensive_boilerplate`、`redundant_stacked_hedging`、`outline_question_turned_into_defect` |
| `verify-attribution` | `unverified_or_fabricated_citation`、`misattributed_citation_year`、`misattributed_study_method`、`ungrounded_numeric_value`、`omitted_key_finding`、`temporal_binding_entity_missing`、`missing_endpoint_timepoint_binding`、`misattributed_temporal_anchor`、`not_reported_overasserted_as_absent` |
| `check-contract` | `empty_draft`、`json_wrapper_not_allowed`、`leaked_meta_or_placeholder`、`below_min_chars`、`above_max_chars`、`below_min_words`、`above_max_words`、`missing_honest_gap_disclosure`、`silently_resolved_missing_or_conflicting_input`、`result_status_must_be_partial_on_missing_data` |
