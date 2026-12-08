# 3 分钟路演：实验读数对不上时，先定位再解释

## 0:00–0:30 问题

一组实验做完，工作簿、原始曲线、方法脚本三份材料经常对不上：记录号对应的样品编号不一致，时间点差一格，CV 折预测两边精度差 0.1 却没人算过配对差。直接写“趋势明显”很容易把记录错误当成科学发现。

这个技能把每一条读数当独立记录核对，冲突逐条列，再给有证据排序的原因与预算内的复核方案。

## 0:30–1:30 演示

```bash
cd prize-packs/experiment-8354c69a
python3 -I skills/scripts/experiment_audit.py reconcile-endpoints input/sample_endpoints.csv \
  --manifest input/sample_manifest.csv -o output/endpoints-audit.json
python3 -I skills/scripts/experiment_audit.py paired-cv input/sample_cv_predictions.csv \
  --metric accuracy -o output/cv-audit.json
python3 -I skills/scripts/experiment_audit.py verify-result input/sample_result.json \
  -o output/result-audit.json --strict
```

三条 0.11–0.12 秒。endpoints 报 `partial_with_conflicts`：R03 的 `sample_id` 观测 S2 / 清单 S2_CTRL，时间点 15 / 10，两条冲突都挂在第 4 行。CV 报 A 0.85、B 0.95，配对差 +0.10，B 胜 3、A 胜 1、平 1。result 门禁 `partial_with_conflicts`，0 错。

## 1:30–2:10 失败路径

把 result 的 `status` 从 `partial_with_conflicts` 改成 `complete`，再跑 `verify-result --strict`：

```text
exit 2
honest_status_required: status 'complete' is invalid when scientific/integrity issues exist
```

有冲突却写完整，门禁直接拦；它同时指出冲突来自 `conflicts`、`reconciliation.status` 与 `uncertainties` 三处。

## 2:10–2:40 收益

- 逐记录隔离：一条冲突不会污染其他记录；每条带原始行、清单值、容差。
- 配对比较：同一折上的 A/B 预测算配对差，不用两列均值硬比。
- 诚实状态：有冲突就 `partial_with_conflicts`，不写 complete。

## 2:40–3:00 边界

- 只解释读数与定位异常，不替代实验重做。
- 原因排序是证据强度排序，不是因果定论；复核方案带预算约束。
- 示例是技能包自带的合成读数。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 Excel 条件格式比有什么区别 | 条件格式标异常；这里对清单、原始行、容差逐条核对，并把冲突写进交付状态 |
| CV 两边差 0.1 算显著吗 | 脚本只算配对差与胜负平，不冒充显著性检验；要检验另做 |
| 能不能接工作簿 | 能，`xlsx-manifest` 先盘点多工作表与隐藏行 |
