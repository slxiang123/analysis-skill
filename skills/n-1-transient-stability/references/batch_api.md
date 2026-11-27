# 批量 N-1 分析 API

批量 API 构建场景、调用应用层的 `scenario_runner` 并归档汇总。单场景编排见 `demo_n1.run_scenario` 和 Skill 示例。

    from n_1analysis.batch import ScenarioSpec, build_scenarios, run_batch, save_batch_result

## ScenarioSpec

单个 N-1 场景的故障设定（frozen dataclass），也是场景函数的输入契约。

| 字段 | 类型 | 说明 |
|---|---|---|
| scenario_id | str | 必填，`build_scenarios` 从 `s0000` 编号 |
| label | str | 必填，元件 key、label 或 `random-N` |
| trans_key | str 或 None | 必填，传元件 key、label 或 `None` |
| side | float 或 None | 故障位置，默认 `None` |
| fault_start_time | float 或 None | 故障开始时刻（秒），默认 `None` |
| cut_time | float、list[float] 或 None | 切除绝对时刻（秒），默认 `None`。标量同时切除，双值列表按引脚 0、1 排列 |
| fault_type | int 或 None | 故障类型 0–7，默认 `None` |

案例的 `run_scenario()` 在运行时补齐值为 `None` 的故障字段。

### build_scenarios

按指定模式构建场景清单，只读探查、不修改模型。

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| mode | Literal["random", "keys", "all"] | 必填 | 随机采样、遍历指定清单或遍历索引中的全部线路和变压器 |
| toolbox | N1AnalysisToolbox | 必填（关键字） | 按 workflow 的 line_rids、transformer_rids 构造并完成 set_initial_conditions() 的只读探查实例（delete_edges=False），仅用于元件索引与 label 解析，不得复用于执行 |
| count | int 或 None | None | random 模式必填，>= 1 |
| trans_keys | Sequence[str 或 Mapping] 或 None | None | `keys` 模式必填。元素为 key、label 或覆盖映射，映射须含非空 `trans_key`，可选 `side`、`fault_start_time`、`cut_time`、`fault_type` |
| defaults | Mapping 或 None | None | 全批共用字段，支持 `side`、`fault_start_time`、`cut_time`、`fault_type` |
| seed | int 或 None | None | random 模式给定时预采样故障元件（独立随机源，可能重复），保证运行前可审计元件清单 |

按逐项覆盖、`defaults`、模式默认的顺序取首个非 `None` 值。`keys`/`all` 默认 `side=0.0`、`fault_start_time=3.0`、`cut_time=3.1`、`fault_type=7`。`random` 的未设故障字段由场景函数补齐。覆盖开始时刻时，须确保切除时刻与之匹配，合并过程按字段取值。

返回：list[ScenarioSpec]，按顺序编号。defaults 与逐项覆盖均接受 cut_time 列表；列表不排序，每端均检查有限、非负且不早于已知故障开始时刻，仿真结束上界由场景运行函数校验。

异常：模式参数缺失/非法、覆盖字段未知或越界时 ValueError；元素类型错误时 TypeError；模型没有交流线路或变压器时 RuntimeError（random/all）；key/label 无法解析时沿用 resolve_component_key 的 ValueError/KeyError。

### run_batch

批量调用场景函数并归档汇总。场景执行失败默认记录后继续。

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| cloudpss_model | str | 必填 | model/{username}/{project_key} |
| scenarios | Sequence[ScenarioSpec] | 必填 | 非空且 `scenario_id` 唯一 |
| scenario_runner | Callable | 必填（关键字） | 应用层单场景函数，契约见下 |
| token | str 或 None | None | 透传给每个场景。案例在值为 `None` 时读取连接环境变量 |
| api_url | str 或 None | None | 透传给每个场景 |
| runner_kwargs | Mapping 或 None | None | 透传给场景函数的额外参数，禁止使用 `cloudpss_model`、`scenario`、`token`、`api_url`、`run_id`、`save_path`、`seed` |
| backend | Literal["sequential", "ray"] 或 None | None | 省略时依次取 `api_url`、`CLOUDPSS_API_URL`、公网默认地址。公网使用 `sequential`，其他地址使用 `ray` |
| max_workers | int | 6 | 须至少为 1。新建本地 Ray 实例时作为 `ray.init(num_cpus=...)` 的参数 |
| stop_on_error | bool | False | 为 `True` 时，顺序后端在首个执行失败后归档并抛出 `RuntimeError`。Ray 后端等待全部已提交任务返回，有执行失败时归档并抛出 |
| batch_id | str 或 None | None | 批次标识；缺省 {时间戳}_{8位uuid}，只能含字母/数字/下划线/连字符/点 |
| save_path | str/PathLike 或 None | None | 本地结果根目录；应用脚本应显式解析，skill 示例默认使用脚本同级 `results/` |
| seed | int 或 None | None | 第 `i` 个场景使用 `seed + i`，索引从 0 开始 |

