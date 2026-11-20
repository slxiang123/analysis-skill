---
name: n-1-transient-stability
description: 用于在 CloudPSS 上编写或执行单次、批量线路或变压器 N-1 分析。按模型中的电源类型和量测接口确定分析范围。执行故障前后潮流静态检查，暂态默认分析母线电压，对可量测的同步发电机检查频率和机间功角。批量支持随机采样、指定元件清单和全元件扫描。
---

# N-1 静态与暂态稳定性分析

先探查目标模型，确认拓扑中实际使用的元件定义 RID、量测接口和故障候选，再按示例中的 `run_scenario()` 编排故障前后潮流、故障切除、电磁暂态仿真、判定和保存。单次脚本直接调用该函数，批量脚本将其交给 `n_1analysis.batch.run_batch()`。

## 资源使用

- 编写或修改流程前阅读 [N1AnalysisToolbox API](references/toolbox_api.md)，以公开方法签名、参数和返回值为准。
- 阅读 [完整案例](examples/single_n1_analysis.py) 掌握单次编排结构。案例中的量测元件 RID、量测参数名和故障元件是一个模型约定，不能未经探查套用到其他模型。
- 批量任务（多随机样本、给定元件清单、全元件 N-1 扫描）阅读 [批量 API](references/batch_api.md) 和 [批量案例](examples/batch_n1_analysis.py)：批量案例把单场景 11 阶段流程封装为 `run_scenario()` 函数后交给 `run_batch(scenario_runner=...)`，不要在应用脚本里手写场景循环，也不要在多个场景间共用工具箱实例。
- 正式脚本直接调用工具箱的分析与保存方法。需要审查算法实现时，可查阅静态检查、母线电压和同步机分析的[源码参考](references/result_analysis_algorithms.py)。
- 使用已安装的 `n_1analysis` 包；不把技能目录加入 `sys.path`，不复制工具箱源码，不创建第二套故障或解析实现。
- 结果目录由应用脚本显式解析并通过 `save_path` 传给工具箱：未设置 `N1_SAVE_PATH` 时，默认保存到脚本文件同级的 `results/`；设置相对 `N1_SAVE_PATH` 时，也相对脚本目录解析；设置绝对路径时直接使用该路径。不要依赖工具箱安装位置或当前工作目录推断默认结果目录。
- 运行随 Skill 分发的只读探查器和编写正式分析脚本前，先按“Python 环境与依赖”一节准备工作区虚拟环境并安装 `assets/` 中的 `n_1analysis-*.whl`；动态定位 wheel，不假设本技能位于固定路径；安装失败立即停止并报告错误。

## Python 环境与依赖

运行探查器或正式分析脚本前，先准备工作区 `.venv`（Python ≥ 3.12；Windows 解释器为 `.venv/Scripts/python.exe`，其他系统为 `.venv/bin/python`）；不得把工具箱安装到系统级 Python。已有 `.venv` 仅在版本合格且能 `import n_1analysis` 时复用；否则先确认创建器版本 ≥ 3.12，再优先用其执行 `-m venv .venv`（如 `python3 -m venv .venv`）；失败时用 `uv venv .venv --python <Python ≥ 3.12>`。

动态定位本 skill `assets/` 中唯一的 `n_1analysis-*.whl`，只向 `.venv` 安装：优先用 `<虚拟环境解释器> -m pip install "<wheel 路径>"`；无 pip 的环境（如未播种的 uv 虚拟环境）改用 `uv pip install --python <虚拟环境解释器> "<wheel 路径>"`；缺依赖时按部署环境约定的索引源补齐。若 wheel 同目录有 `vendor/`，安装时先加 `--no-index --find-links <vendor 路径>`。

若环境已装有旧构建的同版本 0.6.3，使用 `<虚拟环境解释器> -m pip install --force-reinstall --no-deps "<wheel 路径>"` 或 `uv pip install --python <虚拟环境解释器> --reinstall-package n-1analysis "<wheel 路径>"` 刷新工具箱。

安装后用该解释器验证版本、`import n_1analysis` 并记录实际路径；后续探查、静态检查、校验器和正式脚本均显式使用它。环境创建、安装或导入失败时停止，在探查 CloudPSS 前报告解释器路径、版本、失败命令及完整错误摘要。

