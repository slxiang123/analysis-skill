---
name: n-1-transient-stability
description: 在 CloudPSS 上编写或执行线路、变压器单次或批量 N-1 分析。各类拓扑均支持故障前后潮流检查和暂态母线电压分析。电源侧暂态判据限于传统同步发电机的频率和机间功角。支持随机采样、指定元件和全扫描。
---

# N-1 静态与暂态稳定性分析

先只读探查模型，再按案例编排计算。仅要求生成脚本时，完成探查和静态校验。

## 资源

- 编写流程时查阅工具箱接口和单次编排。 [工具箱 API](references/toolbox_api.md) · [单次案例](examples/single_n1_analysis.py)
- 批量任务通过库构建并执行场景。 [批量 API](references/batch_api.md) · [批量案例](examples/batch_n1_analysis.py)
- 查阅各项分析的计算原理、阈值与适用条件。 [分析原理与判据](references/result_analysis.md)
- 审查算法时阅读源码参考。 [算法源码参考](references/result_analysis_algorithms.py)

## 环境与连接

- 使用 Python ≥ 3.12 的工作区 `.venv`。需新建时用 `python -m venv .venv`，或用 `uv venv .venv --python <版本>`。定位本 Skill 的 `assets/n_1analysis-*.whl`，用虚拟环境解释器执行 `-m pip install "<wheel>"`。无 pip 时用 `uv pip install --python <解释器> "<wheel>"`。存在同级 `vendor/` 时优先加 `--no-index --find-links <vendor>`。
- 用同一解释器验证包版本与导入路径，并执行探查、校验和正式脚本。同版本 wheel 更新时强制重装。环境创建、安装或导入失败时停止并报告解释器、失败命令和错误摘要。
- 运行时从环境变量读取连接配置，令牌依次取 `SIMSTUDIO_TOKEN`、`CLOUDPSS_TOKEN`，地址取 `CLOUDPSS_API_URL`，缺省为 `https://cloudpss.net/`。部署指定自定义变量时优先读取并显式传入 `set_config(token=..., api_url=...)`。探查器和校验器分别用 `--token-env`、`--api-url-env` 接收变量名。
- 保护凭据，禁止硬编码、回显或复制令牌，禁止直接读取 `.env` 内容。脚本使用已安装的包，避免复制工具箱、重写算法或向 `sys.path` 添加 Skill 目录。按用户授权范围编辑工作区文件。

## 输入与缺省值

必填 `cloudpss_model`，格式为 `model/{username}/{project_key}`。模型 RID 映射、量测输出键和额定参数键来自探查。

- `trans_key` 接收线路或变压器实例 key 或唯一 label。用户未指定目标时随机选取。
- `side` 取 `0` 表示首端，`1` 表示末端，`(0,1)` 表示线路长度比例。
- `fault_start_time` 为有限非负秒数，应晚于仿真初始化。
- `cut_time` 为有限非负的绝对时刻（秒），各值满足 `fault_start_time ≤ cut_time ≤ end_time`。标量或单值列表表示同时切除，双值列表保留引脚 0、1 的顺序。
- `fault_type` 取 `0` 表示无接地故障的支路切除，`1–7` 依次对应 A、B、C、AB、BC、AC、ABC 接地。
- `end_time`、`step_time`、`sample_freq`、`n_cpu` 为正数。`solver_option`、`show_logs`、`show_plots` 按案例接口传入。

采用单次案例的运行缺省值 `end_time=30`、`step_time=0.00005`、`sample_freq=200`、`n_cpu=1`、`solver_option=0`。未指定的故障字段用 `generate_random_fault_params()` 补齐。其缺省开始时刻为 3 s、切除时刻为 3.08–3.20 s、故障类型为 7。合并后打印并校验实际值。

由模型路径和流程生成用户名、项目 key、方案名、运行及批次标识、归档路径和判据结果。应用脚本解析 `save_path`，优先取显式值，其次取 `N1_SAVE_PATH`，缺省为脚本同级 `results/`。相对路径以脚本目录为基准。

## 能力边界

- **静态分析。** 适用于具备潮流结果的传统、新能源及混合拓扑。
- **暂态母线电压。** 各类拓扑均可量测母线电压并检查持续低电压，包括光伏、风电及混合拓扑。按探查结果配置电压有效值输出和额定电压参数。接口或参数无法确认时，记录缺项及原因。
- **暂态电源分析。** 功角和频率判据仅适用于具备相应量测的传统同步发电机，包括混合拓扑中的同步发电机。光伏、风机等新能源电源本体的暂态响应超出当前能力范围。纯新能源场景的暂态分析限于母线电压。混合场景仅对已确认的传统同步发电机配置机组判据。
- **覆盖确认。** 依据元件定义确认电源类型。类型未确认的电源暂不配置机组判据。报告列明已分析的电源类型和量测缺项。