**场景函数契约**

- 调用形式为 `scenario_runner(cloudpss_model, scenario, *, token, api_url, run_id, save_path, seed, **runner_kwargs)`。每个场景创建独立工具箱，归档时沿用传入的 `run_id` 和 `save_path`。完整编排见 Skill 示例。
- 返回字典中的 `stability_result` 至少含 `voltage_ok`、`frequency_ok`、`power_angle_ok` 之一。已提供的判据值须为 `True`、`False` 或 `None`。缺少全部判据或值类型非法时，场景记为执行失败。
- 汇总还读取 `fault_params`、`static_analysis`、`saved_files.analysis_json`、`run_id`、`run_dir` 和 `runner_id`。静态报告按 `pre_fault` 和 `post_fault` 提取阶段与分项状态。中途失败时保留当前场景通过 `save_power_flow_hdf5()` 归档的静态状态。

**返回与计数**

- 顶层含 `schema_version`、`batch_id`、`created_at`、`project`（`model`、`project_key`）、`config`、`scenarios`、`summary`、`elapsed_seconds` 和 `artifacts`。`config` 含 `backend`、`max_workers`、`stop_on_error`、`seed`、`scenario_count`、`runner_kwargs`，其中 `backend` 记录实际后端。`artifacts` 在写完 `batch_result.json` 后加入返回值。
- 每场景含 `scenario_id`、`label`、`status`、`fault_params`、`runner_id`、`run_id`、`run_dir`、`analysis_json`、`stability`、`static_analysis`、`overall_pass`、`elapsed_seconds`、`error` 和 `error_type`。
- `summary.total` 为计划场景数，`succeeded` 和 `failed` 为执行状态计数。执行成功时，`overall_pass` 对非空暂态判据取逻辑与，分别计入 `passed` 或 `failed_stability`。已返回的判据均为 `None` 时，`overall_pass=null`，计入 `not_evaluated`。执行失败时，`stability` 和 `overall_pass` 均为 `null`。

场景清单为空、编号重复、保留参数冲突或后端参数非法时抛出 `ValueError`。`scenario_runner` 不可调用时抛出 `TypeError`。Ray 缺失或初始化抛出 `OSError`、`RuntimeError` 时回退顺序执行。

### save_batch_result

由 `run_batch()` 调用，写入 `{save_path}/{project_key}/batches/{batch_id}/`。

`batch_summary.csv` 的暂态列取该批各场景 `stability` 键的并集，按 `voltage_ok`、`frequency_ok`、`power_angle_ok` 排列。某项在整批都未记录时省略该列。单个场景缺项或已量测但判据值为 `None` 时，该单元格为空；`False` 照常写出。全部场景均无暂态记录时，CSV 仍保留场景、运行状态和错误等基本列。

静态列固定分为 `pre_fault_*` 和 `post_fault_*`。每组含 `status`（阶段结论）、`convergence`、`voltage`、`island_or_load_loss`、`power_balance`、`losses`。CSV 直接使用本次批次记录中的 `static_analysis`。场景中途失败时，批次记录保留本次调用已归档的阶段；尚无报告的阶段留空，已有报告中未评估的检查记为 `not_evaluated`。

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| batch_result | dict | 必填 | run_batch 组装的汇总字典 |
| scenario_specs | Sequence[ScenarioSpec] 或 None | None（关键字） | 提供时按输入顺序写入 `scenarios.json`。按 `scenario_id` 回填有值的实际故障字段，其余沿用计划值 |
| save_path | str/PathLike 或 None | None（关键字） | 本地结果根目录；由应用脚本解析后传入 |

返回：dict，包含 `batch_dir`、`batch_json`、`batch_csv`，提供 scenario_specs 时另含 `scenarios_json`。

## 批量输出布局

完整场景的 `analysis_result.json` 包含 `transient_analysis` 和 `static_analysis`。场景异常退出时，已归档的潮流阶段可从 `data/flow_result.h5` 读取。批次目录保存各场景的执行状态和判据摘要。

    {save_path}/{project_key}/runs/{batch_id}__{scenario_id}/
    ├── analysis_result.json
    ├── data/flow_result.h5
    ├── data/emt_result.h5
    └── plots/*.html
    {save_path}/{project_key}/batches/{batch_id}/
    ├── batch_result.json      # 全量汇总
    ├── batch_summary.csv      # 平面表格（utf-8-sig，含 error_type/error 列）
    └── scenarios.json         # 场景清单，优先写实际故障参数

调用方脚本在 `run_batch()` 正常返回后打印 `=== N-1 批量分析流程完成 ===`。