## 输入边界

连接凭据只从环境变量读取，绝不硬编码进脚本。默认变量名：Token 优先 `SIMSTUDIO_TOKEN`、兼容 `CLOUDPSS_TOKEN`；API 地址 `CLOUDPSS_API_URL`，缺省 `https://cloudpss.net/`。部署环境另有约定的连接变量名（令牌或 API 地址）时，以调用方指示为准，脚本运行时读取该变量并作为 `set_config(token=..., api_url=...)` 的显式参数传入，读不到时再回退默认变量名。

自定义连接变量名须在静态校验时显式声明：令牌用 `--token-env <变量名>`，API 地址用 `--api-url-env <变量名>`，均可重复指定。只传变量名，不传凭据值；不根据名称猜测用途，不把业务变量声明为连接变量。默认白名单仍可直接使用，未声明的其他环境变量仍报错。

生成可执行脚本或运行分析时，用户必须明确提供：

| 参数 | 约束 |
| --- | --- |
| `cloudpss_model` | 完整路径，格式为 `model/{username}/{project_key}` |

正式 workflow 还需要当前模型的元件映射。智能体从“正式脚本前的模型探查”的结果取得分类 RID、所需量测输出键和额定参数键。用户已有的映射可作候选，仍需与当前模型核对。RID 标识一个元件定义，同一 RID 下可有多个实例。故障目标使用实例 key，显示 label 只用于查找实例。

故障五元组和运行参数为可选，未指定时按"参数所有权"处理：

| 参数 | 约束 |
| --- | --- |
| `trans_key` | 交流线路或变压器的实例 key 或显示 label；label 重复时需从报错列出的候选 key 中选择一个。用户未限定故障元件时可省略，由正式脚本随机选择并告知实际 key；用户指向特定元件但未给出 key/label 时，先探查并确定唯一目标 |
| `side` | `0` 首端、`1` 末端、`(0,1)` 线路中间位置 |
| `fault_start_time` | 非负，单位秒；应晚于仿真初始化（案例默认 3 s） |
| `cut_time` | 有限非负的仿真绝对时刻秒；标量同时切除，两元素列表依次对应原引脚 0、1；每端不早于 `fault_start_time` 且不晚于 `end_time` |
| `fault_type` | 0–7；7 为三相接地故障 |
| `end_time` / `step_time` / `sample_freq` | 正数 |

其他运行参数（`n_cpu`、`solver_option`、`show_logs`、`show_plots`）同样由用户显式覆盖，未覆盖时用案例默认值。批量任务还有：模式 `mode`（random/keys/all）、场景数 `count`、元件清单 `trans_keys`、随机种子 `seed`、后端 `backend`、并行数 `max_workers`、`stop_on_error`；`batch_id` 与每场景 `scenario_id` 始终为派生参数。除派生参数和编排不变量外，用户可以覆盖任何公开 API 参数；只传递已确认的键，不转发未知键。

## 能力边界

**静态分析**适用于具备相应潮流结果的传统电网、新能源和混合拓扑。按故障前原工况和故障支路切除后的工况，分别报告潮流收敛、母线电压、疑似孤岛或失负荷、全模型 P/Q 平衡及支路损耗。

**暂态分析**中，生成单次或批量正式脚本时默认必须配置母线电压有效值量测（kV）和额定电压参数（kV），并调用 `analyze_bus_voltage()` 检查持续低电压。该要求适用于各类电源拓扑。若探查后无法确认可用的母线电压接口或额定电压键，继续其余可执行项，最终说明缺失条件，只对取得有效曲线且实际执行的判据给出结论。

0.6.3 的机组暂态分析仅覆盖已确认的同步发电机，包括混合拓扑中的同步机。同步机暂态量测仅登记转子电角度和标幺转速。即使探查发现有功输出，也跳过该接口，机组有功不参与暂态判定。风机、光伏等新能源电源自身的动态稳定性超出当前能力范围。按顶层模型的探查结果选择以下分析项。

