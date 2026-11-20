"""母线电压、同步机频率与机间功角判据、静态分析和暂态归档的源码参考。

仅供理解、审查或定制算法时按需读取，禁止应用脚本导入或复制本文件。
静态部分包括完整表格和日志解析、收敛、电压、疑似孤岛或失负荷、
全模型功率平衡、损耗、报告汇总及异常摘要；不提交潮流、不解析拓扑。
两个暂态分析入口保留 self，以便对照量测提取、额定参数解析和报告生成。判据常量引用工具箱模块。
tools/check_skill_sync.py 核对函数 AST 和常量引用，正式调用仍使用工具箱。
暂态归档的公开接口见 toolbox_api.md。
"""

from __future__ import annotations
import os
from pathlib import Path
from typing import Any, Annotated
from pydantic import Field
import numpy as np
import json
import copy
import html
import math
import re
import warnings
from n_1analysis import N1AnalysisToolbox
from n_1analysis.n_1_analysis_toolbox import (
    BRANCH_LOSS_TOLERANCE,
    DEFAULT_NOMINAL_FREQUENCY_HZ,
    DEFAULT_SAMPLE_INTERVAL_S,
    FREQUENCY_DEVIATION_LIMIT,
    LOSS_RATE_WARNING_THRESHOLD,
    LOW_VOLTAGE_DURATION_S,
    LOW_VOLTAGE_RATIO,
    POWER_BALANCE_ABS_TOLERANCE,
    POWER_BALANCE_REL_TOLERANCE,
    PREFAULT_VOLTAGE_ZERO_TOLERANCE,
    PREFAULT_WINDOW_S,
    ROTOR_ANGLE_LIMIT_DEG,
    SAMPLE_COUNT_TOLERANCE,
    SHUNT_RESIDUAL_MIN_SCALE,
    SHUNT_RESIDUAL_REL_TOLERANCE,
    STATIC_VOLTAGE_LIMITS,
    TIME_BOUNDARY_TOLERANCE_S,
    ZERO_LOAD_POWER_TOLERANCE,
)


def check_voltage(
    bus_voltage_data: Annotated[np.ndarray, Field(description="母线电压矩阵，形状 [母线数, 采样点数]；单位须与 rated_voltage 一致，未给定 rated_voltage 时千伏有名值或标幺值均可")],
    *,
    sample_interval: Annotated[float, Field(description="采样间隔（秒），即相邻数据点的时间差；默认按平台量测输出采样频率换算")] = DEFAULT_SAMPLE_INTERVAL_S,
    fault_start_time: Annotated[float | None, Field(description="故障开始时间（秒）；从故障前稳态窗口起点检查持续低电压，未给定额定电压时用窗口中位数作基准；缺省时从仿真起点取窗")] = None,
    rated_voltage: Annotated[np.ndarray | None, Field(description="各母线额定电压，长度等于母线数，单位与电压矩阵一致；给定时以额定电压为判据基准，缺省时回退为故障前窗口中位数")] = None,
    low_ratio: Annotated[float, Field(description="低电压阈值，为基准电压的比例，须在 0 到 1 之间")] = LOW_VOLTAGE_RATIO,
    duration: Annotated[float, Field(description="判定为持续低电压的连续时长，单位秒，须大于 0")] = LOW_VOLTAGE_DURATION_S,
) -> bool:
    """校验故障后不存在持续 ``duration`` 秒及以上的低电压。

    基准优先取各母线额定电压 ``rated_voltage``，与规程中按标幺值表述的
    判据一致；未给定时回退为故障前稳态窗口（``fault_start_time`` 之前，
    缺省时从仿真起点取相同长度的窗口）内电压的中位数，此时 kV 有名值与 p.u. 输
    入得到相同结论。从窗口起点开始，电压低于基准 ``low_ratio`` 倍的连续
    采样累计达到 ``duration`` 秒即判失败；故障前窗口中位数接近 0 的通道
    视为初始化无效，抛 ValueError，不能判为通过。

    Returns:
        bool：任一母线低电压持续达到 ``duration`` 秒时返回 ``False``，
        否则返回 ``True``。

    Raises:
        ValueError: 数据、``sample_interval``、``low_ratio``、``duration``
            或 ``rated_voltage`` 非法，或故障前稳态窗口内没有采样点。
    """
    data = np.atleast_2d(np.asarray(bus_voltage_data, dtype=float))
    if data.ndim != 2 or not data.size or not np.isfinite(data).all() or (data < 0).any():
        raise ValueError("电压数据必须为非空、有限且非负的二维数组")
    if not np.isfinite(sample_interval) or sample_interval <= 0:
        raise ValueError("sample_interval 必须大于 0")
    if not np.isfinite(low_ratio) or not 0 < low_ratio < 1:
        raise ValueError("low_ratio 必须在 0 到 1 之间")
    if not np.isfinite(duration) or duration <= 0:
        raise ValueError("duration 必须大于 0")
    times = np.arange(data.shape[1]) * sample_interval
    window_end = PREFAULT_WINDOW_S if fault_start_time is None else float(fault_start_time)
    window = (times >= window_end - PREFAULT_WINDOW_S) & (times < window_end)
    if not window.any():
        raise ValueError("故障前稳态窗口内没有采样点，无法确定电压基准")
    if times[-1] + sample_interval < window_end - TIME_BOUNDARY_TOLERANCE_S:
        raise ValueError("电压结果没有覆盖完整故障前基准窗口")
    prefault = np.median(data[:, window], axis=1)
    if rated_voltage is None:
        basis = prefault
    else:
        basis = np.asarray(rated_voltage, dtype=float).ravel()
        if basis.shape != (data.shape[0],) or not np.isfinite(basis).all() or (basis <= 0).any():
            raise ValueError("rated_voltage 必须是与母线数等长的正有限数组")
    start = int(np.argmax(window))
    required = int(np.ceil(duration / sample_interval - SAMPLE_COUNT_TOLERANCE))
    for voltage, base, initial in zip(data[:, start:], basis, prefault):
        if not np.isfinite(initial) or initial <= PREFAULT_VOLTAGE_ZERO_TOLERANCE:
            raise ValueError("故障前电压基准无效或接近零，不能判断")
        below = 0
        for value in voltage / base:
            below = below + 1 if value < low_ratio else 0
            if below >= required:
                return False
    return True


