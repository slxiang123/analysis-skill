# N-1 结果判据与输出字段

## 单场景怎样判断

`analysis_result.json` 中，`static_analysis.pre_fault` 和 `static_analysis.post_fault` 各有自己的潮流结果 ID、`status` 和 `checks`。`transient_analysis` 记录电磁暂态的结果 ID、故障五元组、`status` 和实际量测对应的 `checks`。两类结论分别报告。各检查通过时，摘要只给出 `{"status": "passed"}`。报告异常时应指明阶段、元件、判据和触发该判据的数据。

## 静态分析

故障前检查原工况，故障后检查退出故障支路后的工况。每个阶段以当次潮流的完整母线表、支路表及日志为依据，故障后另用故障前母线表比对母线和负荷变化。

| 摘要字段 | 判定方法与异常证据 |
| --- | --- |
| `convergence` 收敛 | 日志出现 `Power flow case solved` 且没有 error、fatal 或 critical 级别日志时通过。缺少成功标志或出现错误时为 `needs_review`，报告列出求解标志和相关日志。 |
| `voltage` 母线电压 | 检查全部已有母线的 `Vm/pu`，包括疑似失负荷的母线。有效正值低于 0.90 或高于 1.10 时为 `failed`，给出母线、实际值、越限方向和幅度。两端点均合格。无明确越限但数值无效、缺表或表结构异常时为 `needs_review`。 |
| `island_or_load_loss` 疑似孤岛或失负荷 | 基准工况筛查隔离、忽略、未连接等日志。故障后同时比较母线是否缺失，或基准非零的母线汇总负荷 `Pload/Qload` 是否两者均归零（默认判零容差分别为 1e-6 MW、1e-6 Mvar）。数据有效且两类证据同时出现时为 `failed`，结论为“疑似存在孤岛或失负荷。”。只有一类证据、缺基准、未确认收敛或比较数据无效时为 `needs_review`。数据有效且均无异常时为 `passed`。报告保留相关日志、缺失母线及归零负荷的前后值。 |
| `power_balance` 全模型功率平衡 | 对 P、Q 分别计算残差 `Σ发电 − Σ负荷 ± Σ并联功率 − Σ支路两端流入功率`。默认容差为 `max(0.5, 0.001 × 规模)`，单位分别为 MW、Mvar。规模取该分量发电、负荷、并联功率各自按元件求绝对值之和后的最大值。任一残差绝对值超过容差即失败，报告同时给出残差及容差。非零并联功率符号未指定且无法由母线残差唯一确认，或必需功率列无效时为 `not_evaluated`。 |
| `losses` 支路损耗 | 对每条有效支路，`Pij+Pji` 为有功损耗，`Qij+Qji` 为净无功消耗（允许为负）。默认有功损耗低于 −1e-6 MW 时失败。可选损耗列与两端和之差超出默认 1e-6 容差或该列无效时待复核。汇总不完整时该项可为 `not_evaluated`。在数据完整时，全模型有功损耗与正有功负荷的比值大于 5%，或有功损耗超过负荷且至少一者为正，仅产生 `warning`。 |

阶段状态按以下顺序决定：

1. 五项中存在 `failed`，阶段为 `failed`。
2. 无失败，但数据检查有问题，或五项中存在 `needs_review`、`not_evaluated`，阶段为 `needs_review`。
3. 其余情况为 `passed`。单独的损耗告警随报告保留。完整报告的 `executed_checks_pass` 分别为 `false`、`null`、`true`。

完整报告另列范围外项目，包括线路及变压器过载、发电机 P/Q 限值、动态稳定、精确孤岛拓扑与失供量。该清单独立于上述五项的阶段状态。静态阶段失败或待复核的结论应在报告中保留，即使暂态检查通过。

## 暂态分析

示例的母线电压有效值与额定电压键分别为 `Vrms`、`VBase`。同步机共同参考下的转子电角度、标幺转速和额定频率键分别为 `theta_o`、`wr_o`、`freq`。各判据使用同一次暂态仿真的标量曲线。同组曲线须共用从零开始、递增、等间隔并覆盖仿真末端的时间轴（末端允许一个采样周期的容差）。同一用途的不同 RID 合并为一组，机间功角覆盖所有登记机组对。不同用途可以使用不同的元件集合和采样率。已登记但曲线缺失、重复或无效会报错。

