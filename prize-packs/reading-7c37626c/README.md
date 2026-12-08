# reading-7c37626c 奖金包

对应赛题：公式解析与数值核验 `challenge-7c37626c`，release `r4-candidate`，官方最高 68.67。12 月已用 3 次，剩 2 次。

## 包里有什么

```text
skills/                   r4 提交内容（SKILL.md、formula_audit.py、scorecard）
input/                    JATS 公式 XML、变量表、数值 spec、result
output/                   formulas、vars-audit、numeric-audit、refs-audit + result.json
trace.clean.jsonl         真实 agent 跑四条命令，35 事件
skillpkg/                 提交用技能目录（skills/formula-parse-audit/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/reading-7c37626c
python3 -I skills/scripts/formula_audit.py parse-mathml --xml input/sample-formulas.xml.txt \
  --out output/formulas.json
python3 -I skills/scripts/formula_audit.py check-vars --formulas output/formulas.json \
  --vars input/sample-vars.json --out output/vars-audit.json --strict
python3 -I skills/scripts/formula_audit.py verify-numeric --spec input/sample-numeric-spec.json \
  --out output/numeric-audit.json --strict
python3 -I skills/scripts/formula_audit.py check-refs --result input/sample-result.json \
  --formulas output/formulas.json --out output/refs-audit.json --strict
```

## 已验证

- parse 0.11 秒：1 个公式转 LaTeX，5 个符号，平衡检查通过。
- check-vars 0.09 秒：5/5 覆盖；定义来源 3 显式 / 1 推断 / 1 未报告。
- verify-numeric 0.10 秒、退出 1：故意做坏的 spec，五类状态各 1（verified / unit_mismatch / mismatch / insufficient_evidence / misgrounded_reported_value）。
- check-refs 0.10 秒：公式引用与标签全部对上。
- 真实轨迹 35 事件；dry-run 退出 0，bundle 361,461 字节（`f52c3041…`），5 个 expected outputs。

## 边界

- 示例是技能包自带的合成公式；numeric spec 故意包含五类错误。
- 只核公式、符号与数值一致性，不做物理判断。
- 没有提交，等授权。