def analyze_bus_voltage(
    self,
    measures: Annotated[dict | list[dict], Field(description="母线电压有效值标量（kV）的单张登记表或多 RID 登记表列表")],
    rated_voltage_key: Annotated[str | dict[str, str], Field(description="共用的额定电压参数键，或按母线 RID 指定的键，单位千伏")],
    *,
    config_name: Annotated[str, Field(description="运行本次暂态仿真时传给 run_project 的参数方案名称")],
    timestamp: Annotated[str | None, Field(description='本次分析统一使用的文件时间戳；未指定时自动生成')] = None,
    show_plots: Annotated[bool, Field(description='是否显示母线电压结果图；关闭显示仍保存图形文件')] = True,
    save_path: Annotated[str | os.PathLike[str] | None, Field(description='本地结果根目录；相对路径及默认目录按调用入口的结果目录约定解析')] = None,
    run_id: Annotated[str | None, Field(description='本次场景的唯一运行标识；未指定时自动生成，批量执行时由批次标识和场景编号派生')] = None,
    low_ratio: Annotated[float, Field(description='低电压阈值，为额定电压的比例，须在 0 到 1 之间')] = LOW_VOLTAGE_RATIO,
    duration: Annotated[float, Field(description='判定为持续低电压的连续时长，单位秒，须大于 0')] = LOW_VOLTAGE_DURATION_S,
) -> dict[str, Any]:
    """从登记曲线提取电压，按本次仿真实际参数方案逐母线解析额定电压并检查。"""
    merged = self._merge_measurements(measures)
    if merged is None:
        raise ValueError("母线电压分析需要非空的标量量测登记表")
    data, axis, keys = self._measurement_data(merged)
    rated = self._rated_values(keys, rated_voltage_key, config_name)
    sample_interval = float(np.median(np.diff(axis)))
    fault_start_time = self.fault_start_time
    verdict = self.check_voltage(data, sample_interval=sample_interval, fault_start_time=fault_start_time,
                                 rated_voltage=rated, low_ratio=low_ratio, duration=duration)
    violations = []
    if not verdict:
        window_end = PREFAULT_WINDOW_S if fault_start_time is None else float(fault_start_time)
        start = int(np.argmax((axis >= window_end - PREFAULT_WINDOW_S) & (axis < window_end)))
        required = int(np.ceil(duration / sample_interval - SAMPLE_COUNT_TOLERANCE))
        for key, values, base in zip(keys, data, rated):
            below = values[start:] / base < low_ratio
            edges = np.diff(np.r_[False, below, False].astype(int))
            for first, stop in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                if stop - first < required:
                    continue
                segment = values[start + first:start + stop]
                violations.append({
                    "bus": key, "start_time_s": float(axis[start + first]),
                    "end_time_s": float(axis[start + stop - 1]),
                    "duration_s": float((stop - first) * sample_interval),
                    "min_voltage_kv": float(np.min(segment)),
                    "min_voltage_pu": float(np.min(segment) / base),
                    "threshold_pu": float(low_ratio), "required_duration_s": float(duration),
                })
    result = {"voltage_ok": verdict,
              "analysis_scope": "monitored_bus_voltage_only", "monitored_components": keys,
              "criterion": {"basis": "rated_voltage", "low_ratio": float(low_ratio),
                            "duration_s": float(duration), "prefault_window_s": PREFAULT_WINDOW_S},
              "rated_voltage_kv": dict(zip(keys, rated.tolist())),
              "violations": violations}
    return self._finish_transient_report(result, {"BusVoltage": (data, axis, keys)}, merged["job_name"], config_name,
                                         timestamp, show_plots, save_path, run_id)


