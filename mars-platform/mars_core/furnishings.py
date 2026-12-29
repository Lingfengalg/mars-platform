"""开放空间的自建低模。横板、桌腿、椅背等各自为碰撞部件，桌下不是整块障碍物。"""


import re


def _desk(b):
    # 内部参考尺度 1400×700×750；按用户实量包络缩放。
    b.slab((0, 0, 730), (1400, 700, 40), 26, "wood", 6)
    for x in (-616, 616):
        for y in (-283, 283):
            b.slab((x, y, 355), (56, 56, 710), 5, "dark")
    b.slab((0, 282, 665), (1176, 45, 90), 4, "dark")


def _workbench(b):
    b.slab((0, 0, 820), (1100, 550, 60), 12, "body", 4)
    for x in (-485, 485):
        for y in (-218, 218):
            b.slab((x, y, 395), (60, 60, 790), 6, "dark")
    b.slab((0, 220, 636), (910, 45, 160), 5, "wood")
    b.slab((0, 0, 158), (904, 512, 38), 12, "wood")


def _chair(b):
    b.slab((0, -14, 439), (466, 440, 58), 64, "fabric", 14)
    for x in (-182, 182):
        for y in (-175, 157):
            b.slab((x, y, 205), (40, 40, 410), 8, "wood")
        b.slab((x, 170, 552), (35, 32, 168), 8, "wood")
    b.slab((0, 183, 727), (460, 56, 182), 18, "fabric", 12)


def _stool(b):
    b.turn([(395, 175), (410, 190), (437, 190), (450, 178)], "body", n=16)
    for x in (-100, 100):
        for y in (-100, 100):
            b.slab((x, y, 197.5), (36, 36, 395), 5, "wood")


def _cart(b):
    # 两层推车：脚轮、托板、四根立柱各自占位，使用时须确认脚轮已锁止。
    b.slab((0, 0, 114), (790, 428, 38), 32, "body", 6)
    b.slab((0, 0, 626), (812, 446, 42), 35, "wood", 5)
    for x in (-350, 350):
        for y in (-174, 174):
            b.turn([(0, 36), (23, 36)], "rubber", center=(x - 12, y, 36), axis="x", n=8)
            b.turn([(70, 17), (96, 17)], "dark", center=(x, y, 0), n=6)
            b.turn([(132, 16), (605, 16)], "body", center=(x, y, 0), n=8)


def _rack(b):
    """独立开放架。三块实板、四根立柱、背部挡条；层高由板件网格读出而不是按等分猜。"""
    for z in (112, 604, 1190):
        b.slab((0, 0, z), (1210, 480, 40), 9, "wood", 3)
    for x in (-574, 574):
        for y in (-204, 204):
            b.slab((x, y, 585), (36, 36, 1170), 3, "body")
    for z in (176, 668):
        b.slab((0, 221, z), (1112, 24, 88), 3, "dark")


def _drawers(b):
    # 闭合的原位抽屉单元，只利用确认过的顶板。把手算入总深度，不虚构抽屉内部容量。
    b.slab((0, 0, 381), (796, 400, 602), 6, "body")
    b.slab((0, -10, 698), (810, 436, 32), 8, "wood", 2)
    for x in (-337, 337):
        for y in (-156, 156):
            b.slab((x, y, 40), (58, 54, 80), 5, "dark")
    for z in (181, 381, 581):
        b.slab((0, -209, z), (780, 18, 192), 4, "rim")
        b.slab((0, -232, z + 24), (156, 28, 22), 4, "dark")


def _archive(b):
    # 密封档案盒，单独的浅色标签、抽取口与盖沿；不把盖子自动认作支座。
    b.slab((0, 0, 116), (310, 226, 232), 4, "body")
    b.slab((0, 0, 227), (316, 232, 30), 4, "rim")
    b.slab((0, -114, 136), (150, 3, 82), 2, "light")
    b.slab((-16, -116, 151), (90, 1.5, 7), .6, "dark")
    b.slab((-6, -116, 125), (110, 1.5, 4), .6, "rim")
    b.slab((0, -115, 55), (71, 5, 21), 7, "dark")


def _laptop(b):
    b.slab((0, 0, 7), (335, 230, 14), 9, "metal", 3)
    b.slab((0, 0, 14), (331, 226, 3), 7, "rubber")
    b.slab((0, 0, 19), (335, 230, 7), 9, "body", 2)
    b.slab((0, -114, 11), (64, 4, 4), 1, "metal")
    b.turn([(22.5, 9), (22.8, 9)], "metal", n=10)