| 探查到的电源 | 机组量测与分析范围 |
| --- | --- |
| 全部为风机、光伏等新能源电源 | 暂态仅做母线电压分析，静态检查照常执行。 |
| 同步机接口齐备，包括与新能源混合的拓扑 | 按同步机 RID 核对转子电角度和标幺转速输出。确认标幺转速输出和额定频率参数键后，登记转速并检查频率。至少两台同步机提供共同参考下的功角量测时，检查机间功角。只登记到一台同步机的功角时，保留角度曲线。 |
| 同步机已识别，部分或全部量测属性缺失 | 缺哪项就省略该 RID 对应的量测行，继续母线电压和其他已确认项。若所有同步机均无可用接口，暂态仅做母线电压分析，最终指出哪些同步机 RID 缺少哪些属性。 |
| 电源定义不足以确认类型 | 将相应 RID 记为类型未确认，继续已确认范围的分析。归类为纯新能源拓扑须有全部电源的类型依据。 |

以上电源分类和量测取舍由智能体直接执行，无需请求用户选择或等待确认。数值阈值、边界与汇总规则见[结果判据与输出字段](references/result_analysis.md)。

## 正式脚本前的模型探查

在用户工作区用已准备的虚拟环境运行[模型探查脚本](scripts/probe_model.py)。用实际 Skill 安装目录定位脚本，结果写入工作区。例如：

~~~text
<虚拟环境解释器> "<Skill目录>/scripts/probe_model.py" --cloudpss-model model/<owner>/<project> --output results/model_probe.json
~~~

探查器调用 SDK 获取顶层图纸中的元件和定义，保留原始连线状态，不展开子系统，不提交潮流或仿真。可用 `--token-env` 和 `--api-url-env` 传部署环境的变量名。按以下顺序把探查结果落实到正式脚本。

1. **盘点类型。** 核对 JSON 的 `model` 和 `model_revision`。逐个查看 `type_summary[RID]` 的实例数、各参数键和引脚键的出现次数。用 `components_by_definition[RID]` 定位实例 key 和 label。列出实际的母线、交流线路、变压器 RID，并盘点全部电源 RID，包括自定义元件。依据定义说明识别同步发电机、风机、光伏及其他电源。结合 `definition_errors` 标出类型未确认的 RID。
2. **核对结构。** 查 `definitions[RID].revision.parameters[].items[]` 的 key、参数说明、类型、单位、维度和生效条件，同时查看所属分组条件、`revision.pins` 和 `revision.documentation`。同一 RID 的量测接口统一，按定义确认一次，结合代表实例的 `args` 和 `pins` 理解字段用途。已确认的量测默认覆盖该 RID 的全部实例。用物理含义及单位识别接口。量测输出必须是工具箱可通过 `args[measured_key]` 设置的标量输出接口；额定值从输入参数读取，保留表达式供正式流程按参数方案解析。
3. **形成 workflow 输入。** 在生成脚本前列出「用途、定义 RID、输出键或额定参数键、单位、适用实例、判断依据」，逐项按下表填写。按“能力边界”确定每个 RID 要配置的量测，以及最终回复中要交代的缺项和原因。若所有暂态接口均不可用，执行可行的静态阶段并报告实际产物。故障目标的消歧见第 4 步。

| 用途 | 确认后填入单次或批量 workflow 的位置 |
| --- | --- |
| 故障候选与母线索引 | 将线路 RID 填入 `TRANSMISSION_LINE_RID`，变压器 RID 汇入 `TRANSFORMER_RIDS`（示例区分二绕组和三绕组）。按类传给 `N1AnalysisToolbox(bus_rids=..., line_rids=..., transformer_rids=...)`。同类可传多个 RID，已确认缺少的类传空元组。线路与变压器合计至少有一个可用实例。 |
| 母线低电压 | 填 `STANDARD_BUS_RID`、`STANDARD_BUS_VOLTAGE_KEY`（电压有效值输出，kV）和 `STANDARD_BUS_RATED_VOLTAGE_KEY`（基准/额定电压参数，kV）。输出键进入 `MEASUREMENTS` 的 `bus` 行，额定键传给 `analyze_bus_voltage(rated_voltage_key=...)`。 |
| 同步机功角、频率 | 按实际量测填 `SYNCHRONOUS_GENERATOR_RID` 和 `MEASUREMENTS` 中的 `angle`、`speed` 行。`GENERATOR_ANGLE_KEY` 为共同参考下的转子电角度输出（rad）；`GENERATOR_SPEED_KEY` 为标幺转速输出。登记转速时还须确认额定频率参数 `GENERATOR_FREQUENCY_KEY`（Hz），传给 `analyze_synchronous_generator(rated_frequency_key=...)`。 |

