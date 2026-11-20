# N1AnalysisToolbox 应用层 API

本文根据当前项目 src/n_1analysis/n_1_analysis_toolbox.py 的公开方法整理。以下划线开头的方法是内部实现，不应从应用脚本调用。

导入：

    from n_1analysis import N1AnalysisToolbox

`N1AnalysisToolbox(*, bus_rids=(), line_rids=(), transformer_rids=())` 接收 workflow 确认的母线、交流线路和变压器定义。每个关键字可传一个 RID 字符串或 RID 列表、元组。省略时该类索引为空。随机故障、批量枚举与潮流空支路表校验共用配置的支路定义；量测 RID 和参数键由 workflow 分别传给登记与分析方法。

模型编辑方法先调用 `set_initial_conditions()` 获取编辑模型。`run_project`、`run_power_flow`、`remove_component`、`extract_power_flow_result` 显式接收模型，可用于独立副本。暂态分析使用 `emt_runner`，潮流提取必须显式传入 runner。

## 1. 初始化与模型

### set_config

更新 CloudPSS 连接、模型标识和图形连线处理方式。

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| token | str 或 None | None | CloudPSS Token；设置后同步调用 cloudpss.setToken |
| api_url | str 或 None | None | CloudPSS API 地址；设置后写入 CLOUDPSS_API_URL |
| username | str 或 None | None | 模型所属用户名 |
| model | str 或 None | None | 算例名称，只传项目 key，不含 model/username 前缀 |
| delete_edges | bool 或 None | None | 初始化时是否将图形边转换为命名引脚连接 |

返回：None，配置写入 toolbox.config。

异常：字符串为空或类型不对时 ValueError；delete_edges 不是 bool 时 TypeError。

### set_initial_conditions

无参数。读取模型，初始化母线、线路/变压器索引、label/通道索引，清空三个 runner、pf_result 和 post_pf_project。不识别电源和负荷，不读取 BusType、pf_*、Smva、freq。delete_edges=True 时将图形连线转换为命名引脚。返回 None；缺少连接配置时 RuntimeError。

### create_canvas

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| canvas | str | 必填 | 新画布 key |
| name | str | 必填 | 画布名称 |

返回：None。将画布加入当前模型并初始化自动布局。

异常：参数不是非空字符串时 ValueError。

### create_sa_canvas

无参数。确保 canvas_AutoSA_Fault（N-1 故障相关设置）和 canvas_AutoSA_ExtraOutput（N-1 分析所需输出通道）存在，并在故障画布中确保 model/CloudPSS/GND 元件存在。

返回：None。会编辑当前模型；需要先完成 set_initial_conditions。

## 2. 画布、元件与输出通道

### resolve_component_key

将用户提供的元件实例 key 或显示 label 统一解析为可用于模型操作的唯一 key。真实 key 优先；唯一 label 返回对应 key；重复 label 不替用户选择。

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| component_key | str | 必需 | 元件实例 key 或用户可见的 label |

返回：str，已确认存在且唯一的元件 key。

异常：输入不是非空字符串或 label 对应多个 key 时抛出 `ValueError`；重复 label 的异常消息会列出全部候选 key，请用户选择后重新传入。输入既不是有效 key 也不是已知 label 时抛出 `KeyError`；项目尚未初始化时抛出 `RuntimeError`。

### new_line_position

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| canvas | str | 必填 | 已初始化布局的画布 key |

返回：None。将自动布局游标移到下一行。画布未初始化时 ValueError。

### add_comp_in_canvas

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| definition | str | 必填 | 元件 RID |
| canvas | str | 必填 | 所在画布 key |
| args | dict | None | 元件参数 |
| pins | dict | None | 引脚映射 |
| label | str | None | 元件标签 |
| d_x | int | 10 | 添加后的额外横向间距 |
| max_x | float | None | 超过后自动换行的横坐标上限 |

返回：tuple[str, str]，为 CloudPSS 元件 id 和使用的 label。

副作用：向当前模型新增元件并推进布局。

