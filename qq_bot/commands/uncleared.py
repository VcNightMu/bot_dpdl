# 日期: 2026-06-01
# 开发者: 橘雪莉
# 功能: #未通关指令 - 按活动名和流派查询未通关关卡，支持缩写查询
# 模型: mimo/mimo-v2.5

"""#未通关 指令 - 查未通关关卡

数据来源：`/bot/search-records` 拉取该活动的全部记录，本地按「关卡×难度」计算，
口径与每日排查报表一致（见 `resolver/missing_calc.py`）。

为什么不用 wiki 的 `/bot/uncleared`：该接口每个关卡只返回一个 difficulty 标记
（有突袭的关卡永远给 `challenge`），无法区分「普通和突袭都没过」与「只差其一」。
自己从原始记录算可以精确到两个维度。

请求成本：单个活动通常 **1 次** `search-records`（记录超 80 条自动翻页，
最多 8 页）；聚合活动（如剿灭）按子活动各 1 次。
"""
import logging
import re

from api_client import WikiClient
from resolver.command_args import parse_episode_category
from resolver.episode import resolve_aggregate_episodes
from resolver.episode_short import resolve_episode_short, format_episode_choices
from resolver.missing_calc import build_eligible, compute_missing
from resolver.special_levels import is_excluded_episode
from formatter.uncleared import format_uncleared
from config import config

logger = logging.getLogger(__name__)

# search-records 单页固定 80 条；实测活动记录最多 133 条，留足余量
MAX_PAGES = 8


async def _fetch_records(client: WikiClient, episode: str, category: str):
    """拉取某活动在某流派下的全部记录（自动翻页）。"""
    return await client.search_records(
        conditions=[
            {"field": "episode", "value": episode},
            {"field": "category", "value": category},
        ],
        fetch_all=True,
        max_pages=MAX_PAGES,
    )


async def handle_uncleared(
    match: re.Match,
    group_id: int,
    user_id: int,
    operation_index: dict | None = None,
) -> str:
    """
    处理 #未通关 指令
    格式: #未通关 <活动名> <流派>
    示例: #未通关 惊霆无声 四星队
    支持缩写查询: #未通关 SV 四星队
    """
    args = match.group(1).strip()

    # 解析参数：活动名 + 流派
    # （活动名可能含空格，交给 parse_episode_category 处理）
    parsed = parse_episode_category(args, "#未通关 <活动名> <流派>")
    if parsed.error:
        return parsed.error

    episode_input = parsed.episode
    category = parsed.category

    # 解析活动名：聚合活动（如"剿灭"→多个 episode）> 缩写 > 原样
    episodes = resolve_aggregate_episodes(episode_input)
    is_aggregate = bool(episodes)
    if not is_aggregate:
        short_result = resolve_episode_short(episode_input)
        if short_result:
            _, names = short_result
            if len(names) > 1:
                # 缩写对应多个活动，提示用户选择
                return format_episode_choices(names, "#未通关")
            episodes = [names[0]]
        else:
            episodes = [episode_input]

    # 整块排除的特殊玩法活动（多队编成/特殊规则等），不统计未通关
    episodes = [ep for ep in episodes if not is_excluded_episode(ep)]
    if not episodes:
        return f"ℹ️ {episode_input} 属于特殊玩法，不做未通关统计。"

    if not operation_index or not operation_index.get("by_episode"):
        logger.warning("#未通关: 关卡索引不可用（缺少 by_episode）")
        return "查询失败（关卡索引未就绪），请稍后重试"

    display = episode_input if is_aggregate else episodes[0]
    logger.info("#未通关指令: episodes=%s, category=%s", episodes, category)

    missing: list[dict] = []
    try:
        async with WikiClient(base_url=config.wiki_base_url, token=config.wiki_api_token) as client:
            for ep in episodes:
                ops = operation_index["by_episode"].get(ep)
                if not ops:
                    return f"未找到活动「{ep}」，请检查活动名"
                eligible = build_eligible(
                    (o.get("operation", ""), o.get("cn_name", ""),
                     o.get("has_challenge", False))
                    for o in ops
                )
                result = await _fetch_records(client, ep, category)
                missing.extend(compute_missing(eligible, result.records))
    except Exception as e:
        logger.error(f"查询未通关关卡失败: {e}", exc_info=True)
        return "查询失败，请稍后重试"

    # 聚合查询跨活动去重（同一关卡只保留一条）
    # Key 用 (代号, 中文名, 难度)：剿灭作战的 operation 是地区名，多张图共用
    if is_aggregate:
        seen: set[tuple[str, str, str]] = set()
        deduped: list[dict] = []
        for item in missing:
            key = (item["operation"].upper(), item.get("cn_name", ""),
                   item["difficulty"])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        missing = deduped

    return format_uncleared(display, category, missing, operation_index)