def analyze_synchronous_generator(
    self,
    power_measures: Annotated[dict | list[dict] | None, Field(description="旧版兼容参数，有功登记表将被忽略，请省略")] = None,
    angle_measures: Annotated[dict | list[dict] | None, Field(description="机组转子电角度（弧度、共同参考）的单张登记表或多 RID 登记表列表，可省略")] = None,
    speed_measures: Annotated[dict | list[dict] | None, Field(description="机组标幺转速的单张登记表或多 RID 登记表列表，可省略")] = None,
    *,
    config_name: Annotated[str, Field(description="运行本次暂态仿真时传给 run_project 的参数方案名称")],
    rated_frequency_key: Annotated[str | dict[str, str] | None, Field(description="分析转速量测时共用的额定频率参数键，或按同步机 RID 指定的键，单位 Hz")] = None,
    timestamp: Annotated[str | None, Field(description="结果文件时间戳")] = None,
    show_plots: Annotated[bool, Field(description="是否显示发电机结果图")] = True,
    save_path: Annotated[str | os.PathLike[str] | None, Field(description="本地结果根目录")] = None,
    run_id: Annotated[str | None, Field(description="本次场景唯一运行标识")] = None,
) -> dict[str, Any]:
    """按登记的转子电角度检查机间功角，按登记的标幺转速换算并检查频率。"""
    if power_measures:
        warnings.warn("power_measures 已停用，有功登记表将被忽略。请移除有功量测行和该参数。",
                      DeprecationWarning, stacklevel=2)
    angle = self._merge_measurements(angle_measures)
    speed = self._merge_measurements(speed_measures)
    job_names = {group["job_name"] for group in (angle, speed) if group is not None}
    if not job_names:
        return {}
    if len(job_names) != 1:
        raise ValueError("同步发电机量测登记必须来自同一计算方案")
    job_name, = job_names
    series, report = {}, {}
    if angle is not None:
        angles, axis, keys = self._measurement_data(angle)
        series["GeneratorAngle"] = (angles, axis, keys)
        violations = []
        for i, first in enumerate(angles):
            for j in range(i + 1, len(angles)):
                wrapped = np.angle(np.exp(1j * (first - angles[j])))
                separation = np.abs(np.rad2deg(np.unwrap(wrapped)))
                peak = int(np.argmax(separation))
                if separation[peak] > ROTOR_ANGLE_LIMIT_DEG:
                    violations.append({"generators": [keys[i], keys[j]], "max_separation_deg": float(separation[peak]),
                                       "time_s": float(axis[peak])})
        report["power_angle_ok"] = not violations if len(keys) >= 2 else None
        report["angle"] = {"limit_deg": ROTOR_ANGLE_LIMIT_DEG, "component_keys": keys, "violations": violations}
    if speed is not None:
        if rated_frequency_key is None:
            raise ValueError("分析转速量测时须指定 rated_frequency_key")
        speeds, axis, keys = self._measurement_data(speed)
        nominal = self._rated_values(keys, rated_frequency_key, config_name, DEFAULT_NOMINAL_FREQUENCY_HZ)
        if not np.all(nominal == nominal[0]):
            raise ValueError("已登记同步发电机的额定频率不一致")
        frequency = speeds * nominal[:, None]
        if not np.isfinite(frequency).all():
            raise ValueError("机组频率换算结果超出有效数值范围")
        series["GeneratorFrequency"] = (frequency, axis, keys)
        low = nominal[0] * (1 - FREQUENCY_DEVIATION_LIMIT)
        high = nominal[0] * (1 + FREQUENCY_DEVIATION_LIMIT)
        violations = []
        for key, values in zip(keys, frequency):
            outside = np.flatnonzero((values < low) | (values > high))
            if outside.size:
                index = int(outside[0])
                violations.append({"generator": key, "time_s": float(axis[index]), "frequency_hz": float(values[index])})
        report["frequency_ok"] = not violations
        report["frequency"] = {"nominal_hz": float(nominal[0]), "relative_limit": FREQUENCY_DEVIATION_LIMIT,
                               "component_keys": keys, "violations": violations}
    return self._finish_transient_report(report, series, job_name, config_name, timestamp, show_plots, save_path, run_id)


def _write_emt_hdf5(target: Path, initial_state: list[Any], series: dict, analysis: dict,
                    plots: list[dict[str, Any]]) -> None:
    """保存实际分析的电压、转子角及频率，并保留平台各输出的原始时间轴。"""
    import h5py
    cut_time = N1AnalysisToolbox.normalize_cut_time(initial_state[3], fault_start_time=initial_state[2])
    state = [*initial_state]
    state[3] = json.dumps(cut_time) if isinstance(cut_time, list) else str(cut_time)
    cut_times = cut_time if isinstance(cut_time, list) else [cut_time, cut_time]
    with h5py.File(target, "w") as handle:
        handle.attrs["schema_version"] = 6
        handle.attrs["analysis_scope"] = analysis["analysis_scope"]
        dtype = h5py.string_dtype("utf-8")
        handle.create_dataset("initial_state", data=np.asarray(state, dtype=str).astype(object), dtype=dtype)
        times = handle.create_dataset("cut_times", data=np.asarray(cut_times, dtype=float))
        times.attrs["unit"] = "s"
        times.attrs["terminal_pins"] = np.asarray(["0", "1"], dtype=object).astype(dtype)
        if "BusVoltage" in series:
            values, axis, keys = series["BusVoltage"]
            handle.attrs["voltage_unit"] = "kV"
            handle.create_dataset("bus_voltage_data", data=values)
            handle.create_dataset("time", data=axis)
            handle.create_dataset("component_keys", data=keys, dtype=dtype)
            handle.create_dataset("rated_voltage", data=[analysis["rated_voltage_kv"][key] for key in keys])
        for name, dataset in (("GeneratorAngle", "power_angle"), ("GeneratorFrequency", "frequency")):
            if name in series:
                values, axis, keys = series[name]
                handle.create_dataset(dataset + "_data", data=values)
                handle.create_dataset(dataset + "_time", data=axis)
                handle.create_dataset(dataset + "_component_keys", data=keys, dtype=dtype)
        outputs = handle.create_group("outputs")
        for plot_index, plot in enumerate(plots):
            plot_group = outputs.create_group(f"plot_{plot_index:04d}")
            plot_group.attrs["key"] = str(plot.get("key", ""))
            data = plot.get("data", {})
            plot_group.attrs["title"] = str(data.get("title", ""))
            for trace_index, trace in enumerate(data.get("traces", [])):
                x = np.asarray(trace["x"])
                y = np.asarray(trace["y"])
                if x.ndim != 1 or y.ndim != 1 or len(x) != len(y):
                    raise ValueError("输出曲线的时间轴与量测值须为等长一维数组")
                trace_group = plot_group.create_group(f"trace_{trace_index:04d}")
                trace_group.attrs["name"] = str(trace.get("name", ""))
                trace_group.create_dataset("x", data=x)
                trace_group.create_dataset("y", data=y)


def _static_key(value: Any) -> str:
    """把 CloudPSS 表格中的 HTML 链接或普通字符串统一成实例 key。"""
    value = html.unescape(str(value or ""))
    match = re.search(r"\bvalue\s*=\s*['\"]([^'\"]+)['\"]", value, re.I)
    return (match.group(1) if match else re.sub(r"<[^>]*>", "", value)).strip().lstrip("/")


def _static_column(value: Any) -> str:
    """去掉 HTML 标签和空白，便于匹配平台结果列名。"""
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]*>", "", str(value)))).lower()


def _static_number(value: Any) -> float:
    """读取有限浮点数；布尔值、空值、NaN/Inf 都不能作为电气量。"""
    if isinstance(value, bool) or value is None:
        raise ValueError("缺少有效数值")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("数值不是有限数")
    return result