### add_channel

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| pin_name | str | 必填 | 要量测的引脚名 |
| dim | int | 必填 | 通道维度，单值通常为 1 |
| channel_name | str | None | 通道显示名 |

返回：tuple[str, str]，为通道元件 id 和 label。相同 pin_name 会复用已有通道。

前置条件：create_sa_canvas 已初始化输出画布。

## 3. 计算方案与参数方案

### create_job

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| stype | str | emtps | 支持 emtp、emtps、power-flow、powerFlow |
| name | str | None | 方案名称；不填则使用模板名称 |
| args | dict | None | 对内置模板 args 的增量覆盖 |

返回：None。方法不做同名判重，重复调用会追加方案。

异常：不支持的 stype 时 ValueError；args 非 dict 时 TypeError。

### create_config

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| name | str | None | 参数方案名称 |
| args | dict | None | 参数配置增量覆盖 |
| pins | dict | None | 引脚配置增量覆盖 |

返回：None。方法不做同名判重。

### add_outputs

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| job_name | str | 必填 | 已创建的 EMTP/EMTPS 方案 |
| channels | dict | 必填 | 必须恰好包含 5 个键：图名、频率、图类型、图宽、通道 id 列表 |

返回：int，本组配置在 output_channels 中的零基索引。

异常：方案不存在、不是 EMTP/EMTPS 或 channels 键数不是 5 时 ValueError；channels 非 dict 时 TypeError。

## 4. 量测

### add_component_output_measures

根据元件定义 RID 和参数中的量测输出键添加量测，支持平台元件及用户自定义元件。

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| job_name | 必填 | 已存在且唯一的暂态计算方案 |
| comp_rid | 必填 | 待量测元件的完整定义 RID |
| measured_key | 必填 | 元件 args 中实际支持的量测输出接口键 |
| conditions / comp_list | None | 参数筛选条件或实例标识、显示名称清单；非 `label` 的 `Min`/`Max`/`Set` 先按 `config_name` 方案取得实际值，`Min`/`Max` 按数值比较，`Set` 按实际值与候选常量匹配 |
| dim | 1 | 输出维度，须为正整数且与接口一致；三相向量通常为 3 |
| curve_name | None | 量测通道名称前缀，默认 N1M |
| plot_name | None | 默认使用 measured_key |
| freq | 200 | 正有限采样频率，单位赫兹 |
| config_name | None | 元件筛选表达式使用的参数方案 |

返回整组登记表，包含 job_name、comp_rid、measured_key、dim、screenedComps、output_index 和 channels。每条通道包含 component_key、signal 和各维度的 trace_names。无匹配元件时 channels 和 screenedComps 为空，output_index 为 None。重复添加同组量测复用输出。添加失败时恢复原模型和通道配置。

参数筛选按元件参数的实际值匹配，同一条条件中的 `Min`/`Max`/`Set` 使用同一次求值结果。例如 `Un={"source":"$base"}` 且指定方案的 `base=220` 时，`{"arg":"Un","Min":215,"Set":[220]}` 匹配，`Set=["$base"]` 不匹配。`Set` 支持数字、文本和布尔实际值，候选项作为常量，不进行表达式求值。仅有 `Set` 时，参数表达式使用 `{"source": ...}` 字典，普通文本保留为文本，普通数字字符串转为数值；有 `Min`/`Max` 时继续支持裸字符串表达式。`label` 使用文本集合匹配和 `float` 数值比较语义。缺失或空参数、非有限数值按不匹配处理；表达式未定义引用、循环引用或语法错误抛出 `ValueError`，包含元件标识、参数名和原始值。求值不回写元件参数。

仿真前分别调用此方法配置量测，保留返回值。例如 `bus = toolbox.add_component_output_measures(job, "model/user/MyBus", "Vrms")`。仿真完成后调用 `toolbox.analyze_bus_voltage(bus, rated_voltage_key="Un", config_name=config_name)`。向量按实际接口传入 dim，各分量原始曲线可在 HDF5 的 outputs 中读取。

## 5. 故障与运行