4. **确定故障目标。** 从线路、变压器 RID 对应的实例中确认目标，核对定义及实例引脚 `"0"`、`"1"`。若指定线路中间故障，还需确认该线路支持按 `Length` 拆分。指定 key 时直接核对，指定 label 或描述时匹配到唯一实例；重名或目标不唯一时列候选 key 请用户选择。未限定目标时，核对随机或全扫描涉及的候选范围，正式执行时报告实际 key。
5. **固化与复核。** 将本模型已确认的 RID 和键写入正式脚本开头的配置。在 `MEASUREMENTS` 中按 (RID, 用途) 各填一行。一个用途可以包含多个 RID；同一组合重复会在获取模型前报错。用 `BUS_RATED_VOLTAGE_KEYS` 和 `GENERATOR_FREQUENCY_KEYS` 分别配置各母线和同步机 RID 对应的额定参数键。批量 `build_scenarios` 与每个 `run_scenario` 使用同一组分类 RID。生成的脚本须在重新获取模型后、提交计算前按已确认配置核对故障候选、实例和所需键。指定目标用 `resolve_component_key()` 解析，并检查其归属 `acline_keys` 或 `trans_keys`；如结构已变化，重新探查。

## 故障设置

`fault_type` 取值 0–7：0 不设故障，1–6 依次为 A/B/C/AB/BC/AC 接地，7 为 ABC 三相接地（标准案例默认）。`side` 为故障位置：0 首端、1 末端、(0,1) 中间（工具箱把线路按比例拆分成两段）。`cut_time` 可为标量（两端同时切除）或两个时间的列表（两端先后切除）。

`set_n_1_ground_fault()` 在故障元件上编排以下 CloudPSS 元件：

| 元件 RID | 用途 |
| --- | --- |
| `model/CloudPSS/_newBreaker_3p`（两个） | 串入元件两端，`cut_time` 时刻由 1→0 断开 |
| `model/CloudPSS/_newStepGen` | 驱动断路器的阶跃信号（`@Sig_Breaker_*`） |
| `model/CloudPSS/_newFaultResistor_3p` | 接地故障电阻：`fs`=故障开始、`fe`=结束（默认 99999 永久）、`ft`=故障类型 |
| `model/CloudPSS/GND` | 接地点（`create_sa_canvas()` 已确保存在） |

## 标准案例参数

标准参数以完整案例为单一来源：复制 `examples/single_n1_analysis.py` 的 `main()` 默认值——`end_time=30`、`step_time=0.00005`、`sample_freq=200`、`n_cpu=1`、`solver_option=0`；故障未指定时由 `generate_random_fault_params()` 生成 `fault_start_time=3.0`、`cut_time` 为其后 0.08~0.2 s 随机、`fault_type=7`；故障前使用模型已有设置执行潮流并写回内存初始化；复制后删除故障支路执行故障后潮流，不修改电源或负荷出力。再合并用户明确提供的覆盖项。案例参数是编排基准，不代表对所有工程模型都最优；用户要求调整时说明依据。

## 参数所有权

- 用户输入：模型、故障五元组及用户主动覆盖的运行/专业参数。
- 探查输入：智能体根据当前模型确认各类元件的 RID、量测输出键和额定参数键，并将用户指定的故障目标解析为实例 key。
- 随机回退：用户未指定的故障参数由 `generate_random_fault_params()` 生成；`trans_key` 仅在用户未限定故障元件时随机回退。生成结果视为本次分析的显式配置，执行前打印/返回告知用户；不得静默把 0、1 或不存在的元件当作故障对象。
- 流程基准：用户未覆盖时采用完整案例默认值以及其中的计算、输出和保存设置。
- 派生参数：必须依据最终输入和上游状态产生，不能由用户独立指定或覆盖。

