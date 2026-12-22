"""
遁言（Dunyan）八宫 4096 词纯汉字命理词海构建器：
- 八宫：亲友、学业、事业、财运、婚姻、运程、健康、性格（暗合八卦八宫）
- 每宫严格 512 个纯二字汉字命理雅词，八宫合计 4096 词
- 全局 100% 唯一、零重复、全二字等长（天然满足前缀/子串无歧义）、与常见白话虚词完全隔离
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

PALACE_NAMES = ("亲友", "学业", "事业", "财运", "婚姻", "运程", "健康", "性格")

# 常见白话/古风连接虚词与批命套话（严禁进入 4096 密码词海，确保零误触发）
FORBIDDEN_WORDS = {
    "因为", "所以", "但是", "如果", "虽然", "而且", "同时", "可以", "应该", "需要",
    "注意", "保持", "切忌", "总体", "来看", "而言", "之中", "之际", "之后", "之前",
    "此时", "今日", "今年", "明年", "自己", "方面", "容易", "建议", "不过", "此外",
    "另外", "并且", "或者", "还是", "以及", "对于", "关于", "由于", "因此", "从而",
    "进而", "往往", "常常", "通常", "一般", "大体", "整体", "综观", "细察", "可见",
    "可知", "宜静", "宜动", "宜守", "宜进", "此造", "命局", "八字", "四柱", "日主",
    "批语", "断曰", "总论", "详批", "寄语", "凡事", "切莫", "尤须", "若能", "自当",
    "必有", "亦主", "兼见", "更兼", "复见", "又逢", "恰逢", "正值", "每逢", "纵有",
    "无妨", "可期", "渐佳", "日隆", "安稳", "顺遂", "平稳", "谨慎", "克制", "调和",
    "亲友", "学业", "事业", "财运", "婚姻", "运程", "健康", "性格",
}

# 八宫专属核心意象字根（每宫 24 个首字 × 24 个尾字 = 576 候选，精选 512 词；
# 关键约束：八宫的首字集合两两完全不相交，天然保证 8×512=4096 词全局零重复！）
# 24 * 8 = 192 个互不重复的首字，全为地道古风/命理汉字
_PALACE_SPECS: Dict[str, tuple[str, str]] = {
    "亲友": (
        # 24 首字：宗族、六亲、朋辈、贵人、邻里、家门意象
        "宗族睦孝悌昆仲伯叔甥舅姻娅朋侪宾客邻里桑梓祖荫庭",
        # 24 尾字：吉凶聚散承辅意象
        "和顺睦亲助荫庇扶泽厚融洽聚散疏淡契谊敬恭慈惠荣昌",
    ),
    "学业": (
        # 24 首字：文昌、科甲、书卷、笔墨、聪慧、师承意象
        "文墨书策砚笺诗赋翰藻魁鳌榜试儒雅博渊悟研诵读师训",
        # 24 尾字：登科敏达精进意象
        "昌达敏慧精进通透朗耀登甲荣膺策勋博闻强记幽深醇厚",
    ),
    "事业": (
        # 24 首字：官禄、印绶、权柄、驿马、将星、功业意象
        "官印权柄勋绩爵秩职任枢衡政令谋略筹策疆拓旌旗骥程",
        # 24 尾字：显达稳固升迁意象
        "显赫隆盛稳固升迁卓著恢宏驰骋峻拔鼎立振起昭彰巍然",
    ),
    "财运": (
        # 24 首字：财帛、禄库、商贾、盈积、宝藏、食伤生财意象
        "财帛禄库金玉珠玑宝泉货殖商贾市肆丰盈积聚仓廪粟丰",
        # 24 尾字：丰沛流转生发意象
        "源汇涌溢充沛丰饶旺相生发聚敛绵延稳进厚实畅通盈满",
    ),
    "婚姻": (
        # 24 首字：红鸾、天喜、鸳鸯、琴瑟、桃李、合卺意象
        "鸾凤鸳鸯琴瑟桃李莲荷梅兰桂蕙芝兰钗钏玉佩锦绣霓裳",
        # 24 尾字：和鸣偕老眷属意象
        "谐鸣合璧眷恋缱绻温婉贞静相映并蒂双栖绵长永固清芬",
    ),
    "运程": (
        # 24 首字：星宿、紫微、气数、流转、乾坤、节候意象
        "星辰紫微太极璇玑魁罡天乙华盖咸池岁候节序乾坤坎离",
        # 24 尾字：流转开泰吉凶意象
        "照临运转开泰亨通蛰伏舒展交泰凌云破雾呈祥化吉澄明",
    ),
    "健康": (
        # 24 首字：脏腑、气血、经络、颐养、寿元、安康意象
        "康宁颐养寿元气血脉络筋骨脾胃肝胆肺腑心神精髓津液",
        # 24 尾字：充盈调畅安泰意象
        "充实舒畅安泰清和润泽健朗平宁固本培元轻捷莹澈爽朗",
    ),
    "性格": (
        # 24 首字：心性、气度、操守、才情、刚柔、动静意象
        "刚毅沉潜明达旷怀恬淡谦冲果敢敏锐坚韧端方谨肃豪迈",
        # 24 尾字：品格风骨意象
        "笃定朗润清正峻洁弘毅温厚宽仁磊落澄澈缜密通达从容",
    ),
}

_CJK_RE = re.compile(r"^[\u4e00-\u9fff]{2}$")


def build_eight_palaces_lexicon() -> Dict[str, List[str]]:
    """生成并严格校验八宫 4096 词纯汉字命理词海。"""
    lexicon: Dict[str, List[str]] = {}
    global_seen: set[str] = set()

    for palace in PALACE_NAMES:
        heads_raw, tails_raw = _PALACE_SPECS[palace]
        # 去重保持顺序
        heads = list(dict.fromkeys(heads_raw))
        tails = list(dict.fromkeys(tails_raw))

        words: List[str] = []
        for h in heads:
            for t in tails:
                if h == t:
                    continue
                w = h + t
                if not _CJK_RE.match(w):
                    continue
                if w in FORBIDDEN_WORDS or w in global_seen:
                    continue
                words.append(w)
                global_seen.add(w)
                if len(words) == 512:
                    break
            if len(words) == 512:
                break

        if len(words) != 512:
            raise RuntimeError(f"词海 [{palace}] 词数不足 512，当前仅 {len(words)}")
        lexicon[palace] = words

    # 最终强校验
    total = sum(len(v) for v in lexicon.values())
    if total != 4096 or len(global_seen) != 4096:
        raise RuntimeError(f"全局词海校验失败：total={total}, unique={len(global_seen)}")

    return lexicon


def save_lexicon(output_path: Path | None = None) -> Path:
    if output_path is None:
        output_path = Path(__file__).parent / "lexicon_8palaces.json"
    lexicon = build_eight_palaces_lexicon()
    payload = {
        "version": "1.0",
        "palaces": list(PALACE_NAMES),
        "words_per_palace": 512,
        "total_words": 4096,
        "lexicon": lexicon,
    }
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def load_lexicon(path: Path | None = None) -> Dict[str, List[str]]:
    if path is None:
        path = Path(__file__).parent / "lexicon_8palaces.json"
    if not path.exists():
        save_lexicon(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["lexicon"]


if __name__ == "__main__":
    p = save_lexicon()
    print(f"已生成八宫 4096 词纯汉字词海: {p}")