### get_transmission_keys

无参数。返回全部传输元件 key 的拷贝，供批量场景构建与只读探查使用。

返回：dict，键为 `acline_keys`（交流线路 key 列表）和 `trans_keys`（变压器 key 列表），均为内部列表的拷贝。需要先 set_initial_conditions。

### generate_random_fault_params

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| seed | int 或 None | None | 随机种子；指定后使用独立随机源，不影响全局随机状态 |

从已初始化的 acline_keys 和 trans_keys 中随机选择候选；side 在 0/1 中随机，fault_start_time 固定 3.0，cut_time 为故障后 0.08~0.2 秒，fault_type 固定 7。

返回：dict，键为 transKey、side、fault_start_time、cut_time、fault_type。不修改模型；没有线路或变压器时 RuntimeError。

### normalize_cut_time

静态方法，无需创建实例或获取模型。输入 cut_time 为标量或一至两个数的列表，可选关键字 fault_start_time=None、end_time=None（均为仿真绝对时刻秒）。逐端检查有限、非负、下界和上界，列表保持首端（引脚 0）、末端（引脚 1）顺序，不排序。

返回 float 或 list[float]；标量与单元素列表返回 float，两元素列表返回新的两元素 float 列表。格式错误、负数、非有限时刻或越界时 ValueError。

### parse_cut_time

静态方法，无需初始化。输入 value 为 JSON 文本，如 `3.1` 或 `[3.1, 3.15]`；调用 normalize_cut_time 统一校验。

返回 float 或 list[float]。文本无法解析、值类型或时间非法时 ValueError。

### set_n_1_ground_fault

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| trans_key | str | 必填 | 线路或变压器的实例 key 或显示 label；label 重复时抛 ValueError 并列出候选 key |
| side | float | 0.0 | 0 首端、1 末端、(0,1) 中间位置 |
| fault_start_time | float | 4.0 | 故障开始时间，必须 >= 0 |
| cut_time | float 或 list[float] | 4.06 | 切除绝对时刻秒；标量同时切除，两元素列表按引脚 0、1 分别切除，不排序；单元素列表归一为标量 |
| fault_type_index | int | 7 | 0~7，7 为三相接地故障 |
| other_breaker_paras | dict | None | 覆盖断路器 Name、ctrlsignal、Init、Status |
| other_fault_paras | dict | None | 覆盖故障电阻 Init、chg、fct、I、V |
| config_name | str | None | 线路长度表达式求值所用的参数方案，须与实际仿真一致；缺省使用模型当前参数方案 |

返回：dict，包含 result、解析后的 transKey、side、fault_start_time、cut_time、fault_type。

副作用：修改线路引脚，新增断路器、阶跃信号和接地故障；重复调用会叠加模型修改。`side` 位于 (0,1) 时读取线路 `Length` 拆分线路，该参数支持普通数值及 MiraScript 表达式（模型参数/全局变量），按 `config_name` 方案求值；未指定时使用模型当前参数方案，调用方须确保与仿真一致。最早的故障开始时间记录在 toolbox.fault_start_time，供 analyze_bus_voltage 确定电压判据的故障前稳态窗口。

异常：side 越界、cut_time 格式错误、时刻非有限/负数/早于故障开始、线路 Length 无法解析为有限数值，或 trans_key 的 label 对应多个元件时 ValueError；trans_key 无法解析为元件时 KeyError。

### clone_project

参数 project: Model | None = None；默认复制 toolbox.project。返回 copy.deepcopy 得到的独立内存模型，包含 revision、diagram cells、jobs、configs、context；不保存云端。尚未获取模型且未显式提供时抛 RuntimeError。

### remove_component

参数 project: Model、key: str 必填，key 是实例标识。调用 project.removeComponent，返回 bool，元件已不存在时为 False。project 不能为空，key 必须为非空字符串，否则 ValueError。不保存云端；传入编辑模型时刷新 label、母线/线路/变压器与通道索引；传入副本时不修改编辑模型索引。

