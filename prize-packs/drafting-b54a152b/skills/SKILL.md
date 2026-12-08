---
name: evidence-first-discussion
description: 从研究记录与带来源状态的提纲起草完整论文讨论，严格区分已确认事实、未报告状态、待核实问题与未来建议，保留时间归属与多比较来源核验，并以非阻塞确定性审计预防无据防御性表达与归属偏移。
---

# 有据起草讨论（Evidence-First Academic Discussion Drafting）

以当次真实输入（`/input/input.json` 或 `case.json`、原生 `output_contract`、研究记录与带来源状态的提纲）为唯一事实依据，不联网、不凭标题猜测研究内容、不补造文献或数据。草稿与内部审计写入 `/app/work/`；除非任务明确指定文件输出（如 `/app/output/`）或原生 `output_contract` 另有要求，**最终主响应必须是可直接继续编辑的完整讨论正文，不包 JSON，不另附来源表、自评表或审计日志**。

## 1. 来源定级与内部证据台账（仅用于 `/app/work/`，不附入正文）

| 输入类型 | 写作资格与边界 |
|---|---|
| 研究记录中的方法、比较、数值、阴性结果、明确限制 | 按原始对象、条件、单位、时间与证据力度写入；识别等义写法（如 `1 小时` 与 `60 分钟`、`0.40` 与 `0.4`）。 |
| 提纲中的已确认要点（且与记录一致） | 用于组织结构，不改变原始证据力度。 |
| 提纲中的待核实疑问、头脑风暴、未确认猜测 | **严禁**转写为研究已存在的缺陷或已证实混杂；仅在任务要求且确有意义时保留为明确待验证假设。 |
| 已提出的未来建议 | 归入未来行动，与已完成工作语义分离；保留具体、有依据的建议，不把未做实验写成已做。 |
| 研究设计直接推出的边界 | 精准表达（如非随机观察性设计不能单凭关联证明因果），不扩展为材料未报告的具体缺陷。 |
| 未报告信息 vs 明确未做 | **严格区分**：材料仅“未提供/未报告”某项分析（如功效计算）时，只写“现有材料未报告”，**不得**断言“无功效计算”或“团队未进行计算”。 |
| 缺失或互相冲突的实质信息 | 不自行选值或静默消解；在正文如实说明冲突/缺口范围，同时继续准确讨论材料一致支持的结果。 |

## 2. 四项核心起草准则（先立主张，再精确定界）

1. **多比较与引用归属隔离**：每个效应值、置信区间、样本量、功效目标及引用文献（作者、年份、方法）必须准确绑定到对应比较阶段或研究，不得将独立验证的设计参数（如 80% 功效）混归到运行监测，不得张冠李戴引文年份或方法。
2. **时间角色精确绑定**：严格区分**整体随访时长**、**特定终点的测量时点**、**累计时段 vs 瞬时读数**及**计时起点锚点**（如“固化结束后 1 小时”不等同于“固化开始后 1 小时”）。读者须能从同句或紧邻衔接句唯一恢复每项主要估计对应的时间点；若时点确未报告，只保留真实随访时长，绝不补造时点。
3. **预防无据设防，保护必要限定**：不先夸大结论再堆砌泛化免责（如无依据的“尽管存在诸多局限”“未来亟需大规模随机对照试验”“可能存在多种未测量混杂”“结果仅供参考”）。同时**完整保留**有依据的设计边界、阴性结果（非显著不等同于等效或无效；未检测不等同于不存在）及必要的“提示/可能/不能证明因果”等科学限定，不按否定词计数机械删改。
4. **文体与字数合规**：优先保证核心发现、阴性结果与科学边界完整，再压缩重复；按非空白字符或题给字数/词数范围收敛，段落连贯可直接编辑。

## 3. 非阻塞确定性完稿审计门禁（Python 3.9+ 标准库）

交付最终正文前，将草稿存入 `/app/work/draft.md`，把当次提炼的来源清单与契约参数写入 `/app/work/sources.json` 与 `/app/work/contract.json`，依次运行 `/skills/weekly-skill/scripts/drafting_audit.py`（规则口径见 `references/scorecard.md`）：

```bash
python3 /skills/weekly-skill/scripts/drafting_audit.py check-hedging --draft /app/work/draft.md --sources /app/work/sources.json --output /app/work/hedging-audit.json
python3 /skills/weekly-skill/scripts/drafting_audit.py verify-attribution --draft /app/work/draft.md --sources /app/work/sources.json --output /app/work/attribution-audit.json
python3 /skills/weekly-skill/scripts/drafting_audit.py check-contract --draft /app/work/draft.md --contract /app/work/contract.json --output /app/work/contract-audit.json
```

三项分别检查防御性套话/提纲漂移、引文与数值与时点及“未报告 vs 未做”力度、纯正文契约与缺口披露。
默认退出码 `0`，`errors`/`warnings` 以结构化 JSON 输出；加 `--strict` 时，`error_count > 0` 返回 `2`，便于测试或 CI。
`verify-attribution` 的引文清单同时接受 `studies[]` 与 `findings[].citation`（如 `"Chen et al. (2023)"`），自动解析作者与年份，无需预先归一化。
`findings[].citation` 为列表或 `{author, year}` 对象时同样逐条解析；缺少作者或年份的条目按未验证引用处理。
三项均可单独运行；任一项报错时，对照具体 `errors` 精准修订草稿并复跑，`--strict` 只改变退出码，不改变正文交付格式。

## 4. 交付与异常边界

- **主交付**：仅输出修订通过后的纯讨论正文；不要自报 `case_id`、运行时、Skill 加载成功或审计脚本结果。若当次任务明确要求写入文件（如 `/app/output/`），保存真实文件后再给出明确交付路径。
- **异常处理**：若核心材料确实缺失或存在实质冲突，如实说明具体缺口与可完成范围（若同时要求 `result.json`，须设 `status: "partial"` 并记录 `uncertainties`）；已有足够事实时直接完稿，不为常规学术不确定性反复反问。
- **适用边界**：本 Skill 专注于依据给定材料起草论文讨论正文，不负责联网文献检索、补造数据或替代作者做最终投稿决策。最小可运行示例见 `example/` 与 `README.md`。
