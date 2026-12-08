# 作品提交｜张成威-引用与事实核验-citation-fact-verification（v2）

> 按官方「作品提交模板」填写，只保留正文。AttemptID：12 月赛最佳 75.33（attempt 150392 为 74），本题剩 2 次；本版本未提交。

## 作品介绍

- 作品名称：citation-fact-verification（引用与事实核验）
- 一句话介绍：把原稿里每条带引用的句子拆成原子子论断，逐字对回参考文献的具体行，判「支持 / 部分支持 / 反驳 / 张冠李戴 / 来源不可得」五档，每条给原文摘录、双坐标定位、严重度和紧扣原文的替换表述；参考文献缺失时路径必须为 `null`，审计脚本会拒绝任何编造。
- 所属领域：学术审查 → 引用与事实核验 `challenge-cbe96f01`
- 作者：张成威（Playground `zcw`）
- 作品版本：v2（R3 审计内核 + 两条新硬规则 + 真实文献示例）
- 作品链接：随包提交 `skillpkg/citation-fact-verification/`

# 第一部分｜Must Have

## 一、好任务

### 1.1 解决什么问题？

审稿最贵的错误不是语法，是「结论超出引文」：引文确实存在，但原稿把比值比写成了人数翻四倍、把单中心 118 名医学生的结论外推到所有医学专业、把原文没有做的六个月随访写成做过。靠肉眼逐条翻原文核对，一篇稿子几十条引用，很快就会漏。基础 Agent 的典型做法是给一段总体评价：「引用基本支持结论」——没有位置、没有原文、没有分档。

### 1.2 具体任务是什么？

**任务（真实材料）**：一篇学生摘录（`manuscript.txt`，9 行、7 条带引用的句子）引用一篇真实开放获取论文 Abraham et al. 2021（*Cureus*，PMCID PMC8712214，CC BY）。要求：逐条拆成原子子论断，对回原文具体行，给出五档判定、严重度、改写；每处刻意写入的错误见 `faults.json`。

**调用方式**：

```bash
python3 /skills/weekly-skill/scripts/fact_verify_audit.py inventory --root <材料目录> --expected-refs expected_refs.json
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-checks --checks checks.json --root <材料目录> --strict
python3 /skills/weekly-skill/scripts/fact_verify_audit.py verify-result --result result.json --root <材料目录> --strict
```

**预期结果 / 怎样判断做得好**：7 条论断 → 9 条原子子论断，判定 5 支持 / 2 部分支持 / 1 反驳 / 1 张冠李戴；三条审计 `--strict` 退出 0、0 错误 0 警告；五种篡改（改一个数字、改原稿引文、把 27.92 标成支持、给缺失来源编路径、写错行号）全部退出 2 并报出对应错误码。

## 二、好作品

### 2.1 实际做出了什么？

```text
SKILL.md                        Agent 流程：材料清点 → 原子拆解 → 双坐标逐字摘录 → 五档判定 → 改写 → 审计 → 交付
scripts/fact_verify_audit.py    inventory / verify-checks / verify-result，Python 3.9+ 标准库
references/scorecard.md         五档判定、六类失真分型、六类审查面、严重度分级
example/                        合成最小示例 + case-real-01（真实论文示例，含 provenance 与 faults.json）
demo/run_demo.sh                1 秒内跑完：真实示例三条审计通过 + 五种篡改被拒
```

### 2.2 有什么好方法？

**方法一：原子拆解后再判。** 复合句先拆成可独立核验的子论断（数值、方向/效应量、显著性、适用范围、引用归属五个维度），一句「数值对、结论过头」的话会被拆成一条 `supported` 加一条 `partially_supported`，而不是笼统的「部分支持」。

**方法二：双坐标定位，摘录必须落在所写的行。** 每条子论断带 `{section, page, line, file_line}` 和逐字摘录；v2 起，摘录若不在 `file_line` 所指的行里，审计直接报错（本期评测对同类作品的批评：「页码写明是期刊页还是文件页，用户按页码翻不到原句」）。

**方法三：`supported` 不能与证据打架。** 判定为支持的条目，原稿与引文的数值必须对得上：方向、显著性、百分比之外，v2 增加小数数值一致性（27.92 对 17.92 这类错误以前只能靠人眼，现在由脚本报 `decimal_mismatch`）。

**方法四：缺失来源零编造。** 参考文献不在材料里，`path` / `source_file` 必须为 `null`、判定必须是 `unverifiable_source_unavailable`；审计会拒绝为缺失来源编造的路径、定位和摘录。

**方法五：改写必须紧扣已核验的原文。** 每条非支持条目都附 `replacement_text`，内容只能来自 `source_quote`，不引入新的数字。

## 三、好效果

### 3.1 效果怎么样？

**真实论文示例**（Abraham et al. 2021）：

