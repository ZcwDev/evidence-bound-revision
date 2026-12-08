# 3 分钟路演：数据清洗，改了什么都得有账

## 0:00–0:30 问题

清洗表格最怕两件事：原始值被静默改掉，改完没人知道；缺失值、检出限、单位变体混在一起，报告里却写“已清洗”。审稿人或合作者要复核时，只能拿新旧两版对着看。

这个技能把清洗变成可逆账本：每个改动写一行 change log，带原值、新值、规则、行号；原始表不动；行数守恒；报告里的哈希与实际文件对得上。

## 0:30–1:30 演示

```bash
cd prize-packs/analysis-a0e888fa
python3 -I skills/scripts/cleaning_audit.py profile-raw --csv input/synthetic_raw.csv \
  --key sample_id --strict -o output/raw-profile.json
python3 -I skills/scripts/cleaning_audit.py verify-cleaning --raw input/synthetic_raw.csv \
  --cleaned input/synthetic_cleaned.csv --quarantined input/synthetic_quarantined.csv \
  --log input/synthetic_change_log.jsonl --report input/synthetic_quality_report.json \
  --key sample_id --strict -o output/cleaning-audit.json
python3 -I skills/scripts/cleaning_audit.py verify-result --result input/synthetic_result.json \
  --base-dir input --input-dir input --strict -o output/result-audit.json
```

三条各 0.09 秒。profile 报 `completed_with_anomalies`（原始表本身有缺失/哨兵值/单位变体）；cleaning 审计 `verified`；result 门禁 `valid`，0 错。

## 1:30–2:10 失败路径

把 `synthetic_cleaned.csv` 里 S-001 的浓度从 12.5 改成 13.5，不改质量报告，再跑 `verify-cleaning --strict`：

```text
exit 1
report_sha256_mismatch: Quality report 'cleaned_sha256' does not match the actual artifact digest.
```

改数不更新报告，哈希直接对不上；改数又补报告，change log 里必须有对应行，否则行守恒与可逆性检查也会报。

## 2:10–2:40 收益

- 非破坏：原始表只读，清洗结果另存；每行改动可回滚。
- 缺失值分型：真零、检出限以下、缺失、隔离，各自有状态列，不统一填 0。
- 单位换算有算术核对；QC 范围来自字典；报告与表格逐项对账。

## 2:40–3:00 边界

- 只清洗与审计，不做统计建模或结论。
- 字典与工单要输入里真有；没有就按通用规则并标不确定。
- 示例是技能包自带的合成表。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 pandas 脚本有什么区别 | 脚本改完就结束；这里强制 change log、行守恒、哈希与报告对账，改数不留痕会被抓 |
| 缺失值能不能填 0 | 不能静默填；真零要标 `true_zero`，检出限以下标 `below_lod`，缺失保持缺失 |
| 能不能接实验室 LIMS 导出 | 能，CSV/TSV 直接进；字段映射与字典在 case 里声明 |