至少以下值属于派生参数：从模型路径拆分的 `username`、`project_key`；方案名（`SA_电磁暂态仿真`、`SA_潮流计算`、`SA_参数方案`）；`run_id` 与 `run_dir`；批量时的 `batch_id`、每场景 `scenario_id` 与 `run_id`（`{batch_id}__{scenario_id}`）；各保存方法真实返回的文件路径；实际执行的暂态判据结果与批次记录中的 `overall_pass`。

## 编排流程与不变量

单次脚本把下表 11 个阶段封装为一个 `run_scenario(cloudpss_model, scenario, ...)` 函数（以完整案例为准），在函数内部使用一个全新 `N1AnalysisToolbox` 实例按顺序执行；批量脚本复用同一函数形状，作为 `run_batch(scenario_runner=...)` 的场景函数逐场景调用。本节说明每个阶段的目的、关键机制和产物；不要改动下述机制。

前置事实：正式流程使用 `delete_edges=True`，`set_initial_conditions()` 获取模型时即把图形连线转换为命名引脚连接，后续接线通过引脚名完成。模型编辑发生在本次运行获取的内存副本中；流程基于该副本生成计算所需版本并提交远程仿真，不回写原云端工作区模型。

| # | 阶段 | 关键机制与不变量 | 阶段产物 |
| --- | --- | --- | --- |
| 1 | 校验并拆分模型路径 | 必须是 `model/{username}/{project_key}` 三段 | `username`、`project_key` |
| 2 | 获取模型 | `set_config(delete_edges=True)` + `set_initial_conditions()`；指定目标时再次校验探查确认的 `trans_key`，随机目标时再次校验候选范围非空；量测参数均须真实存在 | 命名引脚化的内存模型、元件索引 |
| 3 | 创建分析画布 | `create_sa_canvas` 幂等，并确保 GND 元件存在 | 故障画布与输出画布 |
| 4 | 创建/复用方案 | 先 `getModelJob`/`getModelConfig` 查重再创建；潮流 power-flow、emtps 暂态、参数方案各一；配置暂态 `end_time`/`step_time`/`n_cpu`/`solver_option` 并重置 `output_channels=[]` | 三个方案名及暂态方案 |
| 5 | 原工况潮流求解 | 对原模型执行潮流并请求写回。提取完整快照（无 runner 时为 `None`），保存静态报告至 `pre_fault`。仅执行状态为 `success` 且简化表提取成功时才继续 | 基准 `pf_result`、`flow_result.h5/pre_fault`、本次 `run_id` |
| 6 | 确定故障参数 | 用户输入优先；未限定故障元件时才随机选择 `trans_key`，其他缺失项随机回退；告知实际值并逐项校验 | `fault_params` |
| 7 | 故障后潮流与静态检查 | 克隆为 post_pf_project 后删除原始故障支路；执行 write_back=False、stage="post_fault" 潮流，完整快照带基准表分析；立即 save_power_flow_hdf5(stage="post_fault")，无 runner 时 snapshot=None | 独立副本、flow_result.h5/post_fault |
| 8 | 设置暂态故障 | 在 `toolbox.project` 上调用 `set_n_1_ground_fault(..., config_name=CONFIG_NAME)` 恰好一次，机制见"故障设置机制" | `fault_result`（解析后参数） |
| 9 | 添加量测 | 默认登记母线电压，再对已确认的同步机接口分别调用 add_component_output_measures 登记转子电角度或标幺转速，保存每组登记表 | 元件与曲线的对应关系 |
| 10 | 运行 | `run_project` 轮询至结束，返回 `-1` 即失败；显式传入 `toolbox.project`，使用真实 `toolbox.emt_runner.result` | `runner_id` |
| 11 | 判稳与保存 | 母线电压用 analyze_bus_voltage。有同步机量测时调用 analyze_synchronous_generator。将实际分析的返回值列表传给 save_emt_hdf5 和 save_analysis_result | 摘要、HDF5 和量测图 |