def _static_tables(tables: list[dict[str, Any]], identity: str) -> tuple[list[dict[str, Any]], list[str]]:
    """按列名读取全部结果表；保留缺列，交由对应检查报告未评估。"""
    rows, issues, seen = [], [], set()
    for table in tables:
        columns = table.get("data", {}).get("columns", [])
        names = [_static_column(c.get("name", "")) for c in columns]
        if not names or identity not in names or len(set(names)) != len(names):
            issues.append(f"{identity} 表缺少标识列或列名重复")
            continue
        if len({len(c.get("data", [])) for c in columns}) != 1:
            issues.append(f"{identity} 表列长度不一致")
            continue
        for values in zip(*(c.get("data", []) for c in columns)):
            row = dict(zip(names, values))
            for field in ("bus", "node", "branch", "frombus", "tobus"):
                if field in row:
                    row[field] = _static_key(row[field])
            key = row[identity]
            if not key or key in seen:
                issues.append(f"{identity} 标识为空或重复: {key!r}")
                continue
            seen.add(key)
            rows.append(row)
    return rows, issues


def _static_log_diagnostics(logs: list[dict[str, Any]]) -> dict[str, Any]:
    """提取 CloudPSS 日志中的错误、隔离提示和关联对象 key。"""
    result: dict[str, Any] = {"isolation_messages": [], "errors": [],
                              "warnings": [], "isolated_object_keys": [], "is_solved": False}
    for message in logs:
        data = message.get("data", message)
        text = html.unescape(re.sub(r"<[^>]*>", "", str(data.get("content", ""))))
        if str(data.get("level", "")).lower() in {"error", "fatal", "critical"}:
            result["errors"].append(text)
        if str(data.get("level", "")).lower() in {"warning", "warn"}:
            result["warnings"].append(text)
        if re.search(r"\bPower\s+flow\s+case\s+solved\b", text, re.I):
            result["is_solved"] = True
        if re.search(r"\bisolat\w*\b|\b(?:will be |is |are )?ignored\b|not connected|unconnected|孤岛|隔离|被忽略|未连接|未接入", text, re.I):
            result["isolation_messages"].append(text)
            result["isolated_object_keys"].extend(_static_key(k) for k in re.findall(
                r"\bvalue\s*=\s*['\"]([^'\"]+)['\"]", str(data.get("content", "")), re.I))
    return result


def _static_infer_shunt_convention(rows: list[dict[str, Any]], branches: list[dict[str, Any]],
                            explicit: str | None) -> tuple[str | None, str]:
    """确定并联功率正负号。

    非零并联量未显式指定时，分别试算“正值为消耗”和“正值为注入”，
    只有恰好一种约定能与母线残差闭合才接受；两者都不匹配则保持未确认。
    """
    if explicit in {"positive_consumption", "positive_injection"}:
        return explicit, "explicit"
    try:
        if all(_static_number(r[f"{axis}shunt/{unit}"]) == 0 for r in rows
               for axis, unit in (("p", "mw"), ("q", "mvar"))):
            return "positive_consumption", "all_shunts_zero"
        terminal: dict[tuple[str, str], list[float]] = {}
        for branch in branches:
            for bus_field, end in (("frombus", "ij"), ("tobus", "ji")):
                for axis, unit in (("p", "mw"), ("q", "mvar")):
                    terminal.setdefault((branch[bus_field], axis), []).append(_static_number(branch[f"{axis}{end}/{unit}"]))
        matches = []
        for convention, sign in (("positive_consumption", -1), ("positive_injection", 1)):
            good = True
            for row in rows:
                for axis, unit in (("p", "mw"), ("q", "mvar")):
                    gen, load, shunt, residual = [_static_number(row[f"{axis}{kind}/{unit}"])
                                                  for kind in ("gen", "load", "shunt", "res")]
                    computed = gen - load + sign * shunt - math.fsum(terminal.get((row["bus"], axis), []))
                    scale = max(abs(gen), abs(load), abs(shunt), SHUNT_RESIDUAL_MIN_SCALE)
                    good &= abs(computed - residual) <= SHUNT_RESIDUAL_REL_TOLERANCE * scale
            if good:
                matches.append(convention)
        if len(matches) == 1:
            return matches[0], "verified_against_bus_residuals"
    except (KeyError, TypeError, ValueError):
        pass
    return None, "unconfirmed"


def prepare_analysis_data(
    snapshot: Annotated[dict[str, Any], Field(description="包含完整潮流结果表、日志及场景信息的离线快照")],
    *,
    baseline_snapshot: Annotated[dict[str, Any] | None, Field(description="故障前潮流快照；故障后用于比对母线和母线汇总负荷")] = None,
) -> dict[str, Any]:
    """按结果表准备静态判据数据，不解析拓扑或元件 RID。

    故障前表优先取显式 baseline_snapshot，否则取 snapshot.baseline_bus_tables。
    缺失、重复或无效数据保留为问题，不把缺失功率补成零。
    """
    context = copy.deepcopy(snapshot.get("context") or {})
    bus_rows, bus_issues = _static_tables(snapshot.get("bus_tables") or [], "bus")
    branch_rows, branch_issues = _static_tables(snapshot.get("branch_tables") or [], "branch")
    logs = _static_log_diagnostics(snapshot.get("logs") or [])
    issues = [*bus_issues, *branch_issues]
    if context.get("scenario") not in {"current_model", "baseline", "post_contingency"}:
        issues.append("缺少明确的 current_model/baseline/post_contingency 场景标识")
    raw_outages = context.get("outages") or []
    if not isinstance(raw_outages, (list, tuple)):
        issues.append("outages 必须为对象 key 列表")
        outages = []
    else:
        outages = [_static_key(key) for key in raw_outages if isinstance(key, str) and key.strip()]
        if len(outages) != len(raw_outages) or any(not key for key in outages):
            issues.append("outages 包含无效对象 key")
    if len(set(outages)) != len(outages):
        issues.append("outages 包含重复对象 key")
    if context.get("scenario") in {"current_model", "baseline"} and outages:
        issues.append("当前算例/基准场景不能声明脚本退出支路")
    if "contingency_order" in context and context["contingency_order"] != len(outages):
        issues.append("退出支路数量与 contingency_order 不一致")
    if context.get("saved_model_unchanged") is False:
        issues.append("云端原算例在运行期间发生变化，需复核版本")
    issues.extend(f"平台错误日志: {message}" for message in logs["errors"])
    if not logs["is_solved"]:
        issues.append("未确认潮流求解成功（缺少 Power flow case solved 日志）")
    if not bus_rows:
        issues.append("没有可用母线结果")
    baseline_tables = (baseline_snapshot.get("bus_tables") if baseline_snapshot is not None
                       else snapshot.get("baseline_bus_tables"))
    baseline_rows, baseline_issues = _static_tables(baseline_tables or [], "bus")
    baseline_logs = (_static_log_diagnostics(baseline_snapshot.get("logs") or [])
                     if baseline_snapshot is not None else None)
    return {
        "context": context, "known_rows": {row["bus"]: row for row in bus_rows},
        "branch_rows": branch_rows, "logs": logs, "issues": issues,
        "bus_issues": bus_issues, "branch_issues": branch_issues,
        "baseline_available": baseline_tables is not None,
        "baseline_rows": {row["bus"]: row for row in baseline_rows},
        "baseline_issues": baseline_issues, "baseline_logs": baseline_logs,
    }


