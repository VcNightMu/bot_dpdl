# 日期: 2026-06-01
# 开发者: 橘雪莉
# 功能: uncleared.py 单元测试 - 验证 #未通关 的「关卡×难度」自算逻辑
# 模型: mimo/mimo-v2.5


import sys as _sys
from pathlib import Path as _Path

# 仓库根：由本文件位置推导，保证在任意路径/任意机器都能从当前仓库导入
_REPO_ROOT = _Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_REPO_ROOT))

"""qq_bot/commands/uncleared.py + resolver/missing_calc.py 单元测试"""

import re
from dataclasses import dataclass, field

import pytest
from unittest.mock import AsyncMock, patch

from api_client.models import BotRecord
from qq_bot.commands.uncleared import handle_uncleared
from resolver.missing_calc import (
    build_eligible,
    compute_missing,
    count_slots,
    is_noncombat,
)


# --- 测试用数据 ---

def rec(op: str, diff: str = "normal", cn: str = "") -> BotRecord:
    return BotRecord(operation=op, operation_type=diff, cn_name=cn)


@dataclass
class MockSearchResult:
    records: list = field(default_factory=list)
    count: int = 0
    count_valid: int = 0

    def __post_init__(self):
        self.count = self.count or len(self.records)
        self.count_valid = self.count_valid or self.count


def make_match(text: str):
    return re.match(r"^#未通关\s+(.+)", text)


def op(op_name, cn, has_challenge):
    return {"operation": op_name, "cn_name": cn, "has_challenge": has_challenge,
            "episode": "", "story": ""}


# 惊霆无声：12-1 有突袭、H12-1 无突袭、TR-22 教学关
INDEX = {
    "by_operation": {
        "12-1": {"has_challenge": True},
        "H12-1": {"has_challenge": False},
    },
    "by_episode": {
        "惊霆无声": [
            op("12-1", "静候驾临", True),
            op("H12-1", "惊霆行动-1", False),
            op("TR-22", "明辨是非", False),
        ],
        "长期委托": [op("乌萨斯", "切尔诺伯格", False)],
        "轮换委托": [op("玻利瓦尔", "多索雷斯换水口", False)],
        "揭幕者们": [op("PV-SP-1", "试演烟花秀", False), op("PV-1", "失途", False)],
    },
}


def mock_client(records=None, side_effect=None):
    inst = AsyncMock()
    if side_effect is not None:
        inst.search_records = AsyncMock(side_effect=side_effect)
    else:
        inst.search_records = AsyncMock(return_value=MockSearchResult(list(records or [])))
    inst.__aenter__ = AsyncMock(return_value=inst)
    inst.__aexit__ = AsyncMock(return_value=False)
    return inst


class TestArgumentParsing:
    @pytest.mark.asyncio
    async def test_missing_category(self):
        result = await handle_uncleared(make_match("#未通关 惊霆无声"), 1, 1)
        assert "流派" in result

    @pytest.mark.asyncio
    async def test_invalid_category(self):
        with patch("resolver.command_args.normalize_category", return_value=None):
            result = await handle_uncleared(
                make_match("#未通关 惊霆无声 不存在的流派"), 1, 1)
        assert "未找到流派" in result

    @pytest.mark.asyncio
    async def test_extra_arg_rejected(self):
        result = await handle_uncleared(
            make_match("#未通关 惊霆无声 四星队 extra"), 1, 1)
        assert "应为数字" in result or "无法识别" in result or "格式错误" in result