| 摘要字段 / 返回字段 | 判定方法 | 失败时记录 |
| --- | --- | --- |
| `bus_voltage` / `voltage_ok` | 将各母线电压有效值（kV）除以对应额定电压（kV）。从故障前 1 s 窗口内的首个样本检查至仿真结束。默认严格低于 0.7 p.u. 的连续样本累计达到 1.0 s 即失败，每个样本计一个实际输出采样周期。等于或高于阈值时重新计数。该项仅检查低电压，`low_ratio` 和 `duration` 可调整。 | `violations` 逐段给出母线、最低 kV/p.u.、阈值、起止时间及持续时长。`end_time_s` 为最后一个低压样本的时刻，`duration_s` 为连续样本数乘采样周期。 |
| `frequency` / `frequency_ok` | 每台机组的标幺转速乘本机额定频率得到 Hz。整个仿真中任一采样点低于额定值的 98% 或高于 102% 即失败，在边界上通过。以 50 Hz 为例，49 至 51 Hz 均合格。 | `nominal_hz`、`relative_limit` 及各越限机组首次越限的 `generator`、`time_s`、`frequency_hz`。 |
| `angle` / `power_angle_ok` | 对登记的每一对机组，逐时刻计算共同参考下的转子电角度差（rad），将差折回主值，再沿时间轴解卷绕并换算为度。全时段最大绝对角差严格大于 360° 即失败，等于 360° 合格。只有一台机组时为 `not_evaluated`。 | `limit_deg` 及各越限机组对的 `generators`、最大绝对角差 `max_separation_deg` 和峰值时刻 `time_s`。 |

`analyze_bus_voltage` 用 `rated_voltage_key` 逐母线解析额定电压。故障前窗口必须有有效样本，窗口电压中位数接近零会报错。`analyze_synchronous_generator` 在有转速量测时要求指定 `rated_frequency_key`。对应元件的参数值缺失或为空时取 50 Hz，非法值或同组机组额定频率不一致时报错。两个入口均使用本次仿真的 `config_name` 解析额定参数。

未登记的量测在 `checks` 中省略。例如纯光伏模型和缺少功角和转速接口的同步机模型，都可能只有 `bus_voltage`。结合模型探查记录，在最终回复中分别说明新能源电源超出当前机组分析范围，或已识别的同步机缺少相应输出接口。暂态有任一 `failed` 时，`transient_analysis.status` 为 `failed`。没有失败且至少一项通过时为 `passed`，其余为 `not_evaluated`。例如，只登记一台机组的功角和频率，频率合格时暂态为 `passed`，其中功角仍标为 `not_evaluated`。

## 批量汇总

`batch_summary.csv` 只列本批至少一个场景实际记录过的暂态项。读取各项结果时按该文件的表头取列。场景级的未登记与已量测但无判据值，可在 `batch_result.json` 的 `stability` 中分别通过键缺失与值为 `null` 区分。

批次索引中的场景 `status` 表示执行是否成功。成功场景的 `overall_pass` 取各暂态布尔判据的逻辑与，忽略未评估项。全部未评估时为 `null`，执行失败时也为 `null`。计数用 `summary.failed` 表示执行失败，`failed_stability` 表示执行成功但暂态判据失败，`not_evaluated` 只统计执行成功且无布尔判据的场景。批量完成日志将 `summary.passed` 称为“电压检查通过”。例如，仅频率量测合格的场景也计入该数。报告电压通过数时只统计 `stability.voltage_ok` 为真的场景。静态阶段结论保存在各场景摘要中。

## 本次运行的产物

| 场景目录中的路径 | 内容 |
| --- | --- |
| `analysis_result.json` | `schema_version`、`run_id`、`model` 和两块业务摘要。各阶段记录 `job_name`、`config_name`、`result_id`。两块摘要各自的 `data_file` 和暂态 `plots` 均为相对场景目录的路径。 |
| `data/flow_result.h5` | 每个阶段完成后立即保存到 `pre_fault` 或 `post_fault` 分组。各组有 `context`、`execution`、`analysis`。有 runner 时另存完整 `bus_tables`、`branch_tables`、`logs` 以及显式指定的 `shunt_convention`。无 runner 时 `has_result=False`。暂态失败时，已保存的潮流结果仍保留。 |
| `data/emt_result.h5` | `initial_state` 记录故障五元组，`cut_times` 按引脚 0、1 保存两端切除时刻（秒）。`context`、`analysis`、`logs` 为 UTF-8 JSON 数据集。`outputs/plot_*/trace_*` 保存每条原始曲线的 `x` 和 `y`，包括向量的各分量。 |
| `plots/` | 按实际量测生成带时间戳的 `BusVoltage`、`GeneratorAngle`、`GeneratorFrequency` HTML 图。 |

暂态 HDF5 按实际量测写入矩阵（元件 × 采样点）。母线电压使用 `bus_voltage_data`、`time`、`component_keys`、`rated_voltage`。同步机转子电角度（rad）和频率（Hz）分别使用 `power_angle_data`、`frequency_data`，每组都有同前缀的 `_time` 与 `_component_keys`。`analysis_scope` 标识实际分析的量测，单独检查电压时为 `monitored_bus_voltage_only`。
