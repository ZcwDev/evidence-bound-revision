# reading-f4bca185 奖金包

对应赛题：文献数据提取与标准化 `challenge-f4bca185`，release `r8-candidate`，官方最高 75.67。12 月已用 4 次，**只剩 1 次**。

## 包里有什么

```text
skills/                   r8 提交内容（SKILL.md、normalize.py、reading_audit.py、scorecard）
input/                    sample_input、rules、result、JMIR 摘录来源
output/                   cleaned.json + result.json
trace.clean.jsonl         真实 agent 跑四条命令与引文篡改路径，39 事件
skillpkg/                 提交用技能目录（skills/sourced-measurement-normalization/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/reading-f4bca185
python3 -I skills/normalize.py input/sample_input.json output/cleaned.json \
  --rules input/sample_rules.json
python3 -I skills/scripts/reading_audit.py verify-citations --result input/sample_result.json \
  --sources-dir input/sources
python3 -I skills/scripts/reading_audit.py check-conflicts --claims input/sample_result.json
python3 -I skills/scripts/reading_audit.py verify-result --result input/sample_result.json
```

## 已验证

- 四条 0.07–0.08 秒，0 错。
- 3 条输入：2 条归一（66.7% → 0.667、41.2% → 0.412），1 条 `NR` 进 issues。
- 3 条引文、2 条 claim 全部核过；12 类引文缺陷计数全 0。
- result `partial`，两条理由：`non_empty_issues(1)` 与 `uncertainty[0]:declared_missing_value`。
- 失败路径：引文改两个字符，退出 1，报 `fabricated_quote`。
- 真实轨迹 39 事件；dry-run 退出 0，bundle 277,632 字节（`9ef1c9d2…`），2 个 expected outputs。

## 边界

- 示例来源是技能包自带的 JMIR 摘录。
- audit 结果在 trace 里，未单独落盘。
- 该题 12 月只剩 1 次，建议只用于路演。
