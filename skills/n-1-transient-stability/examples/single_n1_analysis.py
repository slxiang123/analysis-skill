"""当前项目 N1AnalysisToolbox 的单次 N-1 编排示例。

故障前后潮流静态检查及暂态母线与同步发电机分析封装为 ``run_scenario()`` 函数，
``main()`` 负责参数组装与调用；批量脚本复用同一函数形状并交给
``n_1analysis.batch.run_batch``。导入不会拉取模型或提交仿真。
业务参数由 main() 显式提供或命令行传入，Token/API 地址仍从环境读取。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Annotated, Any
from pydantic import Field

from n_1analysis import N1AnalysisToolbox
from n_1analysis.batch import ScenarioSpec

TRANSIENT_JOB_NAME = "SA_电磁暂态仿真"
POWER_FLOW_JOB_NAME = "SA_潮流计算"
CONFIG_NAME = "SA_参数方案"

# 此 workflow 使用的元件定义和量测接口，按目标模型修改。
STANDARD_BUS_RID = "model/CloudPSS/_newBus_3p"
STANDARD_BUS_VOLTAGE_KEY = "Vrms"
STANDARD_BUS_RATED_VOLTAGE_KEY = "VBase"
SYNCHRONOUS_GENERATOR_RID = "model/CloudPSS/SyncGeneratorRouter"
GENERATOR_ANGLE_KEY = "theta_o"
GENERATOR_SPEED_KEY = "wr_o"
GENERATOR_FREQUENCY_KEY = "freq"

TRANSMISSION_LINE_RID = "model/CloudPSS/TransmissionLine"
TRANSFORMER_3P2W_RID = "model/CloudPSS/_newTransformer_3p2w"
TRANSFORMER_3P3W_RID = "model/CloudPSS/_newTransformer_3p3w"
TRANSFORMER_RIDS = (TRANSFORMER_3P2W_RID, TRANSFORMER_3P3W_RID)

# 每个 (RID, 用途) 配置一行。不同 RID 可以使用不同的输出键和额定参数键。
BUS_RATED_VOLTAGE_KEYS = {STANDARD_BUS_RID: STANDARD_BUS_RATED_VOLTAGE_KEY}
GENERATOR_FREQUENCY_KEYS = {SYNCHRONOUS_GENERATOR_RID: GENERATOR_FREQUENCY_KEY}
MEASUREMENTS = (
    ("bus", STANDARD_BUS_RID, STANDARD_BUS_VOLTAGE_KEY, "BusVoltage"),
    ("angle", SYNCHRONOUS_GENERATOR_RID, GENERATOR_ANGLE_KEY, "GeneratorAngle"),
    ("speed", SYNCHRONOUS_GENERATOR_RID, GENERATOR_SPEED_KEY, "GeneratorSpeed"),
)


def _resolve_save_path(
    configured: str | os.PathLike[str] | None = None,
) -> Path:
    """解析本示例的结果目录，默认使用脚本同级的 results。"""
    value = configured or os.getenv("N1_SAVE_PATH")
    path = Path(value).expanduser() if value else Path("results")
    if not path.is_absolute():
        path = Path(__file__).resolve().parent / path
    return path.resolve()


def _validate_inputs(
    cloudpss_model: str,
    end_time: float,
    step_time: float,
    sample_freq: int,
    n_cpu: int,
) -> tuple[str, str]:
    """校验模型路径与运行参数，返回拆分后的用户名和项目 key。"""
    if not cloudpss_model:
        raise ValueError("cloudpss_model 不能为空")
    parts = cloudpss_model.strip("/").split("/")
    if len(parts) != 3 or parts[0] != "model":
        raise ValueError("cloudpss_model 必须使用 model/用户名/模型标识 格式")
    if end_time <= 0 or step_time <= 0 or sample_freq <= 0 or n_cpu <= 0:
        raise ValueError("end_time、step_time、sample_freq 和 n_cpu 必须大于 0")
    _, username, project_key = parts
    return username, project_key


def _validate_fault_params(fault_params: dict[str, Any], end_time: float) -> None:
    """校验合并随机回退后的故障参数区间。"""
    if not 0 <= float(fault_params["side"]) <= 1:
        raise ValueError("side 必须在 0 到 1 之间")
    if float(fault_params["fault_start_time"]) < 0:
        raise ValueError("fault_start_time 不能小于 0")
    fault_params["cut_time"] = N1AnalysisToolbox.normalize_cut_time(
        fault_params["cut_time"],
        fault_start_time=float(fault_params["fault_start_time"]),
        end_time=end_time,
    )
    if not 0 <= int(fault_params["fault_type"]) <= 7:
        raise ValueError("fault_type 必须在 0 到 7 之间")


def run_scenario(
    cloudpss_model: Annotated[str, Field(description='CloudPSS 完整模型路径，格式为 model/用户名/模型标识')],
    scenario: Annotated[ScenarioSpec, Field(description='本次 N-1 场景的故障设定；未指定的故障字段按场景规则生成')],
    *,
    token: Annotated[str | None, Field(description='CloudPSS 访问令牌；未指定时从连接环境变量读取，不得输出令牌')] = None,
    api_url: Annotated[str | None, Field(description='CloudPSS 服务接口地址；未指定时沿用连接配置或读取环境变量')] = None,
    run_id: Annotated[str | None, Field(description='本次场景的唯一运行标识；未指定时自动生成，批量执行时由批次标识和场景编号派生')] = None,
    save_path: Annotated[str | os.PathLike[str] | None, Field(description='本地结果根目录；相对路径及默认目录按调用入口的结果目录约定解析')] = None,
    seed: Annotated[int | None, Field(description='随机故障场景种子；指定后使用可复现的随机序列，不用于修改潮流出力')] = None,
    end_time: Annotated[float, Field(description='电磁暂态仿真结束时刻，单位秒；须覆盖所需故障后观察窗口')] = 30.0,
    step_time: Annotated[float, Field(description='电磁暂态求解步长，单位秒；须为正数，与量测输出采样间隔分别设置')] = 5e-05,
    sample_freq: Annotated[int, Field(description='各组暂态量测的输出采样频率，单位赫兹；须为正数')] = 200,
    n_cpu: Annotated[int, Field(description='计算任务使用的处理器数量；须为正整数')] = 1,
    solver_option: Annotated[int, Field(description='CloudPSS 电磁暂态求解器选项，使用平台约定的整数取值')] = 0,
    show_logs: Annotated[bool, Field(description='是否在等待任务结束时输出运行进度')] = True,
    show_plots: Annotated[bool, Field(description='是否显示已登记量测的结果图；关闭显示仍保存图形文件')] = False,
) -> dict[str, Any]:
    """执行单个 N-1 场景：每次调用新建工具箱实例（场景隔离不变量）。

    ``scenario`` 中为 None 的故障字段随机回退并打印告知；token 未提供
    时从环境读取。单次脚本直接调用本函数，批量脚本把它作为
    ``run_batch(scenario_runner=...)`` 的场景函数。
    返回 static_analysis（pre_fault/post_fault）及 post_fault_power_flow_result；
    静态快照和报告分别归档，静态失败或待复核仍继续暂态分析。
    批次记录的 overall_pass 汇总暂态布尔判据，静态结论按潮流阶段报告。
    """
    configured_groups = set()
    for role, rid, _, _ in MEASUREMENTS:
        if (rid, role) in configured_groups:
            raise ValueError(f"量测配置重复：RID={rid}，用途={role}")
        configured_groups.add((rid, role))

    started = time.time()
    timestamp = time.strftime("%Y_%m_%d_%H_%M_%S")
    save_path = _resolve_save_path(save_path)
    username, project_key = _validate_inputs(
        cloudpss_model,
        end_time,
        step_time,
        sample_freq,
        n_cpu,
    )
    actual_token = (
        token or os.getenv("SIMSTUDIO_TOKEN") or os.getenv("CLOUDPSS_TOKEN", "")
    )
    if not actual_token:
        raise RuntimeError("缺少 SIMSTUDIO_TOKEN 或 CLOUDPSS_TOKEN")
    actual_api_url = api_url or os.getenv("CLOUDPSS_API_URL", "https://cloudpss.net/")

    # 已指定的切除时刻先校验，避免非法输入触发远程计算。
    if scenario.cut_time is not None:
        N1AnalysisToolbox.normalize_cut_time(
            scenario.cut_time,
            fault_start_time=scenario.fault_start_time,
            end_time=end_time,
        )

    prefix = f"[N-1][{scenario.scenario_id}]"
    print(f"{prefix} 初始化工具箱（模型 {cloudpss_model}）...", flush=True)
    toolbox = N1AnalysisToolbox(
        bus_rids=tuple(BUS_RATED_VOLTAGE_KEYS),
        line_rids=TRANSMISSION_LINE_RID,
        transformer_rids=TRANSFORMER_RIDS,
    )
    toolbox.set_config(
        token=actual_token,
        api_url=actual_api_url,
        username=username,
        model=project_key,
        delete_edges=True,
    )
    toolbox.set_initial_conditions()
    fault_key = None
    if scenario.trans_key is not None:
        fault_key = toolbox.resolve_component_key(scenario.trans_key)
        if fault_key not in toolbox.acline_keys and fault_key not in toolbox.trans_keys:
            raise ValueError(f"故障元件 {fault_key} 不在 workflow 配置的线路或变压器索引中")
    toolbox.create_sa_canvas()

    # 计算方案：查询已有避免重名；暂态方案参数整体覆盖并重置量测通道，
    # 防止量测跨场景堆叠。
    print(f"{prefix} 创建/更新计算方案...", flush=True)
    transient_args = {
        "end_time": end_time,
        "step_time": step_time,
        "n_cpu": n_cpu,
        "solver_option": solver_option,
        "output_channels": [],
    }
    if not toolbox.project.getModelJob(TRANSIENT_JOB_NAME):
        toolbox.create_job("emtps", TRANSIENT_JOB_NAME, args=transient_args)
    else:
        toolbox.project.getModelJob(TRANSIENT_JOB_NAME)[0]["args"].update(
            transient_args
        )
    if not toolbox.project.getModelJob(POWER_FLOW_JOB_NAME):
        toolbox.create_job("power-flow", POWER_FLOW_JOB_NAME)
    if not toolbox.project.getModelConfig(CONFIG_NAME):
        toolbox.create_config(CONFIG_NAME)

    print(f"{prefix} 原工况潮流求解...", flush=True)
    power_flow_result = toolbox.run_power_flow(
        toolbox.project,
        POWER_FLOW_JOB_NAME,
        CONFIG_NAME,
        write_back=True,
        stage="pre_fault",
    )
    pre_fault_snapshot = toolbox.extract_power_flow_snapshot(
        toolbox.pre_fault_pf_runner, toolbox.project,
        POWER_FLOW_JOB_NAME, CONFIG_NAME, scenario="baseline",
    ) if toolbox.pre_fault_pf_runner is not None else None
    pre_fault_static = toolbox.analyze_snapshot(pre_fault_snapshot) if pre_fault_snapshot is not None else {
        "status": "needs_review", "executed_checks_pass": None,
        "execution": power_flow_result,
    }
    flow_files = toolbox.save_power_flow_hdf5(
        pre_fault_snapshot, pre_fault_static, power_flow_result,
        stage="pre_fault", job_name=POWER_FLOW_JOB_NAME, config_name=CONFIG_NAME,
        timestamp=timestamp, save_path=save_path, run_id=run_id,
    )
    run_id = flow_files["run_id"]
    if power_flow_result.get("status") != "success":
        raise RuntimeError(f"基准潮流未完成，详情已保存至 {flow_files['flow_url']}: {power_flow_result}")
    power_flow_result.update(toolbox.extract_power_flow_result(
        toolbox.pre_fault_pf_runner, toolbox.project,
    ))
    toolbox.pf_result = power_flow_result

    print(f"{prefix} 生成/合并故障参数...", flush=True)
    generated = toolbox.generate_random_fault_params(seed=seed)
    fault_params = {
        "transKey": fault_key if fault_key is not None else generated["transKey"],
        "side": scenario.side if scenario.side is not None else generated["side"],
        "fault_start_time": (
            scenario.fault_start_time
            if scenario.fault_start_time is not None
            else generated["fault_start_time"]
        ),
        "cut_time": (
            scenario.cut_time if scenario.cut_time is not None else generated["cut_time"]
        ),
        "fault_type": (
            scenario.fault_type
            if scenario.fault_type is not None
            else generated["fault_type"]
        ),
    }
    print(f"{prefix} N-1 故障参数（含随机回退项）: {fault_params}", flush=True)
    _validate_fault_params(fault_params, end_time)

    # 暂态故障可能拆分原线路，须先保留故障后潮流的独立模型。
    toolbox.post_pf_project = toolbox.clone_project(toolbox.project)
    if not toolbox.remove_component(toolbox.post_pf_project, fault_params["transKey"]):
        raise RuntimeError(f"故障后潮流模型中未找到支路: {fault_params['transKey']}")

    print(f"{prefix} 故障后潮流求解与静态检查...", flush=True)
    post_fault_power_flow_result = toolbox.run_power_flow(
        toolbox.post_pf_project, POWER_FLOW_JOB_NAME, CONFIG_NAME,
        write_back=False, stage="post_fault",
    )
    post_fault_snapshot = None
    if toolbox.post_fault_pf_runner is not None:
        # 未收敛的潮流也保留完整结果，交由静态分析报告缺失数据及平台错误。
        post_fault_snapshot = toolbox.extract_power_flow_snapshot(
            toolbox.post_fault_pf_runner, toolbox.post_pf_project,
            POWER_FLOW_JOB_NAME, CONFIG_NAME, scenario="post_contingency",
            outages=[fault_params["transKey"]],
        )
        post_fault_snapshot["baseline_bus_tables"] = pre_fault_snapshot["bus_tables"]
        post_fault_static = toolbox.analyze_snapshot(post_fault_snapshot)
    else:
        post_fault_static = {
            "status": "needs_review", "executed_checks_pass": None,
            "message": "故障后潮流未返回运行器，静态检查未执行",
            "execution": post_fault_power_flow_result,
        }
    flow_files = toolbox.save_power_flow_hdf5(
        post_fault_snapshot, post_fault_static, post_fault_power_flow_result,
        stage="post_fault", job_name=POWER_FLOW_JOB_NAME, config_name=CONFIG_NAME,
        timestamp=timestamp, save_path=save_path, run_id=run_id,
    )
    static_analysis = {"pre_fault": pre_fault_static, "post_fault": post_fault_static}
    print(f"{prefix} 静态检查:",
          {stage: report["status"] for stage, report in static_analysis.items()}, flush=True)

    fault_result = toolbox.set_n_1_ground_fault(
        trans_key=str(fault_params["transKey"]),
        side=float(fault_params["side"]),
        fault_start_time=float(fault_params["fault_start_time"]),
        cut_time=fault_params["cut_time"],
        fault_type_index=int(fault_params["fault_type"]),
        config_name=CONFIG_NAME,
    )
    fault_params.update(
        {
            "transKey": fault_result["transKey"],
            "side": fault_result["side"],
            "fault_start_time": fault_result["fault_start_time"],
            "cut_time": fault_result["cut_time"],
            "fault_type": fault_result["fault_type"],
        }
    )

    registrations_by_role: dict[str, list[dict]] = {}
    for role, comp_rid, measured_key, plot_name in MEASUREMENTS:
        registration = toolbox.add_component_output_measures(
            TRANSIENT_JOB_NAME, comp_rid=comp_rid, measured_key=measured_key,
            plot_name=plot_name, freq=sample_freq, config_name=CONFIG_NAME,
        )
        if registration["channels"]:
            registrations_by_role.setdefault(role, []).append(registration)
    if not registrations_by_role:
        raise RuntimeError("未找到任何已配置的暂态量测元件")

    print(f"{prefix} 提交电磁暂态仿真...", flush=True)
    runner_id = toolbox.run_project(
        toolbox.project, TRANSIENT_JOB_NAME, CONFIG_NAME, show_logs=show_logs
    )
    if runner_id == -1:
        raise RuntimeError("N-1 电磁暂态仿真运行失败")

    analysis_results = []
    options = dict(config_name=CONFIG_NAME, timestamp=timestamp, show_plots=show_plots, save_path=save_path, run_id=run_id)
    if "bus" in registrations_by_role:
        analysis_results.append(toolbox.analyze_bus_voltage(
            registrations_by_role["bus"], rated_voltage_key=BUS_RATED_VOLTAGE_KEYS, **options))
    if "angle" in registrations_by_role or "speed" in registrations_by_role:
        analysis_results.append(toolbox.analyze_synchronous_generator(
            angle_measures=registrations_by_role.get("angle"),
            speed_measures=registrations_by_role.get("speed"), rated_frequency_key=GENERATOR_FREQUENCY_KEYS, **options))
    saved = toolbox.save_emt_hdf5(
        analysis_results=analysis_results,
        trans_id=str(fault_params["transKey"]),
        side=float(fault_params["side"]),
        fault_start_time=float(fault_params["fault_start_time"]),
        cut_time=fault_params["cut_time"],
        fault_type_index=int(fault_params["fault_type"]),
        timestamp=timestamp,
        save_path=save_path,
        run_id=run_id,
        job_name=TRANSIENT_JOB_NAME,
        config_name=CONFIG_NAME,
        simulation={"end_time": end_time, "step_time": step_time, "sample_freq": sample_freq,
                    "n_cpu": n_cpu, "solver_option": solver_option},
    )
    saved["flow_url"] = flow_files["flow_url"]
    saved["plots"] = {name: path for report in analysis_results for name, path in report["html_files"].items()}
    toolbox.save_analysis_result(
        analysis_results=analysis_results,
        runner_id=runner_id,
        cloudpss_model=cloudpss_model,
        fault={
            **fault_params,
            "fault_result": fault_result,
        },
        simulation={
            "job_name": TRANSIENT_JOB_NAME,
            "config_name": CONFIG_NAME,
            "end_time": end_time,
            "step_time": step_time,
            "sample_freq": sample_freq,
            "n_cpu": n_cpu,
            "solver_option": solver_option,
        },
        power_flow={
            "pre_fault": {"context": {**pre_fault_snapshot.get("context", {}),
                                      "job_name": POWER_FLOW_JOB_NAME, "config_name": CONFIG_NAME},
                          "analysis": pre_fault_static, "execution": power_flow_result},
            "post_fault": {"context": {**(post_fault_snapshot or {}).get("context", {}),
                                       "job_name": POWER_FLOW_JOB_NAME, "config_name": CONFIG_NAME},
                           "analysis": post_fault_static, "execution": post_fault_power_flow_result},
        },
        artifacts=saved,
        timestamp=timestamp,
        save_path=save_path,
        run_id=run_id,
    )
    saved["analysis_json"] = str(Path(saved["run_dir"]) / "analysis_result.json")
    stability = {key: value for report in analysis_results for key, value in report.items()
                 if key not in {"plots", "html_files", "series"}}
    series_names = [name for report in analysis_results for name in report["series"]]
    if series_names != ["BusVoltage"]:
        stability["analysis_scope"] = series_names
    stability["plots"] = [figure for report in analysis_results for figure in report["plots"]]
    stability["html_files"] = saved["plots"]
    verdicts = {key: value for key, value in stability.items() if key.endswith("_ok")}
    elapsed = round(time.time() - started, 1)
    print(f"{prefix} 暂态检查: {verdicts}，结果目录 {saved['run_dir']}", flush=True)
    return {
        "scenario_id": scenario.scenario_id,
        "runner_id": str(runner_id),
        "timestamp": timestamp,
        "power_flow_result": power_flow_result,
        "post_fault_power_flow_result": post_fault_power_flow_result,
        "static_analysis": static_analysis,
        "fault_params": fault_params,
        "fault_result": fault_result,
        # 保留旧调用者按用途读取单张登记表的方式，多 RID 时返回该用途的全部登记。
        "measurement_results": {role: groups[0] if len(groups) == 1 else groups
                                for role, groups in registrations_by_role.items()},
        "stability_result": stability,
        "saved_files": saved,
        "run_id": saved["run_id"],
        "run_dir": saved["run_dir"],
        "elapsed_seconds": elapsed,
    }


def main(
    cloudpss_model: Annotated[str, Field(description='CloudPSS 完整模型路径，格式为 model/用户名/模型标识')],
    *,
    trans_key: Annotated[str | None, Field(description='故障线路或变压器的实例标识或显示名称；未指定时从候选元件中随机选择')] = None,
    side: Annotated[float | None, Field(description='故障位置；0 为首端，1 为末端，0 与 1 之间表示线路长度比例')] = None,
    fault_start_time: Annotated[float | None, Field(description='故障开始时刻，单位秒；未指定时按场景规则确定')] = None,
    cut_time: Annotated[float | list[float] | None, Field(description='切除绝对时刻（秒）；标量同时切除，列表依次对应首端与末端')] = None,
    fault_type: Annotated[int | None, Field(description='故障类型；0 为无故障，1 至 7 对应 A、B、C、AB、BC、AC、ABC 相接地故障')] = None,
    end_time: Annotated[float, Field(description='电磁暂态仿真结束时刻，单位秒；须覆盖所需故障后观察窗口')] = 30.0,
    step_time: Annotated[float, Field(description='电磁暂态求解步长，单位秒；须为正数，与量测输出采样间隔分别设置')] = 5e-05,
    sample_freq: Annotated[int, Field(description='各组暂态量测的输出采样频率，单位赫兹；须为正数')] = 200,
    n_cpu: Annotated[int, Field(description='计算任务使用的处理器数量；须为正整数')] = 1,
    solver_option: Annotated[int, Field(description='CloudPSS 电磁暂态求解器选项，使用平台约定的整数取值')] = 0,
    show_logs: Annotated[bool, Field(description='是否在等待任务结束时输出运行进度')] = True,
    show_plots: Annotated[bool, Field(description='是否显示已登记量测的结果图；关闭显示仍保存图形文件')] = False,
    save_path: Annotated[str | os.PathLike[str] | None, Field(description='本地结果根目录；相对路径及默认目录按调用入口的结果目录约定解析')] = None,
) -> dict[str, Any]:
    """运行一次真实 N-1 分析；修改内存模型并提交远程仿真，不回写原云端工作区模型，但会产生计算成本。"""
    # 后台运行（nohup、输出重定向）时保持行缓冲，日志才能实时写入文件。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True)
        except (AttributeError, OSError):
            pass

    # 故障字段为 None 的项在 run_scenario 内随机回退并打印告知。
    scenario = ScenarioSpec(
        scenario_id="s0000",
        label=trans_key or "random",
        trans_key=trans_key,
        side=side,
        fault_start_time=fault_start_time,
        cut_time=cut_time,
        fault_type=fault_type,
    )
    result = run_scenario(
        cloudpss_model,
        scenario,
        save_path=_resolve_save_path(save_path),
        end_time=end_time,
        step_time=step_time,
        sample_freq=sample_freq,
        n_cpu=n_cpu,
        solver_option=solver_option,
        show_logs=show_logs,
        show_plots=show_plots,
    )
    print(
        "暂态检查:", {key: value for key, value in result["stability_result"].items() if key.endswith("_ok")},
    )
    print("结果文件:", result["saved_files"])
    print("=== N-1 分析流程完成 ===")
    return result


def _parse_args() -> argparse.Namespace:
    """读取必须由用户明确指定的模型参数和可选故障/运行参数。"""
    parser = argparse.ArgumentParser(description="执行一次 CloudPSS N-1 暂态稳定分析")
    parser.add_argument("--cloudpss-model", required=True)
    parser.add_argument("--trans-key")
    parser.add_argument("--side", type=float)
    parser.add_argument("--fault-start-time", type=float)
    parser.add_argument("--cut-time", type=float, nargs="+", help="一个时刻同时切除，两个时刻依次对应首端、末端（秒）")
    parser.add_argument("--fault-type", type=int)
    parser.add_argument(
        "--save-path",
        help="结果根目录；相对路径相对本脚本目录，缺省为脚本同级 results",
    )
    parser.add_argument("--end-time", type=float, default=30.0)
    parser.add_argument("--step-time", type=float, default=0.00005)
    parser.add_argument("--sample-freq", type=int, default=200)
    parser.add_argument("--n-cpu", type=int, default=1)
    parser.add_argument("--solver-option", type=int, default=0)
    return parser.parse_args()


if __name__ == "__main__":
    cli_args = _parse_args()
    main(
        cli_args.cloudpss_model,
        trans_key=cli_args.trans_key,
        side=cli_args.side,
        fault_start_time=cli_args.fault_start_time,
        cut_time=N1AnalysisToolbox.normalize_cut_time(cli_args.cut_time) if cli_args.cut_time is not None else None,
        fault_type=cli_args.fault_type,
        save_path=cli_args.save_path,
        end_time=cli_args.end_time,
        step_time=cli_args.step_time,
        sample_freq=cli_args.sample_freq,
        n_cpu=cli_args.n_cpu,
        solver_option=cli_args.solver_option,
    )