### 故障设置机制（最易错）

- `set_n_1_ground_fault()` 把故障元件两端引脚重命名为新引脚名，再在每端串入三相断路器；断路器由阶跃信号驱动，在 `cut_time` 时刻从 1→0 跳变实现切除。元件本身不删除。
- `cut_time` 为标量时两端同时切除；为两元素列表时按原元件引脚 0（首端）、1（末端）分别设置 `@Sig_Breaker_*1`/`*2`，不按时间排序，允许末端先切除。兼容单元素列表并归一为标量，非法长度、非有限值和越界值抛 `ValueError`。单次与批量示例 CLI 均用 `--cut-time <首端时刻> <末端时刻>`，一个值表示同时切除；批量共用值通过 defaults 传递，逐项覆盖仍优先。
- 接地故障为永久故障：`fe` 默认 99999（环境变量 `PSAT_FAULT_PERMANENT_END_TIME`），故障持续到仿真结束，只靠断路器切除元件来隔离。
- `side` 在 (0,1) 开区间时，工具箱深拷贝该线路并按 `side`/`1-side` 拆分长度，在拆分点接入故障，两端 `ModelType`/`Decoupled` 置 0。拆分读取线路 `Length`，支持普通数值及 MiraScript 表达式（模型参数/全局变量），按 `config_name=CONFIG_NAME` 指定方案求值，与暂态仿真保持一致。
- 该方法只能对当前模型调用一次：重复调用会叠加断路器、故障元件和线路拆分，无法自动撤销。原工况潮流求解必须先于故障设置完成。
- 保存时 `save_emt_hdf5` 的 `trans_id` 使用解析后的实际元件 key（`fault_result["transKey"]`）。

### 方案与量测配置

- 方案名在创建、运行、解析、保存各阶段保持一致：`SA_电磁暂态仿真`（emtps）、`SA_潮流计算`（power-flow）、`SA_参数方案`。先查后建，避免同名追加。
- 量测清单每行包含用途、RID、输出键和图名。分析入口接收整组登记表，按元件实例和唯一曲线名提取，不依赖图序。
- 可按模型接口定义添加标量和向量，所有原始输出随各自时间轴写入 HDF5 的 outputs。独立的参数筛选仍通过 `conditions` 和 `config_name` 配置，具体表达式规则见 toolbox_api.md。
- 各组按元件 key 与登记曲线名匹配。同一用途的所有 RID 共用从零开始、等间隔且覆盖结束时刻的时间轴，不同用途允许不同元件和采样率。共同参考的功角在全部已登记同步机之间两两比较，含跨 RID 机组对。登记项缺失曲线、曲线名重复或数值无效会报错。所有组均为空时，示例在提交暂态仿真前停止。
- `analyze_bus_voltage` 用 `rated_voltage_key` 逐母线解析额定值，`low_ratio`、`duration` 可按需覆盖。同步机转速量测须指定 `rated_frequency_key`。两类分析均使用本次仿真的 `config_name`。

- `run_power_flow(toolbox.project, ..., write_back=True, stage="pre_fault")` 使用已有配置执行一次，不识别电源/负荷，不做随机出力采样或设备 P/Q/S 校核。确认平台成功日志（当前为 Power flow case solved）且无错误日志后，先在副本执行 powerFlowModify，再更新传入模型的内存状态，保留模型对象身份。无明确成功证据为 incomplete，停止暂态流程。母线电压约束不混入收敛状态。
- 执行摘要不含结果表。执行成功后显式调用 `extract_power_flow_result(toolbox.pre_fault_pf_runner, toolbox.project)` 提取并校验母线、支路表，合并摘要后赋给 `toolbox.pf_result`。提取失败也必须停止；`pf_result` 始终保存故障前基准，供调用方读取故障前潮流简化表。

### 模型与结果归属

