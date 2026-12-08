# 3 分钟路演：五篇论文的方法学体检

## 0:00–0:30 问题

做系统综述或课题立项时，手里常同时有 RCT、队列、诊断、系统综述和只有摘要的会议论文。每篇要用不同的评价工具：RoB 2、ROBINS-I、QUADAS-2、AMSTAR 2；每篇的撤稿、利益冲突、样本量矛盾都要单独记。人工做五篇，框架容易串、引文容易抄错、结论容易拍脑袋。

这个技能按研究设计自动路由到对应框架，逐篇隔离，再用确定性脚本复核引文、样本量、整体聚合。

## 0:30–1:30 演示

```bash
cd prize-packs/search-bace1c46
python3 -I skills/scripts/quality_audit.py route --design rct
python3 -I skills/scripts/quality_audit.py grade --design rct --framework RoB2 --downgrades 1 --upgrades 0
python3 -I skills/scripts/quality_audit.py audit input/result.json --input-case input/case.json \
  --source-text input/paper_a_rct.md --source-text input/paper_b_cohort.md \
  --source-text input/paper_c_diagnostic.md --source-text input/paper_d_review.md \
  --source-text input/paper_e_abstract.md --strict
```

route 0.09 秒，给出 RoB 2 + CONSORT 与必需域；grade 按 1 个降级算出 Moderate；audit 0.10 秒，5 篇全部映射到各自源文件，0 错 0 警告。

五篇里最典型的是 D 篇综述：纳入了一项 2024 年因数据造假撤稿的试验，占 31% 汇总权重，却没做排除敏感性分析；还有 C 篇诊断研究在测试集上选阈值、不同厂商设备、读者未设盲。

## 1:30–2:10 失败路径

把 A 篇的 `overall_risk` 从 `high` 改成 `low`，再跑 audit --strict：

```text
exit 1
overall_aggregation_mismatch
```

域判断和整体结论对不上，脚本直接拦；不是靠模型自我声明“我聚合对了”。

## 2:10–2:40 收益

- 设计路由与报告清单分开：RoB 2 配 CONSORT，ROBINS-I 配 STROBE，QUADAS-2 配 STARD，AMSTAR 2 配 PRISMA。
- 每条判断带逐字引文与 locator，撤稿/COI/预印本按篇记，不串篇。
- 整体聚合有明确规则（最差域、关键缺陷数、GRADE 降级账本），可由脚本复算。

## 2:40–3:00 边界

- 只做方法学评价，不做全文翻译或文献发现。
- 摘要-only 的论文标 `partial` 与 `insufficient_information`，不猜全文。
- 示例五篇是 holdout 材料，用于演示；不是真实投稿。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 Cochrane 工具表比有什么区别 | 工具表给人填；这里每条判断必须带引文与 locator，整体结论由脚本复算，填错会被抓 |
| 一篇论文多个设计怎么办 | 按 Methods 核实的主设计路由；混合设计在 uncertainties 里写明 |
| 能不能批量几十篇 | 能，逐篇隔离；每篇的撤稿与 COI 不会互相污染 |