post_pf_project: Model | None 保存故障后潮流副本，初始化及重新获取算例时为 None。应用流程在故障前潮流写回之后、set_n_1_ground_fault 之前将 clone_project 的返回值赋给 post_pf_project，再在其中删除原始故障支路。clone_project 本身仍只返回副本，不隐式赋值。暂态故障设置可能拆分线路，因此不能在设置故障后才复制并只删除原 key。

### run_power_flow

必填 project: Model、flow_job_name: str、flow_config_name: str。关键字参数 write_back: bool = True，stage: str = "pre_fault"（可选 "post_fault"）。stage 决定保存 pre_fault_pf_runner 或 post_fault_pf_runner，与 write_back 独立；故障前通常写回，故障后通常不写回。

只负责执行、检查日志确认收敛及按需写回，不读取母线/支路表，不缓存 pf_result。返回 status（success/failed/incomplete/error）、stage（configuration/execution/solver/initialization/completed）、mode（baseline/post_fault）、convergence（confirmed/unconfirmed）、initialization（applied/not_applied）、device_limit_check=not_evaluated；提交后有 runner_id，求解日志附 warnings；失败附 message、error_type。

无错误日志且含 Power flow case solved 成功消息时确认收敛。write_back=True 时先在独立副本上 powerFlowModify，成功后更新传入模型的内存状态，保留对象身份；失败不提交部分写回。不保存云端，不替换 toolbox.project。success 表示求解及所请求的写回完成，数据表有效性由 extract_power_flow_result 单独检查，不包含设备或电压越限校核。

### extract_power_flow_result

必填 runner: Any、project: Model，必须与该次潮流计算对应。先确认 run_power_flow 返回 success，再调用本方法。返回 bus_result、acline_result；母线表与支路表的格式、单位、数值由提取方法校验，缺失或无效时抛 ValueError。依据传入模型的剩余线路与变压器确认是否允许无支路表，不读取编辑模型索引。

不执行计算、不写回、不更新缓存。故障前调用方应显式将执行摘要与本方法返回值合并后赋给 toolbox.pf_result，便于调用方读取故障前简化结果；故障后结果放在独立变量中，避免覆盖基准。

### run_project

必填 project、job_name、config_name；show_logs=False、api_url=None、websocket_error_time=None。关键字 power_flow_stage="pre_fault"（可选 "post_fault"），潮流用于选择 runner 属性，暂态按方案类型自动保存 emt_runner。只使用传入模型查询方案和执行，保留 toolbox.project。

返回任务 ID 表示等待流程结束，不能单凭它确认潮流收敛；潮流还须检查 run_power_flow 的日志判定及提取结果。status==-1 时，潮流直接返回 -1；暂态仅在设置 websocket_error_time 且第一条曲线缺失或早于 end_time-websocket_error_time 时重新提交，否则同样返回 -1。该容差只控制重试，不把失败状态转为成功。启动异常最多尝试 5 次，与上述递归重新提交次数分开；递归重试当前没有单独次数上限。每 10 秒检查状态；暂态输出仿真时间进度，曲线时间四舍五入到两位小数达到 end_time 时也会返回 ID。参数非法时抛 ValueError 或 TypeError，连续启动失败时抛 RuntimeError。重试保留传入模型和结果归属。

三个属性 pre_fault_pf_runner、post_fault_pf_runner、emt_runner 独立；重新执行仅替换该类别的 runner，启动前清除对应旧 runner，避免启动失败后误读旧结果。暂态分析按量测登记中的计算方案名，从当前模型读取 end_time 校验曲线覆盖范围。

### get_runner_logs

参数 runner: Any = None。显式传入故障前/后潮流 runner 时读取该次潮流日志；省略时读取 emt_runner。没有运行器时返回空列表，返回 list[dict[str, Any]]。优先使用消息历史以避免消费日志游标。

## 6. 结果、判据与文件

### plot_result

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| result | Any 或 str | None | 结果对象或 runner/result id；None 使用 emt_runner.result |
| k | int | None | 结果图索引，None 等于 0 |
| html_path | str/PathLike | None | Plotly HTML 保存路径 |
| show | bool | True | 是否显示图形 |
| timestamp | str | None | 输出时间戳 |

