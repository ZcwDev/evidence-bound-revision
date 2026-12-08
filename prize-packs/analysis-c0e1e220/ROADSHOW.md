# 3 分钟路演：统计结论，先重算再解释

## 0:00–0:30 问题

一张 12 行的队列表，三个组（其中一个是单例），报告里写了 Welch、配对 t、OLS 三个检验。问题常出在三处：p 值是手算的、正态性用了合并数据而不是组内残差、三个检验各自报 0.05 却没做多重比较校正。审稿人一问“family 怎么定义”，作者答不上来。

这个技能直接从原始 CSV 重算，再按预先声明的 family 做校正。

## 0:30–1:30 演示

```bash
cd prize-packs/analysis-c0e1e220
python3 -I skills/scripts/stats_audit.py profile-data --csv input/synthetic_cohort.csv \
  --group arm -o output/profile.json --strict
python3 -I skills/scripts/stats_audit.py verify-stats --report input/synthetic_report.json \
  --csv input/synthetic_cohort.csv -o output/stats-audit.json --strict
python3 -I skills/scripts/stats_audit.py verify-result --result input/synthetic_result.json \
  --base-dir . -o output/result-audit.json --strict
```

三条 0.10–0.11 秒，全部退出 0。12 行 5 列，分组 exposed 6 / unexposed 5 / 单例 1，单例单独保留不参与检验。

重算结果：Welch 均值差 4.420、t=8.904、df=6.540、p=6.83e-05、Hedges g=5.087；配对 t 11 对、均值差 2.264、p=0.00812；OLS 斜率 0.876、R²=0.042、p=0.546、Durbin-Watson 0.498。三个 family 都用 Holm，单元素 family 校正后 p 不变；组内残差与配对差的正态性分别报 Shapiro-Wilk。

## 1:30–2:10 失败路径

`result.json` 里的来源路径写成 `example/synthetic_cohort.csv`；把 `--base-dir` 指错时：

```text
exit 2
missing_source_file: example/synthetic_cohort.csv
```

补上路径夹具后 0 错。这条防的是“结果里引用的源文件根本不存在”。

## 2:10–2:40 收益

- 每个 p 值、效应量、CI 都由脚本从原始表重算，不采信报告里的手写值。
- 正态性必须用组内残差；用合并数据当依据是硬错误。
- 多重比较按 family 独立校正；family 成员、方法、调整后 p 值必须逐项对上。

## 2:40–3:00 边界

- 只做统计重算与解释约束，不替你选检验。
- 单例组保留但不进检验；缺数据不插补。
- 示例是技能包自带的合成队列。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 SPSS/R 输出比有什么区别 | 软件给结果；这里把结果与原始表逐项对账，并检查 family 与假设 |
| 为什么不用合并数据做正态性 | 合并会把组间差异混进残差，掩盖组内非正态 |
| 单例组怎么办 | 保留在 profile 里，不进检验；报告里写明 |