- `project` 用于故障前潮流写回及后续暂态故障设置；`post_pf_project` 在写回后、设置暂态故障前深拷贝，并直接删除原始故障支路。断路器的阶跃控制在潮流中不生效，不能用暂态断路器状态代替删除支路；线路拆分后再复制并只删原 key 也不正确。
- 三类计算分别保存在 `pre_fault_pf_runner`、`post_fault_pf_runner`、`emt_runner`。`run_project` 和 `run_power_flow` 均显式传入模型；暂态分析、默认绘图和全部输出归档读取 `emt_runner`。
- 前后潮流各自完成静态分析后立即保存到 `flow_result.h5`。故障后快照的 `baseline_bus_tables` 来自本次故障前母线表。基准潮流执行及简化表提取成功后，静态检查失败或待复核均可继续暂态分析。

## 批量 N-1 分析

以下情况走批量而不是逐个生成单次脚本：遍历全部传输元件做 N-1 扫描、用户给出元件清单依次校核、需要多组随机故障样本做统计。批量编排由库层 `n_1analysis.batch` 提供，应用脚本只做参数组装与调用，不要手写场景循环或复用工具箱实例。

### 场景构建（build_scenarios）

元件映射确认后，以这组分类 RID 初始化批量脚本的只读工具箱（`delete_edges=False` + `set_initial_conditions()`），用于构建以下三种场景清单。

| 模式 | 输入 | 场景来源 |
| --- | --- | --- |
| `random` | `count`（必填，≥1）、可选 `seed` | 每场景随机选故障元件；给 `seed` 时元件在构建期预采样，清单可审计且可复现 |
| `keys` | `trans_keys` 列表（必填） | 逐项遍历；元素为 key/label 字符串或 `{"trans_key": ..., "side": ...}` 覆盖字典 |
| `all` | 无 | 遍历 `get_transmission_keys()` 返回的全部交流线路与变压器 |

故障参数合并顺序：逐项覆盖 > `defaults`（全列表共用）> 模式默认。keys/all 模式未指定时全列表共用 `side=0`、`fault_start_time=3.0`、`cut_time=3.1`、`fault_type=7`；random 模式留空项在每场景运行时随机回退并打印告知。用户对某些元件有特殊故障要求时，把覆盖字典与 key 列表一同构建迭代项传入，不要为个别元件单独跑单次脚本混用结果。

### 执行与隔离（run_batch + 应用层场景函数）

未指定 `backend` 时：`https://cloudpss.net/` 使用 `sequential`，其他 API 地址使用 `ray`；也可显式指定。

- **场景函数**：批量脚本内置 `run_scenario(cloudpss_model, scenario, *, token, api_url, run_id, save_path, seed, **仿真参数)` 函数（与单次示例同形状，契约见批量 API），`run_batch` 通过 `scenario_runner` 参数调用它并用 `runner_kwargs` 透传仿真参数；换模型时按探查结果更新脚本开头的元件映射。
- **场景隔离不变量（最关键）**：每个场景都必须在全新 `N1AnalysisToolbox` 实例上执行——`set_n_1_ground_fault()` 对单次模型拉取只能调用一次且不可撤销，运行目录也按实例记忆。场景函数在内部新建实例并重新拉取模型，天然满足隔离；应用层绝不能把一个实例传给多个场景，也不能把探查实例复用于执行。
- 后端：`ray` 需安装 `n_1analysis[batch]`；未安装或初始化失败时回退 `sequential`。`max_workers` 默认 6。
- 错误隔离：单场景失败默认记录为 failed 记录后继续（含 error/error_type 和用时），批末汇总；`stop_on_error=True` 时先保存部分汇总再抛错终止。
- 潮流基态一致性：每场景使用重新获取的原工况，不随机修改电源或负荷。
- 随机可复现：仅显式给 `seed` 时保证（random 模式元件预采样 + 每场景 seed+i）。

### 批量输出