返回：Plotly Figure 或 Matplotlib Axes；保存后路径写入 toolbox.last_plot_html_path。

### analyze_bus_voltage

`analyze_bus_voltage(measures, rated_voltage_key, *, config_name, timestamp=None, show_plots=True, save_path=None, run_id=None, low_ratio=0.7, duration=1.0)` 接收 `add_component_output_measures` 的一张登记表或同用途的登记表列表。`rated_voltage_key` 可传共用键或 `{RID: 额定电压键}`。按登记顺序合并所有非空组，读取标量电压有效值（kV），从 `toolbox.project` 逐母线解析额定电压，`config_name` 传入本次 `run_project` 使用的参数方案名。示例 workflow 的额定电压键为 `VBase`，其他母线按其接口填写。MiraScript 表达式可引用元件参数、模型参数及全局变量。所有登记均为空、缺少已登记 RID 的额定键映射、无效基值、重复实例或曲线及时间轴不一致均报错。

返回 voltage_ok、analysis_scope、monitored_components、criterion、rated_voltage_kv、violations、series、plots、html_files 及运行标识。series 按图名保存（数据矩阵、时间轴、元件 key 列表）。violations 含母线、低电压起止时间、持续时长、最低电压及阈值。

### analyze_synchronous_generator

`analyze_synchronous_generator(power_measures=None, angle_measures=None, speed_measures=None, *, config_name, rated_frequency_key=None, timestamp=None, show_plots=True, save_path=None, run_id=None)`。正式脚本按关键字传入 `angle_measures` 和 `speed_measures`。首个参数 `power_measures` 仅兼容旧调用，传入非空登记时发出弃用提示并忽略。功角和转速登记须来自同一计算方案，`config_name` 传入本次 `run_project` 使用的参数方案名。每个用途接收一张登记表或多张登记表的列表，跳过空登记；全部为空返回 `{}`。同用途各 RID 的曲线须使用相同时间轴，实例或曲线重复时报错。不同用途可分别采样。所有已登记机组共同参与功角比较，包括不同 RID 的机组对。共同参考的转子角（rad）按同一时刻两机角差解卷绕，绝对值超过 360° 判失败。只登记一台机组时 power_angle_ok 为 None。超限时记录各机组对、最大绝对角差及对应时刻。传入非空转速量测时须指定 `rated_frequency_key`（共用键或 `{RID: 额定频率键}`）。缺少已登记 RID 的键映射时报错。标幺转速乘以该键对应的额定频率（Hz，参数值缺失或为空时取 50 Hz）。各登记机组额定频率须一致，额定参数非法或不一致时抛出 ValueError。任一样本严格超出额定值 ±2% 即 frequency_ok 为假，记录各越限机组首次越限的时间和频率。结果包含实际量测项的判据、违规证据、series、plots、html_files 和运行标识。

### check_voltage

静态方法。bus_voltage_data 为二维非空有限非负数组；关键字 sample_interval=0.005 秒、fault_start_time=None、rated_voltage=None、low_ratio=0.7、duration=1.0。给定 rated_voltage（与电压矩阵等长、同单位）时以额定电压为基准，这是程序流程使用的方式；未给定时回退为故障前 1 秒（无故障时起始第 1 秒）中位数基准。低于基准 low_ratio 倍的连续样本累计达到 duration 秒返回 False，否则 True。保留每样本一个采样周期的算法约定，不检测上限。空/非有限数据、故障前中位数接近零、基准窗口覆盖不足、rated_voltage 形状或取值非法、low_ratio 不在 (0,1) 或 duration 不大于 0 时抛 ValueError。

### read_cut_times_hdf5

`read_cut_times_hdf5(source)` 接受文件路径或已打开的 `h5py.File`，返回 `(首端时刻, 末端时刻)`，单位为秒，顺序对应引脚 0、1。数据缺失、格式非法、负数或非有限时刻会抛出 `ValueError`。