| 原稿句子 | 判定 | 分型 | 依据（原文行） |
|---|---|---|---|
| 118 名学生随机分为 61 / 57 两组 | 支持 | — | 摘要 Methods 原句 |
| 后测 68.12 对 50.2，均值差 17.92（95% CI 12.26–23.57） | 支持 | — | 摘要 Results 原句 |
| 「均值差 27.92 分」 | 反驳 | 数值错误 | 原文 17.92 |
| 「达到 65% 的学生人数翻四倍」 | 部分支持 | 相对/绝对混淆 | 原文是 OR 4.76（29.8% vs 8.2%） |
| 「所有医学专业学习者都受益，应取代期刊俱乐部」 | 部分支持 | 范围外推 | 原文结论限于医学生 |
| 「随访六个月，增益持续」 | 张冠李戴 | 原文无此内容 | 原文只测了干预后即刻，并把缺乏随访列为局限 |
| 「作者提醒改善为即刻测量」 | 支持 | — | Discussion 局限段原句 |

审计：inventory 33 ms、verify-checks 51 ms、verify-result 31 ms，`--strict` 全部退出 0，0 错误 0 警告。

**审计有牙**（`demo/run_demo.sh` 第 4 段）：

| 篡改 | 结果 |
|---|---|
| 引文摘录 68.12 → 68.21 | 退出 2，`fabricated_source_quote` |
| 原稿摘录 118 → 119 | 退出 2，`fabricated_manuscript_quote` |
| 把 27.92 那条改标「支持」 | 退出 2，`supported_verdict_contradicts_numeric_evidence: decimal_mismatch` |
| 给缺失来源编一个文件和摘录 | 退出 2，`fabricated_quote_for_unavailable_source` + `invented_path_for_unavailable_source` |
| 把引文行号写错 | 退出 2，`source_quote_not_at_stated_file_line` |

**与不加 Skill 的对比**：未做。本地不调用模型；平台在正式三案上生成基础 Agent 对照。可对照的公开事实：本期评测对同题候选作品 `citation-fact-check` 的三条建议（把一句话里所有主张拆到底、回看原页核准页码、统一全篇状态说法）分别对应本作品的方法一、方法二和方法三加 `verify-result` 的状态一致性检查。

### 3.2 亮点是什么？

1. **每条判定都钉到行，而且钉错了会被抓。** 行号不是装饰，审计会去那一行找摘录。
2. **「引用存在」和「引用支持结论」分开。** 五档判定加六类失真分型，把「引文是真的但结论过头」这类最常见的问题单独标出来。
3. **零编造是硬约束。** 缺失来源的路径、定位、摘录三者任一被编造，审计立即拒绝。

### 3.3 遗憾是什么？

- **没有印刷页码。** 示例参考文献由 Europe PMC 全文 XML 转为文本，定位用章节 + 文件行；正式案例若给 PDF，需要 `pdftotext -layout` 保留换页符后才能给期刊页码。
- **没有在线核查撤稿与版本。** 示例只在 `provenance.json` 记录 PMCID、许可与 `is_retracted: false`，没有调用数据库。
- **只核验了摘要和局限段。** 原文的表格与图没有纳入证据范围（已写入 `uncertainties`）。
- **Agent 的拆解一步未在本地用模型实测。** 示例中的 `checks.json` 是按 `SKILL.md` 流程手工构造的；模型能否稳定产出同等粒度的原子子论断，需要在 SciX 里跑一次。

适合：有参考文献全文（文本或可转文本的 PDF）的稿件、需要逐条回查的审稿与自查。不适合：只有摘要的文献（会如实判为不可得）、需要判断实验设计是否合理的场景。

下一步最想改善：① 用 `pdftotext -layout` 保留换页符，给 PDF 原页码；② 接 Crossref / Europe PMC 做撤稿与版本核查；③ 在 SciX 跑一次完整的 Agent 拆解记录。

# 第二部分｜Nice to Have

## 四、行业研究与见贤思齐

本期同题候选 `citation-fact-check`（henry）被评测方肯定的三点——「先把位置找全」「守住证据底线」「不瞎猜不乱扣帽子」——与本作品的 inventory、`path=null`、五档判定一致；评测方给它的三条建议本作品已各有对应机制。候选 `systematic-review-evidence` 的「篇数由程序照记录数，数不对就报错」直接启发了 v2 把「摘录不在所写行」升级为错误。

## 五、开发心得与失败尝试

- v2 之前，「摘录不在所写行」只是警告，`--strict` 也不会拦；写篡改测试时发现写错行号照样通过，才改为错误。
- 数值一致性原先只查方向、显著性和百分比；把 27.92 标成「支持」能通过测试，于是加入按显示精度取容差的小数比对，并确认旧的合成示例不回归。
- 把 Europe PMC 的全文 XML 转文本时混入一行 JATS 元数据，第一版 `file_line` 全部偏移一行；去掉后重建定位。

## 六、真实用户反馈

暂无。
