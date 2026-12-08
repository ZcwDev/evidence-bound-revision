# 3 分钟路演：审稿意见里的三类硬错

## 0:00–0:30 问题

审稿最贵的错误不是语法，是这三类：把相关性写成因果、正文和摘要互相打架、统计量算错却看不出来。人读一遍能发现一部分，但引文是否逐字、样本量是否守恒、p 值和结论是否对得上，靠眼睛很容易漏。

这个技能把每条问题钉到原文的逐字引文和行号，再用确定性脚本复算统计量。

## 0:30–1:30 演示

```bash
cd prize-packs/review-16d4414d
python3 -I skills/scripts/logic_review_audit.py inventory --root input --strict --output output/inventory.json
python3 -I skills/scripts/logic_review_audit.py verify-stats --checks input/statistical-checks.json --strict --output output/stats.json
python3 -I skills/scripts/logic_review_audit.py verify-review --review input/argument_map.json --manuscript input/manuscript.txt --strict --output output/review-audit.json
python3 -I skills/scripts/logic_review_audit.py verify-result --result input/result.json --manuscript input/manuscript.txt --root input --strict --output output/result-audit.json
```

四条各 0.08–0.09 秒，全部退出 0。argument map 里 5 条：1 fatal、2 major、1 minor、1 suggestion；交付的 result.json 只列 3 条 major 及以上，minor 与 suggestion 留在 map 里备查。样本量守恒 180 = 52 + 76 + 52，复核通过。

最典型的一条：摘要写“proves that extending daytime sleep directly restores cognitive vigilance in all healthcare workers”，方法段却写“observational cross-sectional, no randomization or sleep intervention”。技能把这两句都定位到行号，判 `causal_overclaim`。

## 1:30–2:10 失败路径

把 F-01 的逐字引文里 `proves` 改成 `shows`，再跑 `verify-review --strict`：

```text
exit 1
fabricated_or_mismatched_quote
```

引文必须能在手稿里逐字找到；改一个字就报错。这条防的是“审稿意见引用了作者没写过的话”。

## 2:10–2:40 收益

- 每条 finding 带 `verbatim_quote` + `locator`（章节、段、行），作者能直接翻到。
- 统计复核是算出来的：相关系数 p 值、样本量守恒、多重比较校正、效应量与 p 值校准。
- 严重度分三轴：是否影响主结论、可修性、是否影响复现；不是拍脑袋写“major”。

## 2:40–3:00 边界

- 示例材料是技能包自带的合成手稿，用来演示逻辑，不是真实投稿。
- 技能不替代领域判断；它保证的是“引文可核、统计可复算、结论与证据对齐”。
- PDF 手稿要先转文本（`pdftotext -layout` 保留分页），扫描件要 OCR。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和普通 LLM 审稿有什么区别 | 每条结论必须带逐字引文和行号；统计量由脚本复算，不由模型口算 |
| 会不会误报 | 内置 `FP-*` 假阳性护栏，把作者假设、引用他人观点、有意设置的对照排除在缺陷之外 |
| 能不能审自己的稿 | 能；把 manuscript 和 argument_map 一起给它，先跑 inventory 再跑三条审计 |