### save_power_flow_hdf5

必填 `snapshot: dict[str, Any] | None`、`analysis: dict[str, Any]`、`execution: dict[str, Any]`。关键字必填 `stage: str`（pre_fault/post_fault）、`job_name: str`、`config_name: str`；可选 timestamp=None、save_path=None、run_id=None。

每次静态分析完成后立即写入 `data/flow_result.h5`，不依赖暂态。阶段分组 pre_fault/post_fault 各自独立；重存单阶段不覆盖另一阶段。每组包含 context、execution、analysis、bus_tables、branch_tables、logs，指定时另含 shunt_convention。嵌套内容均为标量 UTF-8 JSON 数据集，encoding=json；原始表所有列、HTML、单位均保留。

snapshot=None 表示没有 runner，只保存来源、执行摘要和待复核报告，分组属性 has_result=False，不创建虚假的空结果。正常分组 has_result=True。context 补充/核对方案名称；execution 不重复保存简化表。故障前基准表保存在 pre_fault 分组。

返回 flow_url、stage、run_id、run_dir。非法 stage、空方案名称、快照方案不匹配或目标文件格式不兼容时抛出 ValueError。

### save_emt_hdf5

传入实际故障五元组 trans_id、side、fault_start_time、cut_time、fault_type_index，关键字 job_name、config_name 和 analysis_results（本次专用分析返回值的列表）。可选 simulation、timestamp、save_path、run_id。返回 emt_url、run_id、run_dir。

暂态 HDF5 包含 initial_state、cut_times、outputs、context、analysis、logs；有电压分析时另存 bus_voltage_data、time、component_keys、rated_voltage。同步机按实际量测写入 power_angle_data（rad）和 frequency_data（Hz），各有同前缀的 _time 和 _component_keys。检查在同一次暂态运行中执行。

### save_analysis_result

必填 runner_id、cloudpss_model、fault、simulation、power_flow、artifacts；可选 timestamp=None、save_path=None、run_id=None。还须传入关键字 analysis_results（与暂态归档相同的报告列表），simulation 必须含 job_name、config_name，否则 ValueError。

power_flow 按 pre_fault/post_fault 组织，每阶段含 context、analysis、execution；artifacts 含 flow_url、emt_url 和可选 plots。只投影结论，不将输入字典整体写出。

返回与 `analysis_result.json` 完全一致：schema_version、run_id、model，以及两个业务块 transient_analysis、static_analysis。transient_analysis 含 job_name、config_name、result_id、fault（仅五元组）、status、checks（按量测包含 bus_voltage、angle、frequency）、data_file、plots。static_analysis 含 data_file 和 pre_fault/post_fault，每阶段含 job_name、config_name、result_id、status、checks。

每个检查通过时仅输出 status=passed。静态检查的失败、待复核、未评估或告警项输出 message 及相关证据：电压给 limits_pu、violations（母线及 vm_pu 等）、invalid；功率平衡给残差、容差和 P/Q 是否通过；孤岛/失负荷给缺失母线、归零负荷及隔离日志；损耗给负损耗支路数值或告警；数据不足时附 reason 或 data_issues。暂态 bus_voltage 不通过时给 criterion 和低电压 violations。暂态 angle 或 frequency 失败时给出阈值、元件和 violations。暂态状态按失败优先、至少一项通过、全部未评估的顺序分别取 failed、passed、not_evaluated。

文件索引使用相对场景目录的路径。单场景保留静态和暂态各自的结论，批次索引的 overall_pass 汇总暂态布尔判据。场景脚本将摘要路径放入 saved_files.analysis_json。

## 7. 完整潮流数据与静态分析

两个提取方法读取指定潮流 runner 的完整结果，快照提取还校验本工具箱的提交记录。analyze_snapshot 使用快照中的完整表和日志，extract_power_flow_result 另提供故障前潮流的简化表。

### extract_power_flow_tables