## 模型探查

在工作区用虚拟环境解释器运行 [探查器](scripts/probe_model.py)，从实际 Skill 目录定位脚本。

~~~text
<解释器> "<Skill目录>/scripts/probe_model.py" --cloudpss-model model/<owner>/<project> --output results/model_probe.json
~~~

1. 核对 `model`、`model_revision`。用 `type_summary` 和 `components_by_definition` 识别顶层母线、交流线路、变压器与全部电源 RID，包括自定义元件。用 `definition_errors` 标记待确认定义。探查保留原始连线，范围限于顶层。
2. 在 `definitions[RID].revision` 中核对 `parameters[].items[]`、分组生效条件、`pins` 和 `documentation`。用 `instances` 的 `args`、`pins` 及键出现次数核实适用实例。按物理含义、单位和维度选择接口。量测使用可通过 `args[measured_key]` 设置的标量输出，额定参数保留表达式，由计算参数方案求值。
3. 核对目标属于配置的线路或变压器 RID，并具备引脚 `"0"`、`"1"`。线路中间故障须支持按 `Length` 拆分。用户指定目标时匹配唯一实例，存在多个匹配时列出候选 key 供选择。随机或全扫描时核对候选范围。
4. 记录用途、RID、键、单位、适用实例及依据。用户已有映射须经当前模型核对。发现模型结构变化时重新探查。

按探查结果配置脚本。

- 为 `N1AnalysisToolbox` 配置 `bus_rids`、`line_rids`、`transformer_rids`。每类可含多个 RID，缺少的类传空元组。批量候选与场景运行使用同一配置。
- **母线持续低电压**使用 `MEASUREMENTS` 的 `bus` 项登记电压有效值（kV），在 `BUS_RATED_VOLTAGE_KEYS` 按 RID 配置额定电压键（kV）。
- **同步机机间功角**使用 `angle` 项登记共同参考下的转子电角度（rad）。至少两台机组时比较全部机组对，含跨 RID 组合。单机保留曲线，判据为未评估。
- **同步机频率**使用 `speed` 项登记标幺转速，在 `GENERATOR_FREQUENCY_KEYS` 按 RID 配置额定频率键（Hz）。

每个 RID 与用途在 `MEASUREMENTS` 配置一行，包含用途、RID、输出键和图名。所需接口或额定参数无法确认时，省略该量测行。

## 场景编排

每个 `run_scenario()` 新建工具箱，设置 `delete_edges=True` 后调用 `set_initial_conditions()` 获取模型并将图形连线转换为命名引脚。模型编辑限于内存副本，提交计算消耗远程资源。

1. 校验模型路径、仿真参数、显式切除时刻及 `MEASUREMENTS` 重复项。获取模型后用 `resolve_component_key()` 解析显式故障目标，并核对线路或变压器索引。
2. 调用 `create_sa_canvas()`。按名称查重并创建或复用 `SA_电磁暂态仿真`（emtps）、`SA_潮流计算`（power-flow）、`SA_参数方案`。更新暂态参数并清空 `output_channels`。
3. 对 `toolbox.project` 执行故障前潮流（`write_back=True`、`stage="pre_fault"`）。确认 `Power flow case solved` 且无错误日志后写回内存。提取完整快照，执行静态检查并立即归档。执行状态为 `success` 且 `extract_power_flow_result()` 成功才继续，将执行摘要与简化表合并后赋给 `toolbox.pf_result`。
4. 生成回退值，合并并校验故障参数。单次流程在此检查候选是否为空，批量 `random`/`all` 在构建场景时先校验候选。
5. 克隆写回后的模型为 `post_pf_project`，先删除原始故障支路，再执行故障后潮流（`write_back=False`、`stage="post_fault"`）。用同次运行的完整故障前快照作 `baseline_snapshot`，完成检查后立即归档。
6. 回到 `toolbox.project`，调用一次 `set_n_1_ground_fault(..., config_name=CONFIG_NAME)`，再登记量测。此时校验所选实例的量测输出键。
7. 有有效量测登记时调用 `run_project(toolbox.project, ...)`，返回 `-1` 即失败。仿真返回后，从 `emt_runner` 提取登记曲线，按本次参数方案解析额定值并执行判据。
8. 将实际暂态分析返回值列表传给 `save_emt_hdf5()` 和 `save_analysis_result()`。`trans_id` 取 `fault_result["transKey"]`。

