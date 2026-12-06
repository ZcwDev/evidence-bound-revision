# 实验结果解释与异常分析（R5）

`SKILL.md` 定义通用实验结果解释与异常定位规程（溯源清单、逐记录隔离、趋势与异常证据链、配对/非配对交叉验证分离、最小二乘取证、预算约束后续实验方案），并在 R5 中收紧主规程为高信号结构化指令，新增确定性 `verify-result` 交付契约门禁。

## 目录结构

- `SKILL.md`：精简高信号主规程（~55 行，覆盖五阶段审计与交付门禁）。
- `scripts/experiment_audit.py`：零依赖 Python 3.9+ 标准库审计工具，提供 `xlsx-manifest`、`paired-cv`、`reconcile-endpoints` 与 `verify-result` 四个子命令。
- `control_audit.py`：独立对照组稳健 MAD 筛查脚本（与 R4 逐字节一致）。
- `least_squares_call.py`：NumPy `linalg.lstsq` 调用取证封装（与 R4 逐字节一致）。
- `references/scorecard.md`：R5 交付前自查清单与复核评分卡。
- `example/`：自包含的合成最小可运行示例（含 `sample_result.json`，明确标注为合成示例）。

## 1. 零依赖审计工具（`scripts/experiment_audit.py`）

仅依赖 Python 3.9+ 标准库，无需安装 `openpyxl`、`pandas` 或 `scikit-learn`。

### 1.1 多工作表 `.xlsx` 清单（`xlsx-manifest`）

通过 `zipfile` 与 `xml.etree.ElementTree` 直接解析 `.xlsx` 压缩包内的 `xl/workbook.xml`、关系表与各工作表 XML，输出文件 SHA-256、工作表列表、隐藏状态、维度、`row_count`、`non_empty_row_count`、`cell_count` 及单表 `xml_sha256`：

```bash
python3 scripts/experiment_audit.py xlsx-manifest /path/to/workbook.xlsx -o manifest.json
```

### 1.2 配对与非配对交叉验证审计（`paired-cv`）

从折预测 CSV（自动识别宽表 `fold,y_true,pred_a,pred_b` 或长表 `fold,estimator,y_true,y_pred`，可选 `sample_id`）计算每折指标（`accuracy`、`macro_f1`、`rmse`、`mae`），**显式分离** `paired_metrics`（逐折配对差值 `paired_delta_b_minus_a_mean`/`sd`、胜负平）与 `unpaired_metrics`（各估计器自身全部可用折的均值与标准差），并检测跨折 `sample_id` 泄漏：

```bash
python3 scripts/experiment_audit.py paired-cv example/sample_cv_predictions.csv --metric accuracy
```

### 1.3 端点对账与逐记录隔离（`reconcile-endpoints`）

将读数表与可选参考清单（`--manifest`）对账，检查 ID/时间点/单位冲突、重复键、缺失字段与非数值读数。核心保证：**逐记录隔离（per-record isolation）且绝不对缺失重复单元格填零**（`zero_filled_missing_cells: false`），问题行隔离至 `conflicts`，干净行保留在 `verified_endpoints`：

```bash
python3 scripts/experiment_audit.py reconcile-endpoints \
  example/sample_endpoints.csv \
  --manifest example/sample_manifest.csv
```

### 1.4 最终结果契约门禁（`verify-result`）

在交付 `result.json` 前校验：
1. `case_id`、`status`、`sources`（必须含 64 位 SHA-256 与可移植相对路径，拒绝宿主机绝对路径与 `..`）。
2. 类型化 `uncertainties`（每条必须为 `{id, category, severity, affected_ids, description}`）。
3. 诚实状态强制：凡存在阴性对照失败、端点冲突、CV 泄漏/配对异常或原始工作表/重复样本缺失，强制 `status` 为 `partial` / `partial_with_conflicts` / `insufficient_evidence` / `blocked`（禁止标为 `complete`）。
4. CV 指标必须显式分离 `paired_metrics` 与 `unpaired_metrics`。
5. 禁止对缺失重复单元格填零（检测填零标志、策略文本及 `raw_value` 缺失却 `value == 0` 的记录）。

```bash
python3 scripts/experiment_audit.py verify-result example/sample_result.json
```

## 2. 独立对照稳健筛查（`control_audit.py`）

输入 CSV 列为 `cohort,metric,unit,id,role,value`（仅 `control` 参与基线，`candidate` 为待核查样本）。运行 `python3 control_audit.py sample.csv audit.json --threshold 3.5`。筛查分数为偏差除以 `1.4826 × MAD`；零 MAD、对照不足、非法读数单独返回。

## 3. 最小二乘调用核对（`least_squares_call.py`）

规程要求 NumPy `linalg.lstsq` 库默认时调用 `fit_lstsq(A, y)`（省略 `rcond`），记录版本、签名、入参、数组 SHA-256、警告、秩、奇异值与重算 SSE；显式 `rcond=None` 或数值截断另行标注。

## 4. 适用边界

- 脚本仅负责确定性核验与取证，不替代原始论文、实验规程、设备日志与领域阈值判读。
- 完整示例见 [`example/README.md`](example/README.md)，自查清单见 [`references/scorecard.md`](references/scorecard.md)。
