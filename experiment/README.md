# 实验结果解释与异常分析（R4）

`SKILL.md` 定义通用实验结果解释与异常定位流程（结果趋势、异常点定位、按证据排序的可能原因、可执行复核步骤与有预算约束的后续实验方案），并在 R4 中新增零依赖标准库审计工具、逐记录隔离（per-record isolation）规则、复核评分卡与最小可运行示例。

## 目录结构

- `SKILL.md`：Skill 主体规程（含逐记录隔离、预算安全约束与交付前自查）。
- `scripts/experiment_audit.py`：零依赖 Python 3 标准库审计工具，提供 `xlsx-manifest`、`paired-cv` 与 `reconcile-endpoints` 三个子命令。
- `control_audit.py`：独立对照组稳健 MAD 筛查脚本（Python 3 标准库，保留 R3 全部能力）。
- `least_squares_call.py`：NumPy `linalg.lstsq` 调用取证封装（记录版本、签名、入参、数组 SHA-256、警告与重算 SSE，保留 R3 全部能力）。
- `references/scorecard.md`：交付前自查清单与复核评分卡。
- `example/`：自包含的合成最小可运行示例（明确标注为示例，不冒充正式案例）。

## 1. 零依赖审计工具（`scripts/experiment_audit.py`）

仅依赖 Python 3.9+ 标准库，无需安装 `openpyxl`、`pandas` 或 `scikit-learn`。建议单个案例最多调用两次（预算安全），且脚本异常不得阻塞 `result.json` 与已有可核验结论的交付。

### 1.1 多工作表 `.xlsx` 清单（`xlsx-manifest`）

通过 `zipfile` 与 `xml.etree.ElementTree` 直接解析 `.xlsx` 压缩包内的 `xl/workbook.xml`、关系表与各工作表 XML，输出文件 SHA-256、工作表列表、隐藏状态、维度、`row_count`、`non_empty_row_count`、`cell_count` 及单表 `xml_sha256`：

```bash
python3 scripts/experiment_audit.py xlsx-manifest /path/to/workbook.xlsx --output manifest.json
```

### 1.2 配对交叉验证审计（`paired-cv`）

从折预测 CSV（自动识别宽表 `fold,y_true,pred_a,pred_b` 或长表 `fold,estimator,y_true,y_pred`，可选 `sample_id`）计算每折指标（`accuracy`、`macro_f1`、`rmse`、`mae`）、跨折均值与样本标准差、逐折配对差值（`delta_b_minus_a`）、胜负平统计，并在存在跨折 `sample_id` 重叠时发出 `leakage_warnings`：

```bash
python3 scripts/experiment_audit.py paired-cv example/sample_cv_predictions.csv --metric accuracy
```

### 1.3 端点对账与逐记录隔离（`reconcile-endpoints`）

将读数表与可选的参考清单（`--manifest`）或表内预期列进行对账，检查 ID 冲突、时间点冲突（支持 `--time-tol`）、单位冲突、重复键、缺失字段与非数值读数。核心保证为 **per-record isolation**：单行或少数行出现冲突时，绝不抛出未捕获 `ValueError` 中断整案，而是将问题行隔离到 `conflicts`（附行号、原因与原始行），同时保留并输出所有干净的 `verified_endpoints`，状态如实标为 `partial_with_conflicts`：

```bash
python3 scripts/experiment_audit.py reconcile-endpoints \
  example/sample_endpoints.csv \
  --manifest example/sample_manifest.csv
```

## 2. 独立对照稳健筛查（`control_audit.py`）

输入 CSV 列为 `cohort,metric,unit,id,role,value`。同一 `cohort` 代表同工况、同批次或其他有依据的匹配组，`metric` 和 `unit` 必须与原始数据语义一致。仅 `control` 参与基线，`candidate` 为待核查运行或样本，`id` 在分组内唯一。

最小示例（合成演示数据）：

```csv
cohort,metric,unit,id,role,value
run-A,readout,mV,c1,control,99
run-A,readout,mV,c2,control,100
run-A,readout,mV,c3,control,101
run-A,readout,mV,c4,control,100
run-A,readout,mV,c5,control,98
run-A,readout,mV,candidate1,candidate,110
```

运行 `python3 control_audit.py sample.csv audit.json --threshold 3.5`。筛查分数为偏差除以 `1.4826 × MAD`。阈值需来自题面、质控协议或明确声明的探索性约定；零 MAD、对照不足、非法读数单独返回且分数为空。该方法不拟合时间漂移，不提供显著性检验，也不裁决异常原因。

## 3. 最小二乘调用核对（`least_squares_call.py`）

若规程要求 NumPy 最小二乘，在同目录运行：

```python
import json
import numpy as np
from least_squares_call import fit_lstsq

A = np.array([[1., 0.], [1., 1.], [1., 2.]])
y = np.array([1., 3., 6.])
fit, audit = fit_lstsq(A, y)
print(fit[0])
print(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False))
```

`keywords` 为 `{}` 表示按库默认省略 `rcond`；显式传入 `rcond=None` 或数值时记录对应参数。`matrix` 和 `response` 记录形状、dtype 与 SHA-256；`solver_residual_sumsq` 来自 NumPy，`recomputed_sse` 基于原输入与预测重算。若运行环境无 NumPy，可继续使用 `scripts/experiment_audit.py` 与 `control_audit.py`。

## 4. 适用边界与限制

- 所有脚本仅负责确定性核验与取证，不替代原始论文、实验规程、设备日志与领域阈值判读。
- `xlsx-manifest` 仅做结构与校验和清单统计，不计算 Excel 公式值。
- `paired-cv` 依赖调用方在各折训练集内部完成预处理与拟合；脚本通过 `sample_id` 跨折重叠检查提供泄漏预警，但无法事后消除外部预处理泄漏。
- 完整最小示例见 [`example/README.md`](example/README.md)，交付前自查见 [`references/scorecard.md`](references/scorecard.md)。