- 故障前后潮流分别使用 `pre_fault_pf_runner`、`post_fault_pf_runner`。`save_power_flow_hdf5()` 按阶段写入 `data/flow_result.h5`，无 runner 时传 `snapshot=None`。基准潮流执行与简化表提取成功后，静态结论为 `failed` 或 `needs_review` 仍可继续暂态。
- 暂态故障通过两端串联的三相断路器切除，阶跃信号在 `cut_time` 从 1 跳到 0。接地故障结束时刻 `fe` 默认 99999 s，可由 `PSAT_FAULT_PERMANENT_END_TIME` 配置。线路中间故障按当前参数方案求值 `Length`，按比例拆分，两个线段的 `ModelType`、`Decoupled` 均置 0。潮流阶段直接删除支路，暂态阶段使用断路器。
- `add_component_output_measures()` 按本次 `config_name` 登记启用实例。`analyze_bus_voltage()` 和 `analyze_synchronous_generator()` 接收登记表，按实例 key 和曲线名匹配。同用途共用从零开始、等间隔并覆盖仿真末端的时间轴，不同用途可独立采样。原始标量、向量曲线均写入 HDF5 的 `outputs`。
- **无暂态量测。** 所有量测组为空时，在提交暂态前抛出 `RuntimeError`。已归档的潮流结果保留在 `data/flow_result.h5`，本次无暂态文件和 `analysis_result.json`。批量将该场景计为执行失败，并保留已归档阶段的静态状态。

## 批量执行

以相同分类 RID 创建只读工具箱（`delete_edges=False`），调用 `build_scenarios()`。

- `random` 要求 `count ≥ 1`。指定 `seed` 时预采样元件，运行时每场景使用 `seed + i`。
- `keys` 接收 `trans_keys`，支持 key、label 或含 `trans_key` 的逐项覆盖字典。
- `all` 遍历 `get_transmission_keys()` 返回的线路和变压器。

故障字段依次使用逐项覆盖、`defaults`、模式缺省值。`keys`/`all` 缺省 `side=0`、`fault_start_time=3.0`、`cut_time=3.1`、`fault_type=7`。`random` 的剩余空项由场景函数补齐。示例 CLI 用 `--cut-time` 接收一至两个时刻，批量通过 `defaults` 传递。

将 `run_scenario` 作为 `scenario_runner` 传给 `run_batch()`，用 `runner_kwargs` 传仿真参数。每场景使用原工况和独立工具箱，应用脚本避免手写场景循环或复用探查实例。

`backend` 可显式指定。省略时公网 `https://cloudpss.net/` 使用 `sequential`，其他 API 地址用 `ray`。Ray 依赖 `n_1analysis[batch]`，缺失或初始化失败时回退顺序执行，默认 `max_workers=6`。场景异常默认记录后继续。设置 `stop_on_error=True` 时，顺序后端在首个执行失败后保存部分汇总并抛错，Ray 后端待已提交任务返回后汇总并抛错。

## 校验、运行与报告

- 用 `compile()` 和 [脚本校验器](scripts/validate_n1_script.py) 检查生成脚本。自定义连接环境变量须用校验器参数声明，业务参数按案例接口传入。
- 后台执行，启用 stdout/stderr 行缓冲或用 Python `-u`，将输出重定向到日志。启动后检查日志开头并持续跟踪。单次正常完成标记为 `=== N-1 分析流程完成 ===`，批量为 `=== N-1 批量分析流程完成 ===`。标记表示流程返回，判据结论以归档为准。
- 单场景产物位于 `{save_path}/{project_key}/runs/{run_id}/`。批量场景 `run_id` 为 `{batch_id}__{scenario_id}`。批次文件 `batch_result.json`、`batch_summary.csv`、`scenarios.json` 位于 `{save_path}/{project_key}/batches/{batch_id}/`。
- 报告电源类型、RID、量测覆盖和缺项原因。分别报告故障前、故障后静态结论和已执行的暂态判据，列出异常证据及产物路径。执行失败时指出阶段和错误。仅生成脚本时报告已配置范围。
- 低电压逐事件报告与故障的关系及恢复时刻。首帧已低压时说明检查窗口开始时已低压，末帧未恢复时说明截至仿真结束仍低压。机组频率越限时报告各时段越限机组数和每台首次越限的时刻、频率与方向。功角使用“机间功角越限”“机间功角未越限”或“机间功角越限检查未评估”，越限时报告机组对总数、越限对数、分段计数、首次越限及最大角差的机组对和时刻。无故障或缺少故障时刻时按全时段报告。系统失步与故障归因须有独立证据。 [结果判据](references/result_analysis.md#暂态分析)
- 批量区分执行失败、暂态判据失败和未评估，按实际执行的检查统计。 [批量汇总](references/batch_api.md#run_batch)
