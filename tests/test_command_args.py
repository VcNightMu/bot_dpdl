# 日期: 2026-12-01
# 开发者: 橘雪莉
# 功能: command_args.py 单元测试 - 纯数字流派别名与可选数字参数的区分
# 模型: deepseek-flash


import sys as _sys
from pathlib import Path as _Path

# 仓库根：由本文件位置推导，保证在任意路径/任意机器都能从当前仓库导入
_REPO_ROOT = _Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_REPO_ROOT))

"""resolver/command_args.py 单元测试"""

from resolver.command_args import parse_episode_category

USAGE = "#测试 <活动> <流派> [数字]"


def parse(text, allow_number=False):
    return parse_episode_category(text, USAGE, allow_number=allow_number)


class TestNumericCategoryAlias:
    """纯数字流派别名（114/180/1604）要能在末尾位置被识别。"""

    def test_114_as_category(self):
        """#未通关 惊霆无声 114 → 114 是流派，不是数字参数"""
        p = parse("惊霆无声 114")
        assert p.error is None
        assert p.episode == "惊霆无声"
        assert p.category == "精一1级四星队"
        assert p.value is None

    def test_1604_as_category(self):
        p = parse("惊霆无声 1604")
        assert p.category == "精一满级四星队"

    def test_abbrev_episode_with_numeric_category(self):
        """活动缩写 + 数字流派"""
        p = parse("SV 114")
        assert p.error is None
        assert p.episode == "SV"
        assert p.category == "精一1级四星队"

    def test_cn_category_still_works(self):
        p = parse("惊霆无声 精一1级四星队")
        assert p.category == "精一1级四星队"

    def test_unknown_number_still_errors(self):
        p = parse("惊霆无声 999")
        assert p.category is None
        assert "未找到流派" in p.error


class TestOptionalNumberStillWorks:
    """末尾数字参数不能被误当成流派。"""

    def test_days_after_cn_category(self):
        p = parse("惊霆无声 四星队 180", allow_number=True)
        assert p.category == "四星队"
        assert p.value == 180

    def test_days_with_suffix(self):
        p = parse("惊霆无声 四星队 180天", allow_number=True)
        assert p.category == "四星队"
        assert p.value == 180

    def test_numeric_alias_then_number(self):
        """数字流派 + 数字参数：各归各位"""
        p = parse("惊霆无声 114 8", allow_number=True)
        assert p.category == "精一1级四星队"
        assert p.value == 8

    def test_numeric_alias_as_category_without_number(self):
        """allow_number=True 时，末尾数字别名仍按流派解释"""
        p = parse("惊霆无声 180", allow_number=True)
        assert p.category == "精一满级"
        assert p.value is None

    def test_no_space_episode_with_days(self):
        p = parse("矢量突破#3 拟生态 四星队 180", allow_number=True)
        assert p.episode == "矢量突破#3 拟生态"
        assert p.category == "四星队"
        assert p.value == 180