每场景产物位于 `results/{project_key}/runs/{batch_id}__{scenario_id}/`。批次目录 `results/{project_key}/batches/{batch_id}/` 包含 `batch_result.json`、`batch_summary.csv` 和场景清单 `scenarios.json`。解读执行状态与通过数时，见[批量汇总](references/result_analysis.md#批量汇总)。

## 运行与日志跟踪

正式脚本运行时间较长（标准参数下模拟 30 s、步长 5e-5 s，实际耗时取决于平台），必须以后台任务运行并把输出实时写入日志文件：

- 完整案例在 `main()` 开头对 stdout/stderr 启用行缓冲（`reconfigure(line_buffering=True)`），生成脚本必须保留。输出重定向到文件时 Python 默认按块缓冲，不做此设置日志会长时间不落盘；等效做法是用 `<虚拟环境解释器> -u` 启动。
- 标准启动模式：

  ```bash
  cd <工作区> && nohup <虚拟环境解释器> <脚本>.py --cloudpss-model <模型路径> \
    [--trans-key <元件key> --side <0|1|小数> --fault-type <0-7>] \
    > n1_<元件key或auto>.log 2>&1 & echo "PID=$!"
  ```

- 启动后等待约 20 秒并查看日志开头（`sleep 20; head -40 <日志>`）：缺 Token、模型路径格式错误、故障元件未找到等立即失败都会在前几行暴露。跟踪进度用 `tail -f`，进度行约每 10 秒输出一次。
- 正常结束以日志末尾出现"=== N-1 分析流程完成 ==="标记为准，随后核对日志中的暂态检查结果和文件路径；需要中止时 `kill <PID>`。
- 批量脚本同样后台运行，场景进度行带 `[batch {batch_id}] (i/n)` 与 `[N-1][{scenario_id}]` 前缀；正常结束以"=== N-1 批量分析流程完成 ==="标记为准，随后从 `batches/{batch_id}/batch_result.json` 读取汇总。批量耗时 ≈ 场景数 × 单场景耗时（顺序后端），估算后再启动。

## 输出、安全与验证

最终回复应结合探查记录与本次实际产物，交代以下内容。

1. 模型中识别到哪些电源类型及 RID，哪些属于本次机组分析范围。纯新能源或混合拓扑须说明当前版本对新能源电源自身的适用边界。
2. 分别给出故障前后静态结论，以及实际量到的母线、机组和执行的暂态判据。指出越限的元件和数据。仅取得曲线的项说明取得了什么，例如只有一台同步机提供功角时，说明已取得角度曲线，机间功角差至少需要两台机组。
3. 说明哪些项目跳过、涉及哪些 RID 及具体原因，例如同步机缺少功角输出、母线额定电压键无法确认。给出实际生成的文件路径。运行出错时说明阶段和错误。仅生成脚本的请求报告已配置的范围，待执行项不作运行结论。

场景的暂态 JSON 字段、HDF5 数据集和图按实际量测与分析归档，未量测项直接省略。批量 CSV 的暂态列取各场景实际记录项的并集。对缺项原因的解释保留在最终回复中。文件与字段见[本次运行的产物](references/result_analysis.md#本次运行的产物)。

- 不硬编码、打印或复制 Token，不读取 `.env` 内容。
- 模型探查只读；正式脚本会修改内存模型并提交远程仿真，不回写原云端工作区模型，但会产生计算成本。用户仅要求生成脚本时，完成探查后只做静态验证，不运行正式脚本。
- 不修改底层工具箱、远程模型库或 `src/n_1analysis`，除非用户明确要求。
- 不复制工具箱源码，不写入技能安装路径，不用 `sys.path` 指向技能目录绕过依赖。
- 普通任务不得导入 `references/result_analysis_algorithms.py`。用户要求修改分析算法时，读取其中代码并结合源码核对，按用户指定范围实施修改。
- 用户指定的故障目标有多个匹配实例时，列出候选 key 请用户选择。电源类型或量测接口未确认时，按“能力边界”继续执行并说明覆盖范围。

完成后用 `compile()` 和 `scripts/validate_n1_script.py` 静态检查；校验器规则与本文各节不变量一致，未通过先修复再重验。静态检查通过不保证指定模型、网络或远程服务一定可用。

例如部署约定使用 `DEPLOY_CLOUDPSS_TOKEN` 和 `DEPLOY_CLOUDPSS_API_URL` 时，校验命令为 `<虚拟环境解释器> scripts/validate_n1_script.py <脚本路径> --token-env DEPLOY_CLOUDPSS_TOKEN --api-url-env DEPLOY_CLOUDPSS_API_URL`；脚本仍按上文在运行时读取环境变量并回退默认连接配置。