def analyze_islands(
    data: Annotated[dict[str, Any], Field(description="prepare_analysis_data 返回的结果表和日志诊断数据")],
    *,
    zero_power_tolerance: Annotated[float, Field(description="母线负荷 P/Q 判零的绝对容差，分别为 MW/Mvar")] = ZERO_LOAD_POWER_TOLERANCE,
) -> tuple[dict[str, Any], list[str]]:
    """以隔离日志与故障前后结果异常共同筛查疑似孤岛或失负荷。

    故障后日志含隔离/忽略/未连接提示，且母线结果缺失或原有非零负荷
    变为 P/Q 均为零时不通过。负荷为母线 Pload/Qload 汇总，不是逐元件结果。
    不重建电气岛、不估算失供量；返回（检查报告、数据问题）。
    基准场景仅检查日志；故障后缺基准、未收敛或数据无效时标记待复核。
    """
    _static_validate_thresholds(zero_power_tolerance=zero_power_tolerance)
    logs, rows = data["logs"], data["known_rows"]
    baseline = data["baseline_rows"]
    comparison_required = data["context"].get("scenario") == "post_contingency"
    issues = list(data["bus_issues"])
    result = {
        "status": "needs_review", "message": "数据不足，无法判断疑似孤岛或失负荷情况",
        "basis": "isolation_logs_and_power_flow_result_comparison",
        "load_data_scope": "bus_aggregated_load", "zero_power_tolerance": zero_power_tolerance,
        "comparison_performed": False, "missing_bus_keys": [], "zeroed_load_bus_keys": [],
        "zeroed_loads": [], "log_diagnostics": logs,
    }
    if not logs["is_solved"] or logs["errors"]:
        issues.append("当前潮流未确认求解成功，不能根据结果缺失判定孤岛或失负荷")
    if not rows:
        issues.append("没有可用母线结果，无法检查孤岛或失负荷")
    if data["baseline_available"]:
        issues.extend(f"基准结果: {issue}" for issue in data["baseline_issues"])
        if not baseline:
            issues.append("没有可用基准母线结果")
        baseline_logs = data["baseline_logs"]
        if baseline_logs is not None and (not baseline_logs["is_solved"] or baseline_logs["errors"]):
            issues.append("故障前潮流未确认求解成功，无法作为比较基准")
        result["missing_bus_keys"] = sorted(set(baseline) - set(rows))
        # 所有现有母线的负荷字段都必须有效，缺列不能等同于零。
        load_values = {}
        for label, values in (("当前", rows), ("基准", baseline)):
            load_values[label] = {}
            for key, row in values.items():
                try:
                    load_values[label][key] = (
                        _static_number(row["pload/mw"]), _static_number(row["qload/mvar"]))
                except (KeyError, TypeError, ValueError, OverflowError):
                    issues.append(f"{label}母线 {key} 的负荷 P/Q 缺失或无效")
        for key in sorted(set(load_values["基准"]) & set(load_values["当前"])):
            pre_p, pre_q = load_values["基准"][key]
            post_p, post_q = load_values["当前"][key]
            if (abs(pre_p) > zero_power_tolerance or abs(pre_q) > zero_power_tolerance) and (
                abs(post_p) <= zero_power_tolerance and abs(post_q) <= zero_power_tolerance
            ):
                result["zeroed_load_bus_keys"].append(key)
                result["zeroed_loads"].append({"bus": key, "pre_p_mw": pre_p, "pre_q_mvar": pre_q,
                                               "post_p_mw": post_p, "post_q_mvar": post_q})
        result["comparison_performed"] = not issues
    elif comparison_required:
        issues.append("故障后场景缺少故障前母线结果，无法比较母线和负荷变化")
    has_log = bool(logs["isolation_messages"])
    has_change = bool(result["missing_bus_keys"] or result["zeroed_load_bus_keys"])
    if issues:
        result["reason"] = "；".join(issues)
    elif has_log and has_change:
        result.update(status="failed", message="疑似存在孤岛或失负荷。")
    elif has_log or has_change:
        result["message"] = "存在单侧异常证据，需复核孤岛或失负荷情况"
        issues.append("隔离日志与母线/负荷变化未同时出现，证据不足")
    else:
        result.update(status="passed", message="未发现明显孤岛或失负荷情况")
    return result, issues


