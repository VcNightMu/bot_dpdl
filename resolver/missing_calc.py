# 日期: 2026-12-01
# 开发者: 橘雪莉
# 功能摘要: 从原始记录推导「关卡×难度」未通关情况（#未通关 与排查报表共用口径）
# 模型: deepseek-flash

"""从原始记录推导「关卡×难度」的未通关情况。

口径与 `docs/missing_report_collect.py` 完全一致：

1. **分母**：每个关卡算普通 1 个；`has_challenge` 的关卡再加突袭 1 个。
2. **排除**：
   - 教学关（代号含 `-TR-`）与剧情关（含 `-P-`）—— 本来就不会有记录
   - `resolver.special_levels` 里的特殊关卡（固定编队/剧情演绎/0 人地图等）
3. **突袭记录可视为同关的普通记录**：过了突袭即等于过了普通
   （反向不成立：有普通记录不代表突袭过了）。

为什么不用 wiki 的 `/bot/uncleared`：该接口每个关卡只返回一个 difficulty 标记
（有突袭的关卡永远给 `challenge`），无法区分「普通和突袭都没过」与「只差其一」。
自己从原始记录算可以精确保留两个维度，代价是一次 `search-records` 多取些数据。
"""
from __future__ import annotations

from typing import Any, Iterable

from resolver.special_levels import (
    CHALLENGE_ONLY_FIXED,
    is_excluded_level,
    normalize_operation,
)

NORMAL = "normal"
CHALLENGE = "challenge"


def is_noncombat(operation: str) -> bool:
    """教学关 / 剧情关：不可能有记录。"""
    u = normalize_operation(operation)
    return "-TR-" in u or u.startswith("TR-") or "-P-" in u or u.startswith("P-")


def build_eligible(operations: Iterable[tuple[str, str, bool]]) -> dict[tuple[str, str, str], str]:
    """构建「可提交槽位」表。

    operations: 可迭代的 (operation, cn_name, has_challenge)。

    返回 {(关卡代号大写, 中文名, 难度): 中文名}，按输入顺序插入
    （保证同一个关卡的普通、突袭相邻排列）。

    ⚠️ 必须把 cn_name 纳入标识：剿灭作战的 operation 是**地区名**
    （乌萨斯/炎国…），同一个代号对应多张地图；只按 operation 去重会把
    同地区的关卡坍缩成一个槽位（曾导致 `#未通关 剿灭` 只报 5 条）。
    """
    eligible: dict[tuple[str, str, str], str] = {}
    for operation, cn_name, has_challenge in operations:
        if is_noncombat(operation) or is_excluded_level(operation):
            continue
        op = normalize_operation(operation)
        cn = (cn_name or "").strip()
        eligible[(op, cn, NORMAL)] = cn
        # 仅突袭为固定干员的关卡：普通仍可打，只排除突袭槽位
        if has_challenge and op not in CHALLENGE_ONLY_FIXED:
            eligible[(op, cn, CHALLENGE)] = cn
    return eligible


def _field(record: Any, name: str) -> Any:
    """兼容 BotRecord 数据类、原始 dict（含 camelCase 键）。"""
    if isinstance(record, dict):
        if name in record:
            return record[name]
        camel = {"operation_type": "operationType"}.get(name, name)
        return record.get(camel)
    return getattr(record, name, None)


def covered_pairs(records: Iterable[Any]) -> set[tuple[str, str, str]]:
    """把记录列表转成 {(关卡, 中文名, 难度)} 集合（有记录 = 该槽位已通关）。"""
    pairs: set[tuple[str, str, str]] = set()
    for rec in records:
        op = normalize_operation(_field(rec, "operation") or "")
        if not op:
            continue
        cn = (_field(rec, "cn_name") or "").strip()
        raw = (_field(rec, "operation_type") or NORMAL)
        diff = CHALLENGE if str(raw).lower() == CHALLENGE else NORMAL
        pairs.add((op, cn, diff))
    return pairs


def compute_missing(
    eligible: dict[tuple[str, str, str], str],
    records: Iterable[Any],
) -> list[dict[str, str]]:
    """计算未通关的「关卡×难度」，按 eligible 的插入顺序返回。

    返回 [{"operation", "cn_name", "difficulty"}, ...]
    """
    covered = covered_pairs(records)

    # 突袭记录可视为同关的普通记录（同一 (代号, 中文名) 才算同关）
    effective = set(covered)
    for op, cn, diff in covered:
        if diff == CHALLENGE and (op, cn, NORMAL) in eligible:
            effective.add((op, cn, NORMAL))

    return [
        {"operation": op, "cn_name": cn, "difficulty": diff}
        for (op, cn, diff) in eligible
        if (op, cn, diff) not in effective
    ]


def count_slots(missing: Iterable[dict[str, str]]) -> tuple[int, int, int]:
    """统计 (关卡数, 普通缺口, 突袭缺口)。"""
    items = list(missing)
    levels = len({(it["operation"], it.get("cn_name", "")) for it in items})
    normal = sum(1 for it in items if it["difficulty"] == NORMAL)
    challenge = sum(1 for it in items if it["difficulty"] == CHALLENGE)
    return levels, normal, challenge