参数 `runner: Any` 必填。返回独立副本：`bus_tables`、`branch_tables`、`logs`，保留完整列、HTML 标识和单位；同 key 的表取最后一次返回的内容，不同 key 的独立表全部保留，不消费日志游标。
没有可读取的 runner.result 时抛 ValueError；缺表及字段问题留给后续分析判断。不执行潮流、不写回、不缓存。

### extract_power_flow_snapshot

必填 `runner: Any`、`project: Model`、`flow_job_name: str`、`flow_config_name: str`。

| 关键字参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| scenario | str | baseline | baseline、current_model 或 post_contingency |
| outages | list[str] 或 None | None | 退出支路实例 key；故障后必须非空，基准/当前场景不允许退出支路 |
| shunt_convention | str 或 None | None | positive_consumption、positive_injection；省略时由分析推断 |

只读取本实例 run_project/run_power_flow 的当前潮流提交记录和对应结果，校验 runner 身份、project 对象及方案名称；不查询拓扑或元件定义，不重新执行潮流。
返回独立字典：`schema_version`、`context`、`bus_tables`、`branch_tables`、`logs`，指定时另含 `shunt_convention`。
context 包含 model_rid、model_name、saved_revision_hash、simulation_revision_hash、job_id、job_name、config_name、job、config、created_at、scenario、outages、contingency_order。
来源使用提交时记录，不受后续写回、编辑或 runner.args 修改影响；SDK 未提供实际任务参数时保留提交方案信息，simulation_revision_hash 可为 None。
没有本实例当前任务记录、模型或方案不匹配、场景或退出支路非法、并联约定非法时抛 ValueError。
故障后比较的基准表由调用方放入 `snapshot["baseline_bus_tables"]`，或在 analyze_snapshot 时传 baseline_snapshot。

### prepare_analysis_data

必填 `snapshot: dict[str, Any]`；关键字 `baseline_snapshot: dict[str, Any] | None = None`。
只按列名解析完整母线/支路表、场景和日志，不读取模型或元件 RID。基准优先取显式 baseline_snapshot.bus_tables，否则取 snapshot.baseline_bus_tables。
返回 context、known_rows（按母线 key 索引）、branch_rows、logs、issues、bus_issues、branch_issues、baseline_available、baseline_rows、baseline_issues、baseline_logs。
缺失、重复或无效数据记入 issues，不以零补齐。显式基准快照还解析其日志；内嵌基准表复用已完成的基准结果。

### analyze_islands

必填 `data: dict[str, Any]`（prepare_analysis_data 的结果）；关键字 `zero_power_tolerance: float = 1e-6`，分别作为 MW/Mvar 的绝对判零容差。
返回二元组 `(report, issues)`。不返回失供母线排除集合，不重建电气岛或计算失供量。

故障后同时满足两个条件时（日志有隔离、忽略或未连接提示，且相对基准有母线缺失或原有非零母线汇总负荷的 P、Q 均归零），status=failed，message 为“疑似存在孤岛或失负荷。”。
没有明显异常时 status=passed，message 为“未发现明显孤岛或失负荷情况”。单侧证据、故障后缺基准、未确认求解成功或数据无效时为 needs_review。
基准/当前场景没有基准表时仅筛查日志，comparison_performed=False，不声称完成前后比较。

report 含 status、message、basis、load_data_scope=bus_aggregated_load、zero_power_tolerance、comparison_performed、missing_bus_keys、zeroed_load_bus_keys、zeroed_loads、log_diagnostics；数据问题附 reason。
zeroed_loads 记录 bus、pre_p_mw、pre_q_mvar、post_p_mw、post_q_mvar。日志诊断含 isolation_messages、errors、warnings、isolated_object_keys、is_solved。
负荷使用母线 Pload/Qload 汇总，不能定位某个负荷元件或识别汇总掩盖的局部失负荷。非法容差抛 ValueError。

### analyze_voltage

参数 `data: dict[str, Any]` 必填。检查全部已有母线的 Vm/pu，静态合格闭区间为 STATIC_VOLTAGE_LIMITS；不根据疑似失负荷跳过母线。
返回 status、limits_pu、checked、violations、invalid、values。越限时 failed；无有效表、数值无效或表结构有问题且无明确越限时 needs_review。values 记录 bus、vm_pu、margin_pu；violations 另含 direction、violation_amount_pu。