def analyze_voltage(
    data: Annotated[dict[str, Any], Field(description="prepare_analysis_data 返回的潮流结果数据")],
) -> dict[str, Any]:
    """直接检查全部母线结果的电压，不根据疑似失供排除现有母线。"""
    known_rows = data["known_rows"]
    voltage: dict[str, Any] = {"status": "passed", "limits_pu": list(STATIC_VOLTAGE_LIMITS),
                              "checked": 0, "violations": [], "invalid": [],
                              "values": []}
    for key, row in known_rows.items():
        try:
            vm = _static_number(row.get("vm/pu"))
            if vm <= 0:
                raise ValueError("电压必须为正")
        except (TypeError, ValueError):
            voltage["invalid"].append(key)
            continue
        voltage["checked"] += 1
        margin = min(vm - STATIC_VOLTAGE_LIMITS[0], STATIC_VOLTAGE_LIMITS[1] - vm)
        voltage["values"].append({"bus": key, "vm_pu": vm, "margin_pu": margin})
        if margin < 0:
            voltage["violations"].append({"bus": key, "vm_pu": vm,
                                           "direction": "low" if vm < STATIC_VOLTAGE_LIMITS[0] else "high",
                                           "violation_amount_pu": -margin, "margin_pu": margin})
    if voltage["violations"]:
        voltage["status"] = "failed"
    elif voltage["invalid"] or data["bus_issues"] or not known_rows:
        voltage["status"] = "needs_review"
    return voltage


