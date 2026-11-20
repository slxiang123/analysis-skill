"""读取 CloudPSS 当前顶层拓扑的元件类型、元件定义和实例结构，供 N-1 workflow 选取 RID 和参数键。

用工作区虚拟环境运行 probe_model.py --cloudpss-model model/<owner>/<project> --output results/model_probe.json。
省略 --output 时向 stdout 写 JSON，探查状态写 stderr。每个不同的 definition RID 只查询一次。
连接配置取自环境变量，可从工作区 .env 补齐。仓库 tools 入口兼容从其他目录调用时读取仓库 .env。
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import redirect_stdout
import json
import os
import sys
from pathlib import Path
from typing import Any

import cloudpss
from cloudpss.utils import graphql_request
from dotenv import load_dotenv


def fetch_component_details_by_rid(rid: str, *, api_url: str, token: str) -> dict[str, Any]:
    """只读查询元件定义，完整保留参数分组、说明、条件、单位和引脚。"""
    if not isinstance(rid, str) or not rid.strip():
        raise ValueError("rid 必须是非空字符串")
    query = """
    query t($rid: ResourceId!) {
        model(input: {rid: $rid}) {
            description name rid
            revision { hash graphic parameters pins documentation }
        }
    }
    """
    with open(os.devnull, "w", encoding="utf-8") as quiet, redirect_stdout(quiet):
        response = graphql_request(query, {"rid": rid}, baseUrl=api_url, token=token)
    if not isinstance(response, dict) or response.get("errors"):
        raise RuntimeError(f"获取元件定义失败：{rid}（GraphQL 返回错误）")
    data = response.get("data")
    model = data.get("model") if isinstance(data, dict) else None
    revision = model.get("revision") if isinstance(model, dict) else None
    if (
        not isinstance(model, dict) or model.get("rid") != rid
        or not isinstance(revision, dict)
        or not isinstance(revision.get("parameters"), list)
        or not isinstance(revision.get("pins"), list)
    ):
        raise RuntimeError(f"元件定义不可访问或数据不完整：{rid}")
    return model


def _key_counts(members: list[dict[str, Any]], field: str) -> dict[str, int]:
    """统计含有每个键的实例数，保留只在部分实例上出现的接口。"""
    counts: Counter[str] = Counter()
    for member in members:
        values = member[field]
        if isinstance(values, dict):
            counts.update(values.keys())
    return dict(counts)


def main(
    cloudpss_model: str, *, output: str | None = None,
    token_env: str = "SIMSTUDIO_TOKEN", api_url_env: str = "CLOUDPSS_API_URL",
) -> dict[str, Any]:
    """拉取一次模型并保存全部有 definition 的实例，每个唯一 RID 查询一次。"""
    parts = cloudpss_model.split("/")
    if len(parts) != 3 or parts[0] != "model" or not all(parts[1:]):
        raise ValueError("模型路径必须为 model/{username}/{project_key}")
    script_dir = Path(__file__).resolve().parent
    env_dir = script_dir.parent if script_dir.name == "tools" else Path.cwd()
    load_dotenv(env_dir / ".env", override=False)
    token = os.getenv(token_env) or os.getenv("SIMSTUDIO_TOKEN") or os.getenv("CLOUDPSS_TOKEN")
    if not token:
        raise RuntimeError(f"缺少连接令牌，请检查 {token_env}、SIMSTUDIO_TOKEN 或 CLOUDPSS_TOKEN")
    api_url = os.getenv(api_url_env) or os.getenv("CLOUDPSS_API_URL") or "https://cloudpss.net/"
    # SDK 的 HTTP / GraphQL 错误路径会向 stdout 打印原始服务端响应。
    with open(os.devnull, "w", encoding="utf-8") as quiet, redirect_stdout(quiet):
        try:
            project = cloudpss.Model.fetch(cloudpss_model, baseUrl=api_url, token=token)
        except Exception as error:
            raise RuntimeError(f"获取模型 {cloudpss_model} 失败（{type(error).__name__}）") from None

    grouped: dict[str, list[dict[str, str]]] = {}
    instances: dict[str, dict[str, Any]] = {}
    for key, component in project.getAllComponents().items():
        rid = getattr(component, "definition", None)
        # 连接线等没有 definition 的图形对象不进入元件清单。
        if rid is None:
            continue
        if not isinstance(rid, str) or not rid.strip():
            raise ValueError(f"元件 {key} 的 definition 不是有效 RID")
        label = getattr(component, "label", "")
        grouped.setdefault(rid, []).append({"key": key, "label": label})
        instances[key] = {
            "key": key, "label": label, "definition": rid,
            "args": getattr(component, "args", None), "pins": getattr(component, "pins", None),
        }

    details, errors, type_summary = {}, {}, {}
    for rid, members in grouped.items():
        try:
            details[rid] = fetch_component_details_by_rid(rid, api_url=api_url, token=token)
        except Exception as error:
            # 定义查询失败时仍保留该类型的实例证据，供智能体核实。
            errors[rid] = f"{type(error).__name__}: 定义获取失败，需进一步核实"

        observed = [instances[member["key"]] for member in members]
        type_summary[rid] = {
            "name": details.get(rid, {}).get("name"),
            "instance_count": len(observed),
            "arg_key_counts": _key_counts(observed, "args"),
            "pin_key_counts": _key_counts(observed, "pins"),
        }

    result = {
        "model": cloudpss_model,
        "model_revision": getattr(getattr(project, "revision", None), "hash", None),
        "type_summary": type_summary,
        "components_by_definition": grouped,
        "definitions": details,
        "definition_errors": errors,
        "instances": instances,
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if output:
        output_path = Path(output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
    else:
        print(text)
    print(f"探查到 {len(grouped)} 类、{len(instances)} 个实例，{len(errors)} 项定义查询失败。",
          file=sys.stderr, flush=True)
    print("=== N-1 模型探查完成 ===", file=sys.stderr, flush=True)
    return result


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloudpss-model", required=True)
    parser.add_argument("--output", help="可选，本地 UTF-8 JSON 文件路径")
    parser.add_argument("--token-env", default="SIMSTUDIO_TOKEN", help="部署使用的令牌环境变量名")
    parser.add_argument("--api-url-env", default="CLOUDPSS_API_URL", help="部署使用的 API 地址环境变量名")
    args = parser.parse_args()
    main(args.cloudpss_model, output=args.output, token_env=args.token_env, api_url_env=args.api_url_env)