### analyze_power_balance

必填 `bus_tables: list[dict[str, Any]]`、`branch_tables: list[dict[str, Any]]`（完整原始表）。关键字 `abs_tolerance: float = 0.5`（MW/Mvar）、`relative_tolerance: float = 0.001`、`shunt_convention: str | None = None`。
返回 `(report, issues)`，仅汇总全模型，不划分区域。

P/Q 残差 = 发电 − 负荷 ± 并联功率 − 支路两端流入功率之和；容差取绝对容差和相对容差乘全模型规模的较大值。
并联正值为消耗时减去，为注入时加上；未指定且存在非零并联功率时，用母线残差核实符号，不能唯一确认则 not_evaluated。
report 含 status、scope=whole_model、bus_count、branch_count、abs_tolerance、relative_tolerance、tolerance_basis、shunt_convention、shunt_convention_basis。
有效时另含 generation_p_mw、generation_q_mvar、load_p_mw、load_q_mvar、shunt_p_mw、shunt_q_mvar、branch_net_p_mw、branch_net_q_mvar、delta_p_mw、delta_q_mvar、tolerance_p_mw、tolerance_q_mvar、p_ok、q_ok、loss_rate；数据问题附 reason。
有功或无功不平衡时 failed；数据不足时 not_evaluated。空支路列表按无支路计算，不能证明平台没有遗漏结果。非法容差或并联约定抛 ValueError。

### analyze_losses

必填 `usable_branches: list[dict[str, Any]]`（按规范化列名解析并校验端点和功率的支路行）、`balance: dict[str, Any]`（全模型平衡报告）。关键字 `loss_rate_warning: float = 0.05`、`negative_loss_tolerance: float = 1e-6`。
返回 `(report, issues)`，含 status、warnings、negative_branches、loss_rate、warning_threshold、branches、aggregation_complete；汇总完整时另含 p_loss_mw、q_net_consumption_mvar。
Pij+Pji 为有功损耗，Qij+Qji 为净无功消耗（可为负），并核对可选 Ploss/Qloss 列。负有功损耗导致 failed；字段不一致为 needs_review；汇总不完整为 not_evaluated；损耗率超过经验阈值仅 warning，不作为功率平衡失败。
单独调用时由调用方保证输入行和阈值有效；analyze_snapshot 统一完成校验。

### analyze_convergence

参数 `logs: dict[str, Any]` 必填，使用 prepare_analysis_data 返回的日志诊断。
返回 status、solved、basis、errors、warnings；有 Power flow case solved 标志且无错误时 passed，否则 needs_review。

### analyze_snapshot

必填 `snapshot: dict[str, Any]`。关键字：`baseline_snapshot: dict[str, Any] | None = None`、`zero_power_tolerance: float = 1e-6`、`abs_tolerance: float = 0.5`、`relative_tolerance: float = 0.001`、`loss_rate_warning: float = 0.05`、`negative_loss_tolerance: float = 1e-6`。
组织数据、收敛检查、疑似孤岛/失负荷、电压、全模型功率平衡和损耗检查；不改输入、不访问 CloudPSS。
故障后可传 baseline_snapshot，或使用已内嵌 baseline_bus_tables 的快照。
返回 schema_version、context、analysis_scope、conclusion_scope、status、executed_checks_pass、not_evaluated、data_check、convergence_check、voltage_check、island_check、balance_check、loss_check。
明确失败优先；没有失败但数据不足或存在未评估检查时 needs_review；其余为 passed（可含损耗 warning）。以上三种状态的 executed_checks_pass 分别为 False、None、True。
not_evaluated 列出 line_overload、transformer_overload、generator_pq_limits、dynamic_stability、exact_island_topology、lost_load_quantification。
无效阈值或并联约定抛 ValueError。本报告对应当前潮流阶段的静态结论。