class TestQuery:
    @pytest.mark.asyncio
    async def test_episode_with_space(self):
        """活动名含空格时完整传给 search-records"""
        client = mock_client([])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            with patch("qq_bot.commands.uncleared.format_uncleared", return_value="ok"):
                await handle_uncleared(
                    make_match("#未通关 矢量突破#2 巫术之夜 四星队"), 1, 1,
                    operation_index={"by_episode": {
                        "矢量突破#2 巫术之夜": [op("V2-1", "某关", False)]},
                        "by_operation": {}})
            cond = client.search_records.call_args.kwargs["conditions"]
            assert cond[0]["value"] == "矢量突破#2 巫术之夜"
            assert cond[1]["value"] == "四星队"

    @pytest.mark.asyncio
    async def test_successful_query(self):
        client = mock_client([rec("12-1", "challenge", "静候驾临")])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=INDEX)
        assert "惊霆无声" in result
        assert "12-1" in result

    @pytest.mark.asyncio
    async def test_both_difficulties_shown(self):
        """普通和突袭都没过 → 两行都显示（这是本次改动的核心）"""
        client = mock_client([])  # 无任何记录
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=INDEX)
        assert "[普通]" in result
        assert "[突袭]" in result
        # 12-1 普通 + 12-1 突袭 + H12-1 普通 = 3 条
        assert "3个" in result

    @pytest.mark.asyncio
    async def test_challenge_covers_normal(self):
        """突袭有记录 → 该关普通也算过，只不该再出现在普通行"""
        client = mock_client([rec("12-1", "challenge", "静候驾临"),
                              rec("H12-1", "normal", "惊霆行动-1")])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=INDEX)
        assert "已通关" in result

    @pytest.mark.asyncio
    async def test_teaching_level_excluded(self):
        """TR 教学关不参与统计（即使没有记录）"""
        client = mock_client([rec("12-1", "normal", "静候驾临"),
                              rec("12-1", "challenge", "静候驾临"),
                              rec("H12-1", "normal", "惊霆行动-1")])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=INDEX)
        assert "TR-22" not in result
        assert "已通关" in result

    @pytest.mark.asyncio
    async def test_special_level_excluded(self):
        """固定编队/剧情等特殊关卡不参与统计"""
        client = mock_client([rec("PV-1", "normal", "失途")])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 揭幕者们 四星队"), 1, 1, operation_index=INDEX)
        assert "PV-SP-1" not in result
        assert "已通关" in result

    @pytest.mark.asyncio
    async def test_api_error(self):
        client = mock_client(side_effect=Exception("boom"))
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=INDEX)
        assert "失败" in result

    @pytest.mark.asyncio
    async def test_unknown_episode(self):
        client = mock_client([])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 不存在的活动 四星队"), 1, 1, operation_index=INDEX)
        assert "未找到活动" in result

    @pytest.mark.asyncio
    async def test_no_index(self):
        result = await handle_uncleared(
            make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=None)
        assert "索引" in result or "失败" in result

    @pytest.mark.asyncio
    async def test_operation_index_passed_to_formatter(self):
        client = mock_client([])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient, \
             patch("qq_bot.commands.uncleared.format_uncleared") as mock_fmt:
            MockClient.return_value = client
            mock_fmt.return_value = "formatted"
            await handle_uncleared(
                make_match("#未通关 惊霆无声 四星队"), 1, 1, operation_index=INDEX)
            assert mock_fmt.call_args[0][3] is INDEX


class TestAggregate:
    @pytest.mark.asyncio
    async def test_aggregate_two_episodes(self):
        """剿灭 → 两个子活动各查一次"""
        client = mock_client([])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            MockClient.return_value = client
            result = await handle_uncleared(
                make_match("#未通关 剿灭 四星队"), 1, 1, operation_index=INDEX)
        assert client.search_records.call_count == 2
        assert "剿灭" in result

    @pytest.mark.asyncio
    async def test_aggregate_dedup(self):
        """跨子活动的同一关卡（代号+中文名相同）只保留一条"""
        dedup_index = {
            "by_operation": {},
            "by_episode": {
                "长期委托": [op("乌萨斯", "切尔诺伯格", False)],
                "轮换委托": [op("乌萨斯", "切尔诺伯格", False)],
            },
        }
        client = mock_client([])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient, \
             patch("qq_bot.commands.uncleared.format_uncleared") as mock_fmt:
            MockClient.return_value = client
            mock_fmt.return_value = "formatted"
            await handle_uncleared(
                make_match("#未通关 剿灭 四星队"), 1, 1, operation_index=dedup_index)
            passed = mock_fmt.call_args[0][2]
            assert len(passed) == 1

    @pytest.mark.asyncio
    async def test_annihilation_same_region_kept_apart(self):
        """剿灭：同地区多张图不能被合并（改回 cn_name 标识的回归测试）"""
        ann_index = {
            "by_operation": {},
            "by_episode": {
                "长期委托": [op("乌萨斯", "切尔诺伯格", False)],
                "轮换委托": [
                    op("炎国", "龙门商业街", False),
                    op("炎国", "龙门市区", False),
                    op("炎国", "千嶂边城", False),
                ],
            },
        }
        client = mock_client([rec("炎国", "normal", "龙门市区")])
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient, \
             patch("qq_bot.commands.uncleared.format_uncleared") as mock_fmt:
            MockClient.return_value = client
            mock_fmt.return_value = "formatted"
            await handle_uncleared(
                make_match("#未通关 剿灭 四星队"), 1, 1, operation_index=ann_index)
            passed = mock_fmt.call_args[0][2]
            names = sorted(p["cn_name"] for p in passed)
            # 龙门外环/龙门市区/千嶂边城 三张图共享「炎国」代号，不能合并
            assert "千嶂边城" in names and "龙门商业街" in names
            assert "龙门市区" not in names