def _lamp(b):
    b.turn([(0, 83), (6, 88), (19, 83), (23, 67)], "body", n=16)
    b.turn([(22, 8), (354, 8)], "metal", center=(0, 44, 0), n=10)
    b.tube([(0, 44, 350), (0, 40, 368), (0, 24, 380), (0, -55, 380)], 7, "metal", n=8)
    b.turn([(288, 72), (295, 73), (350, 33), (378, 22)], "body", center=(0, -55, 0), n=16)
    b.turn([(286, 63), (289, 63)], "light", center=(0, -55, 0), n=16)


def _suitcase(b):
    b.slab((0, 0, 320), (398, 255, 555), 48, "body", 27)
    for x in (-144, 144):
        for y in (-78, 78):
            b.turn([(-14, 26), (14, 26)], "rubber", center=(x, y, 26), axis="x", n=12)
    for x in (-120, -60, 0, 60, 120):
        b.slab((x, -128, 320), (10, 7, 430), 2, "rim")
    for x in (-62, 62):
        b.slab((x, 0, 611), (18, 22, 28), 5, "dark")
    b.slab((0, 0, 631), (146, 28, 12), 6, "rubber")


def _crate(b):
    # 闭合硬箱。顶面与周边齐平，是否可承重仍要人工给出上限。
    b.slab((0, 0, 120), (400, 296, 240), 14, "body", 6)
    b.slab((0, 0, 253), (410, 305, 26), 14, "rim", 2)
    b.slab((0, -151, 161), (132, 6, 48), 2, "light")
    for x in (-137, 137):
        b.slab((x, -153, 227), (48, 9, 54), 3, "dark")


BUILDERS = {"drawers": _drawers, "archive": _archive, "rack": _rack, "desk": _desk, "workbench": _workbench, "chair": _chair, "stool": _stool, "cart": _cart,
            "laptop": _laptop, "lamp": _lamp, "suitcase": _suitcase, "crate": _crate}

FURNITURE = frozenset(("drawers", "rack", "desk", "workbench", "chair", "stool", "cart"))


# 对直接模型、点云和旧草稿也保守处理：只匹配家具名结尾，不把“桌布/书桌上的笔”当桌子。
STRUCTURAL = frozenset({"desk", "workbench", "rack", "drawers"})
HEAVY_NAMES = (
    "衣柜", "书柜", "橱柜", "电视柜", "鞋柜", "储物柜", "餐边柜", "床头柜", "五斗柜", "文件柜", "高柜",
    "矮柜", "抽屉柜", "斗柜", "玄关柜", "展示柜", "立柜", "陈列柜", "衣橱", "置物架", "书架", "货架",
    "落地架", "陈列架", "餐桌", "写字台", "办公桌", "电脑桌", "工作桌", "工作台", "实验台", "操作台",
    "梳妆台", "书桌", "沙发", "沙发床", "床架", "双人床", "单人床", "高低床", "上下铺", "床铺",
)
FURNITURE_NAMES = HEAVY_NAMES + ("椅子", "办公椅", "餐椅", "凳子", "圆凳", "边几", "茶几", "推车",
                                 "桌子", "柜子", "柜体", "长桌", "折叠桌", "长凳", "小桌", "靠背椅")


def furniture_name(name):
    # 只裁去尾端的编号与括号注记，不对“书桌上的笔盒”“沙发套”等配件做子串匹配。
    label = str(name or "").strip()
    while label:
        clean = re.sub(r"(?:\s*[（(][^()（）]*[）)]|[\s0-9#号_-]+)$", "", label).strip()
        if clean == label:
            break
        label = clean
    heavy = label in {"柜", "床", "橱", "桌"} or label.endswith(HEAVY_NAMES)
    return heavy or label in {"椅", "凳", "架子"} or label.endswith(FURNITURE_NAMES), heavy


def structural(item):
    return item.geometry.profile in STRUCTURAL or furniture_name(item.attributes.name.value)[1]


def is_furniture(item):
    return (item.role == "furniture" or item.geometry.profile in FURNITURE
            or furniture_name(item.attributes.name.value)[0])


def furniture_lock(item):
    """家具按原位提供空间。不能用通用 movable 标志、名称或整理策略解锁重型家具。"""
    if not is_furniture(item):
        return None
    if item.geometry.weight_class == "heavy" or structural(item):
        return "重型家具，位置和朝向固定"
    if item.geometry.weight_class != "light" or not item.allow_furniture_move:
        return "家具默认保留原位"
    return None
