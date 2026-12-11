# -*- coding: utf-8 -*-
"""Draw the four-stage pipeline diagram used by the implementation plan docx."""

from __future__ import annotations

import math
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
os.makedirs(OUT_DIR, exist_ok=True)

BLUE = (31, 78, 121)
BLUE_M = (208, 226, 243)
BLUE_XL = (244, 249, 253)
GREY = (89, 89, 89)
GREY_L = (140, 140, 140)
ORANGE = (191, 96, 0)
BORDER = (183, 202, 220)

FONT_CANDIDATES = [
    (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc"),
    (r"C:\Windows\Fonts\msyh.ttf", r"C:\Windows\Fonts\msyh.ttf"),
    (r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\simhei.ttf"),
]


def _pick_fonts() -> tuple[str, str]:
    for bold, regular in FONT_CANDIDATES:
        if os.path.exists(bold) and os.path.exists(regular):
            return bold, regular
    raise RuntimeError("no CJK font found")


BOLD_PATH, REG_PATH = _pick_fonts()
_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = ("b" if bold else "r", size)
    if key not in _cache:
        _cache[key] = ImageFont.truetype(BOLD_PATH if bold else REG_PATH, size)
    return _cache[key]


W, H = 1360, 620
img = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(img)

CARD_W = 292
GAP = 35
X0 = 42
CARD_TOP, CARD_BOT = 120, 462


def rbox(x1, y1, x2, y2, fill, outline, radius=12, width=3, dash=False):
    if dash:
        for x in range(int(x1) + 8, int(x2), 18):
            d.line([(x, y1), (min(x + 9, x2), y1)], fill=outline, width=width)
            d.line([(x, y2), (min(x + 9, x2), y2)], fill=outline, width=width)
        for y in range(int(y1) + 8, int(y2), 18):
            d.line([(x1, y), (x1, min(y + 9, y2))], fill=outline, width=width)
            d.line([(x2, y), (x2, min(y + 9, y2))], fill=outline, width=width)
        return
    d.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=fill, outline=outline, width=width)


def arrow(x1, y1, x2, y2, color=BLUE, width=3, dash=False, head=11):
    if dash:
        dx, dy = x2 - x1, y2 - y1
        dist = max((dx * dx + dy * dy) ** 0.5, 1)
        steps = max(int(dist // 12), 1)
        for i in range(steps):
            if i % 2:
                continue
            t0, t1 = i / steps, min((i + 0.6) / steps, 1)
            d.line([(x1 + dx * t0, y1 + dy * t0), (x1 + dx * t1, y1 + dy * t1)], fill=color, width=width)
    else:
        d.line([(x1, y1), (x2, y2)], fill=color, width=width)
    ang = math.atan2(y2 - y1, x2 - x1)
    p1 = (x2 - head * math.cos(ang - 0.45), y2 - head * math.sin(ang - 0.45))
    p2 = (x2 - head * math.cos(ang + 0.45), y2 - head * math.sin(ang + 0.45))
    d.polygon([(x2, y2), p1, p2], fill=color)


def card(x, stage, title, bullets):
    rbox(x, CARD_TOP, x + CARD_W, CARD_BOT, "white", BLUE, radius=10, width=3)
    d.rounded_rectangle([x, CARD_TOP, x + CARD_W, CARD_TOP + 88], radius=10, fill=BLUE)
    d.rectangle([x, CARD_TOP + 60, x + CARD_W, CARD_TOP + 88], fill=BLUE)
    d.text((x + CARD_W / 2, CARD_TOP + 28), stage, font=font(19, True), fill=(214, 228, 244), anchor="mm")
    d.text((x + CARD_W / 2, CARD_TOP + 62), title, font=font(24, True), fill="white", anchor="mm")
    y = CARD_TOP + 116
    for text in bullets:
        color = BLUE if text.startswith("→") else GREY
        fnt = font(20, True) if text.startswith("→") else font(20)
        d.text((x + 20, y), text, font=fnt, fill=color, anchor="lm")
        y += 33


# ---------------------------------------------------------------- input
rbox(480, 18, 880, 74, BLUE_M, BLUE, radius=8, width=3)
d.text((680, 46), "用户自然语言输入（非结构化）", font=font(24, True), fill=BLUE, anchor="mm")
arrow(680, 76, 680, 116)

# ---------------------------------------------------------------- cards
cards = [
    ("阶段 ①", "初步识别", [
        "· 分词 · 实体抽取",
        "· 关键词识别",
        "· 时间 / 地域 / 对象",
        "· 指标词识别",
        "→ 半结构化业务要素",
    ]),
    ("阶段 ②", "参数标准化", [
        "· 术语归一",
        "· 槽位填充",
        "· 期间规则解析",
        "· 地域 / 维度映射",
        "→ 结构化执行参数",
    ]),
    ("阶段 ③", "混合检索匹配", [
        "· 关键词检索 BM25",
        "· 向量语义检索",
        "· 原生技能检索",
        "· RRF 融合排序",
        "· 约束重排（硬过滤）",
        "→ 候选技能与分数",
    ]),
    ("阶段 ④", "校验与澄清", [
        "· 技能是否明确",
        "· 参数是否完整",
        "· 数据是否就绪",
        "· 满足 → 调度执行",
        "→ 不满足则 HITL 反问",
    ]),
]
for i, (stage, title, bullets) in enumerate(cards):
    card(X0 + i * (CARD_W + GAP), stage, title, bullets)

for i in range(3):
    x = X0 + i * (CARD_W + GAP) + CARD_W
    arrow(x + 3, 300, x + GAP - 4, 300)

# ---------------------------------------------------------------- clarify loop
card4_cx = X0 + 3 * (CARD_W + GAP) + CARD_W // 2
d.line([(card4_cx, CARD_BOT + 2), (card4_cx, 492)], fill=ORANGE, width=3)
d.line([(card4_cx, 492), (26, 492)], fill=ORANGE, width=3)
d.line([(26, 492), (26, 300)], fill=ORANGE, width=3)
arrow(26, 300, X0 - 3, 300, color=ORANGE, width=3, head=11)
for i, ch in enumerate("补充信息后重判"):
    d.text((12, 336 + i * 22), ch, font=font(18, True), fill=ORANGE, anchor="mm")

# ---------------------------------------------------------------- data layer
band = [
    (150, "专业术语库", "支撑阶段②"),
    (520, "业务指标实体库", "支撑阶段③"),
    (890, "MySQL 结果与日志", "支撑阶段④与评测"),
]
for x, t1, t2 in band:
    rbox(x, 520, x + 250, 596, "white", GREY, radius=8, width=2, dash=True)
    d.text((x + 125, 546), t1, font=font(20, True), fill=GREY, anchor="mm")
    d.text((x + 125, 574), t2, font=font(17), fill=GREY_L, anchor="mm")

img.save(os.path.join(OUT_DIR, "arch.png"), dpi=(300, 300))
print("saved", os.path.join(OUT_DIR, "arch.png"), img.size)