class TestExcludedEpisode:
    @pytest.mark.asyncio
    async def test_note_without_api_call(self):
        with patch("qq_bot.commands.uncleared.WikiClient") as MockClient:
            result = await handle_uncleared(
                make_match("#未通关 纷争演绎 四星队"), 1, 1, operation_index=INDEX)
            MockClient.assert_not_called()
        assert "特殊玩法" in result


class TestMissingCalc:
    def test_is_noncombat(self):
        assert is_noncombat("TR-1")
        assert is_noncombat("TR-22")
        assert is_noncombat("7-P-1")
        assert not is_noncombat("12-1")
        assert not is_noncombat("H12-1")

    def test_build_eligible_slots(self):
        eligible = build_eligible([("12-1", "A", True), ("H12-1", "B", False)])
        assert eligible[("12-1", "A", "normal")] == "A"
        assert eligible[("12-1", "A", "challenge")] == "A"
        assert eligible[("H12-1", "B", "normal")] == "B"
        assert ("H12-1", "B", "challenge") not in eligible

    def test_build_eligible_exclusions(self):
        eligible = build_eligible([
            ("TR-22", "教学", False),
            ("PV-SP-1", "烟花秀", False),
            ("12-1", "正常", True),
        ])
        assert {k[0] for k in eligible} == {"12-1"}

    def test_duplicate_operation_distinct_cn(self):
        """剿灭：operation 是地区名，多张图共用 → 必须按 cn_name 区分"""
        eligible = build_eligible([
            ("炎国", "龙门外环", False),
            ("炎国", "龙门市区", False),
            ("乌萨斯", "切尔诺伯格", False),
        ])
        assert len(eligible) == 3

    def test_annihilation_missing_not_collapsed(self):
        eligible = build_eligible([
            ("炎国", "龙门外环", False),
            ("炎国", "龙门市区", False),
            ("乌萨斯", "切尔诺伯格", False),
        ])
        records = [
            rec("炎国", "normal", "龙门外环"),
            rec("乌萨斯", "normal", "切尔诺伯格"),
        ]
        missing = compute_missing(eligible, records)
        assert [(m["operation"], m["cn_name"]) for m in missing] == [("炎国", "龙门市区")]

    def test_compute_missing_both(self):
        eligible = build_eligible([("12-1", "A", True)])
        missing = compute_missing(eligible, [])
        assert [(m["operation"], m["difficulty"]) for m in missing] == [
            ("12-1", "normal"), ("12-1", "challenge")]

    def test_compute_missing_challenge_covers_normal(self):
        eligible = build_eligible([("12-1", "A", True)])
        missing = compute_missing(eligible, [rec("12-1", "challenge", "A")])
        assert missing == []

    def test_compute_missing_normal_only(self):
        eligible = build_eligible([("12-1", "A", True)])
        missing = compute_missing(eligible, [rec("12-1", "normal", "A")])
        assert [(m["operation"], m["difficulty"]) for m in missing] == [("12-1", "challenge")]

    def test_count_slots(self):
        items = [
            {"operation": "12-1", "difficulty": "normal", "cn_name": ""},
            {"operation": "12-1", "difficulty": "challenge", "cn_name": ""},
            {"operation": "H12-1", "difficulty": "normal", "cn_name": ""},
        ]
        assert count_slots(items) == (2, 2, 1)

    def test_dict_records_supported(self):
        """既支持 BotRecord 也支持原始 dict"""
        eligible = build_eligible([("12-1", "A", True)])
        missing = compute_missing(
            eligible, [{"operation": "12-1", "cn_name": "A",
                        "operationType": "challenge"}])
        assert missing == []
