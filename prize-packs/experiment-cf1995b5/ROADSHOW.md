# 3 分钟路演：把实验方案写成能执行的步骤

## 0:00–0:30 问题

组会定方案时，最容易被忽略的是“写下去能不能照着做”：稀释配比算错、总体积对不上、离心转速写成 rpm 没给半径、预算和机时超了、危险试剂没有防护步骤。这些错误在 PPT 上看不出来，进了实验室才炸。

这个技能把方案拆成可复算的步骤：稀释、体积、RCF、排期与成本、对照、安全、确认门。

## 0:30–1:30 演示

```bash
cd prize-packs/experiment-cf1995b5
python3 -I skills/scripts/protocol_audit.py inventory input -o output/inventory.json
python3 -I skills/scripts/protocol_audit.py calc-check input/sample_result.json --strict -o output/calc.json
python3 -I skills/scripts/protocol_audit.py verify input/sample_result.json \
  --contract input/sample_case.json --strict -o output/verify.json
```

calc-check 跑 20 项算术检查，verify 跑 22 项（科学、安全、可执行性、确认门），三条都退出 0。三个版本 v1/v2/v3 并排比较，优化前后的差异写在 `change_records` 里。

## 1:30–2:10 失败路径

把 v1 的稀释步骤 `v2` 从 `1000 uL` 改成 `800 uL`，再跑 `calc-check --strict`：

```text
exit 1
dilution_math_mismatch: C1*V1 (2e-06) != C2*V2 (1.6e-06)
volume_conservation_error
```

配比和体积两条同时报，位置指到 `plans[0].dilutions[0]`。

## 2:10–2:40 收益

- 每个数字都能追到公式：C1V1=C2V2、体积守恒、RCF = 1.118e-5 × r × rpm²、总成本 = 固定费 + 机时费 + 耗材 × run 数。
- 方案是 prospective（`prospective_only: true`），不冒充已执行结果或供应商报价。
- 危险步骤必须带防护与废弃处理；缺了就报，不靠“默认安全”。

## 2:40–3:00 边界

- 只生成与审计方案，不执行实验、不分析实测数据。
- 库存、价格、仪器档期要输入里真有；没有就标未知，不编造。
- 示例是技能包自带的合成方案，不是真实课题。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和写一份 protocol 文档有什么区别 | 文档给人读；这里每个算术与约束都能被脚本复算，改一个参数全套重算 |
| 能不能接实验室现有模板 | 输出是结构化 JSON，可按模板渲染；字段名与 case 契约对齐 |
| 安全审查能替代 EH&S 吗 | 不能；它只做方案层检查，机构审批仍要走 |
