# 3 分钟路演：从论文里抄下来的数，逐条回到原句

## 0:00–0:30 问题

做文献提取表时，最常见的返工是“这个 66.7% 到底出自哪一句”。抄的时候记得，过两周就只剩一个数字；两个来源给出不同数值时，表里只留了一个，另一个悄悄消失。

这个技能要求每条数值带来源 id、逐字引文、行号定位；冲突必须显式列出并写进不确定性。

## 0:30–1:30 演示

```bash
cd prize-packs/reading-f4bca185
python3 -I skills/normalize.py input/sample_input.json output/cleaned.json \
  --rules input/sample_rules.json
python3 -I skills/scripts/reading_audit.py verify-citations --result input/sample_result.json \
  --sources-dir input/sources
python3 -I skills/scripts/reading_audit.py check-conflicts --claims input/sample_result.json
python3 -I skills/scripts/reading_audit.py verify-result --result input/sample_result.json
```

四条 0.07–0.08 秒。示例核 3 条引文、2 条 claim：来源文件全在、引文逐字匹配、行号在范围内、数值有出处、单位没有量级漂移；冲突检查 0 条；result 状态 `partial`，因为有一处缺失值已声明。

## 1:30–2:10 失败路径

把结果里第一条引文的中间两个字符改掉，再跑 `verify-citations`：

```text
exit 1
fabricated_quote
```

引文必须能在来源文件的指定行范围内逐字找到；改字、跨行拼接、超出行号都会报。

## 2:10–2:40 收益

- 12 类引文缺陷逐项查：缺来源、悬空 id、伪造引文、缺定位、行号越界、数值无出处、单位量级漂移、因果外推、上下文串篇。
- 跨论文冲突：两个来源数值不同时，必须进 `conflicts` 并写进 `uncertainties`，不能只留一个。
- 归一化规则显式写在 rules 里，小数位与单位换算可复算。

## 2:40–3:00 边界

- 只做提取、归一与核验，不替代全文精读。
- 来源只给摘要时标 partial，不冒充全文。
- 示例来源是技能包自带的 JMIR 摘录。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 Excel 提取表比有什么区别 | 表只存数；这里每个数带来源、引文、行号，改一个字就报 |
| 两个来源冲突怎么办 | 进 conflicts + uncertainties，由人裁决；脚本不替你选 |
| 能不能批量几十篇 | 能，逐篇隔离；来源 id 与文件一一对应 |
