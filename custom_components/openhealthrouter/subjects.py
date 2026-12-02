"""测量者登记：subjectRef 只使用本地内部 ID。

姓名、手机号、邮箱等可识别个人的值不得作为 subjectRef。未显式登记时，
从已有映射里接受格式合法的本地 ID，再退回唯一默认项。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

DEFAULT_SUBJECT = "subject_local_1"

# 2-64 字符：小写字母/数字开头，只含小写字母、数字、下划线、点、连字符。
_SUBJECT_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{1,63}")


def validate_subject_ref(value: str) -> str | None:
    """校验登记项；通过返回 None，失败返回表单错误键。"""
    ref = value.strip()
    if not _SUBJECT_RE.fullmatch(ref):
        return "subject_invalid"
    # 纯数字 11 位以上通常是手机号、证件号或设备号，一律不接受。
    if ref.isdigit() and len(ref) >= 11:
        return "subject_looks_personal"
    return None


def _clean(options: Mapping[str, Any]) -> list[str]:
    raw = options.get("subjects")
    if isinstance(raw, list):
        candidates: Iterable[Any] = raw
    else:
        # 升级兼容：旧配置没有登记表时，把映射里格式合法的本地 ID 视为已登记。
        candidates = [
            item.get("subject_ref")
            for item in options.get("mappings", [])
            if isinstance(item, dict)
        ]
    refs = [
        str(item).strip()
        for item in candidates
        if isinstance(item, str) and validate_subject_ref(str(item)) is None
    ]
    return list(dict.fromkeys(refs))


def registered_subjects(options: Mapping[str, Any]) -> list[str]:
    """已登记测量者列表；至少返回一个默认项。"""
    return _clean(options) or [DEFAULT_SUBJECT]
