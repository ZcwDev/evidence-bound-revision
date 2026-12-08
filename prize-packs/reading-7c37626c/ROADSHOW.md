# 3 分钟路演：公式里的符号，每一个都要有出处

## 0:00–0:30 问题

论文里的公式最容易出三类问题：MathML 转 LaTeX 时上下标丢了、符号表少一个参数、正文报的数值和公式重算对不上。审稿人问“σ 是实验测的还是拟合的”，作者翻半天；问“4.0 m/s 怎么来的”，发现是 4.0 km/s 换了单位没换算。

这个技能把公式拆成符号清单，每个符号分别记定义、单位、定义域三个来源轴，再按 AST 重算数值与量纲。

## 0:30–1:30 演示

```bash
cd prize-packs/reading-7c37626c
python3 -I skills/scripts/formula_audit.py parse-mathml --xml input/sample-formulas.xml.txt --out output/formulas.json
python3 -I skills/scripts/formula_audit.py check-vars --formulas output/formulas.json \
  --vars input/sample-vars.json --out output/vars-audit.json --strict
python3 -I skills/scripts/formula_audit.py verify-numeric --spec input/sample-numeric-spec.json \
  --out output/numeric-audit.json --strict
python3 -I skills/scripts/formula_audit.py check-refs --result input/sample-result.json \
  --formulas output/formulas.json --out output/refs-audit.json --strict
```

四条 0.09–0.11 秒。parse 把 1 个公式转成 LaTeX，列出 5 个符号；check-vars 5/5 覆盖，来源轴分开记（3 个显式定义、1 个上下文推断、1 个未报告）；check-refs 公式引用全部对得上。

## 1:30–2:10 失败路径

`verify-numeric` 这份 spec 是故意做坏的，5 项检查正好覆盖五种状态：

```text
verified                  d/t = 4.0 m/s，极限 d→0 也通过
unit_mismatch             m/s vs km/s，比例 0.001
mismatch                  (a-b)/c 符号反了，重算 -2.0
insufficient_evidence     缺 sigma，不拿 0 代替
misgrounded_reported_value 把本地计算值写进 reported_value
```

退出 1。它不是“算不出来”，是把五类错误逐条分类。

## 2:10–2:40 收益

- MathML→LaTeX 保真，上下标与分式不丢；XML 里悬空引用、重复公式 id 也查。
- 符号表分三轴：定义、单位、定义域，各自标来源；显式声明必须有原文依据，否则报 `ungrounded_explicit_definition`。
- 数值核验用 AST 重算，带单位换算与极限情形；缺输入就 `insufficient_evidence`，不静默补 0。

## 2:40–3:00 边界

- 只核公式、符号与数值一致性，不做物理判断。
- 扫描版 PDF 的公式要先 OCR/MathML 化，否则标不可读。
- 示例是技能包自带的合成公式。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 Mathpix 比有什么区别 | Mathpix 转格式；这里还查符号来源、单位、数值重算与引用完整性 |
| 能不能处理 JATS XML | 能，示例就是 JATS 风格 XML |
| 缺参数怎么办 | 标 `insufficient_evidence`，列出缺哪个输入，不猜 |
