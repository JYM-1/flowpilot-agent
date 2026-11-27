from __future__ import annotations

import copy
import re
from typing import Any

from app.workflow.state import StepState

REF_PATTERN = re.compile(
    r"\{\{\s*steps\.([A-Za-z0-9_\-]+)\.result((?:\.[A-Za-z0-9_\-]+)*)\s*\}\}"
)


class ReferenceResolutionError(ValueError):
    pass


def _lookup(step: StepState | None, step_id: str, path: str) -> Any:
    if step is None:
        raise ReferenceResolutionError(f"引用的步骤不存在: {step_id}")
    current: Any = step.get("result")
    if current is None:
        raise ReferenceResolutionError(f"步骤 {step_id} 还没有可用的结果")
    for part in [item for item in path.strip(".").split(".") if item]:
        if isinstance(current, dict):
            if part not in current:
                raise ReferenceResolutionError(f"步骤 {step_id} 的结果缺少字段: {part}")
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            if index >= len(current):
                raise ReferenceResolutionError(f"步骤 {step_id} 的结果索引越界: {part}")
            current = current[index]
        else:
            raise ReferenceResolutionError(
                f"无法解析引用 steps.{step_id}.result.{path}"
            )
        if current is None:
            raise ReferenceResolutionError(f"步骤 {step_id} 的结果字段为空: {path}")
    return current


def resolve_value(value: Any, steps_by_id: dict[str, StepState]) -> Any:
    if isinstance(value, str):
        match = REF_PATTERN.fullmatch(value.strip())
        if match is not None:
            step_id, path = match.groups()
            return copy.deepcopy(_lookup(steps_by_id.get(step_id), step_id, path))

        def replace(match: re.Match[str]) -> str:
            step_id, path = match.groups()
            return str(_lookup(steps_by_id.get(step_id), step_id, path))

        return REF_PATTERN.sub(replace, value)
    if isinstance(value, dict):
        return {key: resolve_value(item, steps_by_id) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_value(item, steps_by_id) for item in value]
    return value


def resolve_args(args: dict[str, Any], steps: list[StepState]) -> dict[str, Any]:
    steps_by_id = {step["id"]: step for step in steps}
    resolved = resolve_value(args, steps_by_id)
    if not isinstance(resolved, dict):
        raise ReferenceResolutionError("解析后的参数不是对象")
    return resolved
