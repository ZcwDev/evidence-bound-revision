# DSH 科研插件工作台与定量溯源校验（DSH Research Plugin Workbench）

本 Skill 包面向 DeepSeek Harness（DSH）科研插件赛题（`challenge-cc48cba0`），将科研定量数据溯源校验能力（保留自 r3 的确定性核心 `scripts/check_claims.py`）与插件交付包审计能力（`scripts/plugin_audit.py`）结合，帮助研究者在综述、汇报与实验分析中对 CSV 源表数值进行可回查核验，并按官方 100 分评分细则和交付规范完成自检。

## 1. 测试环境与安装配置

- **实测 DSH 版本**：DeepSeek Harness `0.2.1-rc.3`（离线/无凭据环境下通过本地文件系统 Skill 注册与 Python 确定性内核验证；若需在 DSH 中调用模型，请按 [DSH 官方开发指南](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/index.zh.md) 配置模型凭据）。
- **Python 依赖**：Python 3.9+ 标准库（零第三方依赖）。
- **安装方式**：将本 Skill 目录放入 DSH 工作空间的 `.dsh/skills/dsh-research-plugin-workbench/`（或直接作为 Skill 根目录加载），保持 `SKILL.md`、`scripts/`、`references/`、`example/` 与 `README.md` 相对路径不变。

## 2. 启动入口与目录结构

```text
.
├── SKILL.md                          # DSH Skill 定义与三阶段工作流
├── README.md                         # 本使用说明（版本、安装、启动、核对与复用说明）
├── references/
│   └── scorecard.md                  # 官方 100 分评分校准、零分红线与不确定性词表
├── scripts/
│   ├── check_claims.py               # 保留自 r3：CSV 唯一定位、哈希、单位隔离与相对误差核验
│   └── plugin_audit.py               # 新增三子命令审计 CLI（inventory / verify-plugin / verify-result）
└── example/                          # 明确标注的合成示例（非真实科研使用产物）
    ├── synthetic_source.csv
    ├── synthetic_claims.json
    ├── synthetic_claim_report.json
    ├── synthetic_plugin_manifest.json
    └── synthetic_result.json
```

在 DSH 界面或命令行（如 `dsh --profile headless`）中调用 `/dsh-research-plugin-workbench`，或直接在工作空间根目录运行下方确定性命令。

## 3. 使用合成样例跑通任务并核对结果

以下命令全部基于 `example/` 中的**合成样例**（`synthetic_*`），不代表真实科研使用证据：

```bash
# 步骤 1：运行定量论断溯源校验（验证直接读数、显式 kPa->MPa 换算与同量纲相对误差）
python3 scripts/check_claims.py \
  example/synthetic_source.csv \
  example/synthetic_claims.json \
  /tmp/synthetic-claim-report.json

# 步骤 2：清点插件包文件，核查 UTF-8 扩展名卫生与相对路径 SHA-256
python3 scripts/plugin_audit.py inventory \
  --root . \
  --output /tmp/plugin-inventory.json

# 步骤 3：校验插件包结构、README 交付要素、check_claims 报告源哈希与演示/真实使用边界
python3 scripts/plugin_audit.py verify-plugin \
  --manifest example/synthetic_plugin_manifest.json \
  --root . \
  --output /tmp/plugin-audit.json

# 步骤 4：校验最终 result.json 的可移植 SHA-256 来源、结构化 uncertainties 与诚实 partial 门禁
python3 scripts/plugin_audit.py verify-result \
  --result example/synthetic_result.json \
  --root . \
  --output /tmp/result-audit.json
```

**核对方法**：四条命令均应返回退出码 `0`。检查 `/tmp/synthetic-claim-report.json` 中的 `source_sha256`、`record_end_line`、`unit_status`（`verified` / `converted` / `derived_percent`）与 `delta`；检查 `/tmp/result-audit.json` 确认 `status` 为诚实的 `partial`（因仅含合成样例且离线无模型凭据），且 `rubric_assessment.real_usage_and_benefit.score` 为 `0`。

## 4. 复用说明与版本改进

- **复用来源**：`scripts/check_claims.py` 完整保留自本赛题历史迭代 `r3`（`csv-claim-check`），维持原有 CSV 唯一行定位、高精度 `Decimal` 运算、显式 `convert_from` / `operand_unit_columns` / `common_unit` 单位核验与源表只读约束。
- **r4-candidate 改进**：新增 `scripts/plugin_audit.py`（`inventory`、`verify-plugin`、`verify-result` 三项确定性门禁）与 `references/scorecard.md`，将官方 100 分评分细则、三项交付物检查、零伪造工具输出、可移植相对路径 SHA-256 校验、结构化 `uncertainties` 分型及“仅有演示样例时实际使用维度计 0 分并降级为 `partial`”的硬性门禁固化为可复现的自动化校验。