def _static_prepare_branches(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """按结果表校验支路端点及功率，不使用元件 RID 或重建拓扑。"""
    branch_rows, issues = data["branch_rows"], list(data["branch_issues"])
    branch_by_key = {}
    for row in branch_rows:
        key = row["branch"]
        a, b = row.get("frombus"), row.get("tobus")
        if not a or not b or a == b or a not in data["known_rows"] or b not in data["known_rows"]:
            issues.append(f"支路端点不能映射到两个有效母线结果: {key}")
            continue
        try:
            for name in ("pij/mw", "qij/mvar", "pji/mw", "qji/mvar"):
                _static_number(row[name])
        except (KeyError, TypeError, ValueError, OverflowError):
            issues.append(f"支路功率数据缺失或无效: {key}")
            continue
        branch_by_key[key] = row
    return branch_by_key, issues


def analyze_power_balance(
    bus_tables: Annotated[list[dict[str, Any]], Field(description="整个模型的完整潮流母线结果表，不按拓扑或区域筛选")],
    branch_tables: Annotated[list[dict[str, Any]], Field(description="整个模型的完整潮流支路结果表，不按元件 RID 或区域筛选")],
    *,
    abs_tolerance: Annotated[float, Field(description="功率平衡绝对经验容差，有功 MW、无功 Mvar")] = POWER_BALANCE_ABS_TOLERANCE,
    relative_tolerance: Annotated[float, Field(description="功率平衡相对经验容差")] = POWER_BALANCE_REL_TOLERANCE,
    shunt_convention: Annotated[str | None, Field(description="并联功率符号约定；省略时从数据推断")] = None,
) -> tuple[dict[str, Any], list[str]]:
    """根据全部潮流结果表检查全模型 P/Q 平衡，返回（平衡报告、数据问题）。

    delta = 发电 - 负荷 ± 并联功率 - 支路两端功率之和；
    tolerance = max(绝对容差, 相对容差 × 全模型功率规模)，单位为 MW/Mvar。
    不读取拓扑，不识别元件类型，不判断孤岛或失供。空支路表按无支路计算；
    仅校验提供的表格，无法据此证明平台未遗漏母线或支路。
    表格结构、必需功率字段或符号约定无法确认时不评估，不把缺失值当零。
    """
    _static_validate_thresholds(abs_tolerance=abs_tolerance, relative_tolerance=relative_tolerance)
    _static_validate_shunt_convention(shunt_convention)
    rows, issues = _static_tables(bus_tables, "bus")
    branches, branch_issues = _static_tables(branch_tables, "branch")
    issues.extend(branch_issues)
    if not rows:
        issues.append("没有可用母线结果，无法检查全模型功率平衡")
    # 空表同样校验必需功率列，不能因没有数据就掩盖格式错误。
    for identity, tables, fields in (
        ("bus", bus_tables, ("pgen/mw", "qgen/mvar", "pload/mw", "qload/mvar", "pshunt/mw", "qshunt/mvar")),
        ("branch", branch_tables, ("pij/mw", "qij/mvar", "pji/mw", "qji/mvar")),
    ):
        for table in tables:
            names = {_static_column(column.get("name", ""))
                     for column in table.get("data", {}).get("columns", [])}
            missing = set(fields) - names
            if missing:
                issues.append(f"{identity} 表缺少功率结果列: {', '.join(sorted(missing))}")
    for identity, values, fields in (
        ("bus", rows, ("pgen/mw", "qgen/mvar", "pload/mw", "qload/mvar", "pshunt/mw", "qshunt/mvar")),
        ("branch", branches, ("pij/mw", "qij/mvar", "pji/mw", "qji/mvar")),
    ):
        for row in values:
            for field in fields:
                try:
                    _static_number(row[field])
                except (KeyError, TypeError, ValueError, OverflowError):
                    issues.append(f"{identity} {row[identity]} 的功率结果缺失或无效: {field}")
    convention, convention_basis = _static_infer_shunt_convention(
        rows, branches, shunt_convention) if not issues else (shunt_convention, "not_evaluated")
    balance: dict[str, Any] = {"status": "not_evaluated", "scope": "whole_model",
                               "bus_count": len(rows), "branch_count": len(branches),
                               "abs_tolerance": abs_tolerance, "relative_tolerance": relative_tolerance,
                               "tolerance_basis": "engineering_screening",
                               "shunt_convention": convention, "shunt_convention_basis": convention_basis}
    if not issues and convention is None:
        issues.append("并联功率符号未确认，无法检查全模型功率平衡")
    if issues:
        balance["reason"] = "；".join(issues)
        return balance, issues
    sign = -1 if convention == "positive_consumption" else 1
    for axis, unit in (("p", "mw"), ("q", "mvar")):
        gen = [_static_number(row[f"{axis}gen/{unit}"]) for row in rows]
        load = [_static_number(row[f"{axis}load/{unit}"]) for row in rows]
        shunt = [_static_number(row[f"{axis}shunt/{unit}"]) for row in rows]
        net = math.fsum(_static_number(row[f"{axis}{end}/{unit}"])
                        for row in branches for end in ("ij", "ji"))
        delta = math.fsum([*gen, *(-value for value in load), *(sign * value for value in shunt), -net])
        scale = max(math.fsum(abs(value) for value in gen), math.fsum(abs(value) for value in load),
                    math.fsum(abs(value) for value in shunt))
        tolerance = max(abs_tolerance, relative_tolerance * scale)
        balance.update({f"generation_{axis}_{unit}": math.fsum(gen), f"load_{axis}_{unit}": math.fsum(load),
                        f"shunt_{axis}_{unit}": math.fsum(shunt), f"branch_net_{axis}_{unit}": net,
                        f"delta_{axis}_{unit}": delta, f"tolerance_{axis}_{unit}": tolerance,
                        f"{axis}_ok": abs(delta) <= tolerance})
    balance["status"] = "passed" if balance["p_ok"] and balance["q_ok"] else "failed"
    balance["loss_rate"] = balance["branch_net_p_mw"] / balance["load_p_mw"] if balance["load_p_mw"] > 0 else None
    return balance, issues


def analyze_losses(
    usable_branches: Annotated[list[dict[str, Any]], Field(description="已校验且可用于损耗分析的支路结果行")],
    balance: Annotated[dict[str, Any], Field(description="analyze_power_balance 返回的全模型功率平衡报告")],
    *,
    loss_rate_warning: Annotated[float, Field(description="有功损耗与负荷比值的经验告警阈值，仅告警")] = LOSS_RATE_WARNING_THRESHOLD,
    negative_loss_tolerance: Annotated[float, Field(description="负有功损耗和损耗字段一致性检查的数值容差")] = BRANCH_LOSS_TOLERANCE,
) -> tuple[dict[str, Any], list[str]]:
    """检查损耗和字段一致性，返回（损耗报告、数据问题）。

    Pij/Pji 均以流入支路为正，相加得到有功损耗；Q 同理得到净无功消耗。
    Q 可因线路电容为负；损耗/负荷超过经验值仅告警，不使功率平衡失败。
    """
    issues: list[str] = []
    losses: dict[str, Any] = {"status": "passed", "warnings": [], "negative_branches": [],
                              "loss_rate": None, "warning_threshold": loss_rate_warning,
                              "branches": []}
    for row in usable_branches:
        p = math.fsum((_static_number(row["pij/mw"]), _static_number(row["pji/mw"])))
        q = math.fsum((_static_number(row["qij/mvar"]), _static_number(row["qji/mvar"])))
        losses["branches"].append({"branch": row["branch"], "p_loss_mw": p, "q_net_consumption_mvar": q})
        if p < -negative_loss_tolerance:
            losses["negative_branches"].append(row["branch"])
        for field, computed in (("ploss/mw", p), ("qloss/mvar", q)):
            if field in row:
                try:
                    if abs(_static_number(row[field]) - computed) > negative_loss_tolerance:
                        issues.append(f"支路损耗字段与两端功率不一致: {row['branch']} {field}")
                except (TypeError, ValueError):
                    issues.append(f"支路损耗字段无效: {row['branch']} {field}")

    # 适配全模型平衡报告；损耗逐支路检查仍使用已有的支路校验结果。
    complete = (balance["status"] in {"passed", "failed"}
                and len(usable_branches) == balance["branch_count"])
    losses["aggregation_complete"] = complete
    if complete:
        rate = balance["loss_rate"]
        if rate is not None and rate > loss_rate_warning:
            losses["warnings"].append(f"全模型损耗/负荷 {rate:.2%} 超过经验告警值 {loss_rate_warning:.2%}")
        demand = balance["load_p_mw"]
        loss = balance["branch_net_p_mw"]
        if loss > demand and (loss > 0 or demand > 0):
            losses["warnings"].append(
                f"全模型有功损耗 {loss:.6g} MW 超过负荷 {demand:.6g} MW，疑似数据/模型异常")
        losses.update(p_loss_mw=loss, q_net_consumption_mvar=balance["branch_net_q_mvar"],
                      loss_rate=rate)
    if losses["negative_branches"]:
        losses["status"] = "failed"
    elif issues:
        losses["status"] = "needs_review"
    elif not complete or balance["status"] == "not_evaluated":
        losses["status"] = "not_evaluated"
    elif losses["warnings"]:
        losses["status"] = "warning"
    return losses, issues


def _static_validate_thresholds(**thresholds: float) -> None:
    """各阈值必须是有限非负数；在提交潮流前也调用，避免无效配置浪费计算。"""
    for name, value in thresholds.items():
        if _static_number(value) < 0:
            raise ValueError(f"{name} 不能为负")


def _static_validate_shunt_convention(value: str | None) -> None:
    if value not in {None, "positive_consumption", "positive_injection"}:
        raise ValueError("shunt_convention 应为 None、positive_consumption 或 positive_injection")


def analyze_convergence(
    logs: Annotated[dict[str, Any], Field(description="静态日志诊断字典，包含求解成功标志及错误和告警")],
) -> dict[str, Any]:
    """根据平台日志确认潮流求解成功；缺少成功标志或存在错误日志时不判通过。"""
    solved = bool(logs.get("is_solved"))
    errors = list(logs.get("errors", []))
    status = "passed" if solved and not errors else "needs_review"
    return {"status": status, "solved": solved, "basis": "platform_solved_marker",
            "errors": errors, "warnings": list(logs.get("warnings", []))}


def analyze_snapshot(
    snapshot: Annotated[dict[str, Any], Field(description="包含完整潮流结果表、日志及场景信息的离线快照")],
    *,
    baseline_snapshot: Annotated[dict[str, Any] | None, Field(description="故障前潮流快照；故障后分析用于比较母线及母线汇总负荷")] = None,
    zero_power_tolerance: Annotated[float, Field(description="负荷 P/Q 判零绝对容差，分别为 MW/Mvar")] = ZERO_LOAD_POWER_TOLERANCE,
    abs_tolerance: Annotated[float, Field(description="功率平衡绝对经验容差，有功 MW、无功 Mvar")] = POWER_BALANCE_ABS_TOLERANCE,
    relative_tolerance: Annotated[float, Field(description="功率平衡相对经验容差")] = POWER_BALANCE_REL_TOLERANCE,
    loss_rate_warning: Annotated[float, Field(description="有功损耗与负荷比值的经验告警阈值，仅告警")] = LOSS_RATE_WARNING_THRESHOLD,
    negative_loss_tolerance: Annotated[float, Field(description="负有功损耗和损耗字段一致性检查的数值容差")] = BRANCH_LOSS_TOLERANCE,
) -> dict[str, Any]:
    """协调各项静态检查并汇总报告。

    电压、孤岛/失供、全模型功率平衡、损耗分别由独立函数完成。
    所有判据只使用结果表和日志；疑似孤岛或失负荷比较需要故障前结果。
    不访问拓扑或元件白名单，不宣称完整电气岛识别或失供量统计。
    总体通过仅覆盖这些项目，跳过项目仍列在 not_evaluated 中。
    """
    _static_validate_thresholds(abs_tolerance=abs_tolerance, relative_tolerance=relative_tolerance,
                         loss_rate_warning=loss_rate_warning,
                         negative_loss_tolerance=negative_loss_tolerance,
                         zero_power_tolerance=zero_power_tolerance)
    _static_validate_shunt_convention(snapshot.get("shunt_convention"))
    data = prepare_analysis_data(snapshot, baseline_snapshot=baseline_snapshot)
    convergence = analyze_convergence(data["logs"])
    island_check, island_issues = analyze_islands(data, zero_power_tolerance=zero_power_tolerance)
    voltage = analyze_voltage(data)
    branch_by_key, branch_issues = _static_prepare_branches(data)
    usable_branches = list(branch_by_key.values())
    balance, balance_issues = analyze_power_balance(
        snapshot.get("bus_tables") or [], snapshot.get("branch_tables") or [], abs_tolerance=abs_tolerance,
        relative_tolerance=relative_tolerance, shunt_convention=snapshot.get("shunt_convention"))
    losses, loss_issues = analyze_losses(
        usable_branches, balance, loss_rate_warning=loss_rate_warning,
        negative_loss_tolerance=negative_loss_tolerance)
    voltage_issues = [f"母线电压结果无效: {key}" for key in voltage["invalid"]]
    issues = list(dict.fromkeys([*data["issues"], *island_issues, *branch_issues, *voltage_issues,
                                 *balance_issues, *loss_issues]))
    checks = [convergence["status"], voltage["status"], island_check["status"],
              balance["status"], losses["status"]]
    # 明确失败优先；没有失败但存在缺数据/未评估项时，整体结论为待复核。
    status = "failed" if "failed" in checks else "needs_review" if issues or any(
        x in {"needs_review", "not_evaluated"} for x in checks) else "passed"
    context = data["context"]
    return {"schema_version": 1, "context": context, "analysis_scope": "static_convergence_voltage_islands_balance_losses",
            "conclusion_scope": "已执行的静态检查；基准工况结果不能作为故障后结论，未评估项不代表通过",
            "status": status, "executed_checks_pass": True if status == "passed" else False if status == "failed" else None,
            "not_evaluated": ["line_overload", "transformer_overload", "generator_pq_limits", "dynamic_stability",
                              "exact_island_topology", "lost_load_quantification"],
            "data_check": {"status": "needs_review" if issues else "passed", "issues": issues},
            "convergence_check": convergence, "voltage_check": voltage,
            "island_check": island_check, "balance_check": balance, "loss_check": losses}


def _static_check_summary(report: dict[str, Any]) -> dict[str, Any]:
    """通过项仅给状态，异常项投影原因及相关证据，不复制正常数据。"""
    messages = {
        "passed": "通过", "failed": "不通过", "needs_review": "待复核",
        "not_evaluated": "未评估", "warning": "通过，存在告警",
    }
    checks = {}
    for key, name in (
        ("convergence_check", "convergence"), ("voltage_check", "voltage"),
        ("island_check", "island_or_load_loss"), ("balance_check", "power_balance"),
        ("loss_check", "losses"),
    ):
        check = report.get(key) or {}
        status = check.get("status", "not_evaluated")
        entry = {"status": status}
        checks[name] = entry
        if status == "passed":
            continue
        default_messages = {
            "voltage": "母线电压越限" if check.get("violations") else "母线电压数据不足或无效",
            "convergence": "潮流未确认求解成功或存在错误日志",
            "power_balance": "全模型功率平衡检查未通过或无法评估",
            "losses": "支路损耗检查存在异常或无法完整评估",
        }
        entry["message"] = check.get("message") or check.get("reason") or default_messages.get(name, messages.get(status, "待复核"))
        fields = {
            "voltage": ("limits_pu", "violations", "invalid"),
            "convergence": ("errors", "warnings", "solved"),
            "island_or_load_loss": ("missing_bus_keys", "zeroed_loads", "reason"),
            "power_balance": ("delta_p_mw", "delta_q_mvar", "tolerance_p_mw", "tolerance_q_mvar", "p_ok", "q_ok"),
            "losses": ("warnings", "negative_branches", "loss_rate", "warning_threshold", "aggregation_complete"),
        }
        for field in fields[name]:
            value = check.get(field)
            if value is not None and value != [] and value != "":
                entry[field] = copy.deepcopy(value)
        if name == "island_or_load_loss":
            logs = (check.get("log_diagnostics") or {}).get("isolation_messages")
            if logs:
                entry["isolation_messages"] = list(logs)
        if name == "losses" and check.get("negative_branches"):
            entry["branches"] = [copy.deepcopy(row) for row in check.get("branches", [])
                                 if row["branch"] in check["negative_branches"]]
        if status in {"needs_review", "not_evaluated"} and not check.get("reason"):
            issues = (report.get("data_check") or {}).get("issues")
            if issues:
                entry["data_issues"] = list(issues)
    return checks
