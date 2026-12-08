# reading-7c37626c 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/reading-7c37626c（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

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

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Source-grounded scientific formula parsing, exact MathML-to-LaTeX fidelity, symbol glossary with separate definition/unit/domain provenance axes, step-by-step derivation with limiting-case checks, safe AST numerical/dime

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.065–0.199 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
