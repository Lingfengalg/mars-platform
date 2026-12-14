"""Render the shareable team brief. Requires ReportLab and installed Microsoft YaHei."""
from pathlib import Path
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "team" / "MARS_五人任务单_20261221-1227.pdf"
URL = "https://github.com/Lingfengalg/mars-platform"
for key, face in (("R", "msyh.ttc"), ("B", "msyhbd.ttc")):
    pdfmetrics.registerFont(TTFont(key, str(Path("C:/Windows/Fonts") / face), subfontIndex=0))
pdf = Canvas(str(OUT), pagesize=A4, pageCompression=1, invariant=1)
pdf.setTitle("MARS 五人任务单 | 2026 年 12 月 21 日至 27 日")
pdf.setAuthor("MARS 项目组")
pdf.setSubject("北京邮电大学雏雁计划 | 真实柜格采集、标定与收纳验证")
W, H = A4
L, R = 37, W-37
navy, ink, light = "#102D46", "#20394C", "#4A6473"
teal, pale, rule = "#006C62", "#E9F6F2", "#C9D9DC"


def line(y, x=L, end=R):
    pdf.setStrokeColor(HexColor(rule))
    pdf.setLineWidth(0.7)
    pdf.line(x, H-y, end, H-y)


def rect(x, y, w, h, color):
    pdf.setFillColor(HexColor(color))
    pdf.rect(x, H-y-h, w, h, stroke=0, fill=1)


def t(x, y, s, size=11.1, color=ink, bold=False, right=False, end=R, url=None):
    f = "B" if bold else "R"
    width = pdfmetrics.stringWidth(s, f, size)
    left = x-width if right else x
    assert left >= L-1 and left+width <= end+0.1, (s, round(left+width-end, 1))
    pdf.setFillColor(HexColor(color))
    pdf.setFont(f, size)
    pdf.drawString(left, H-y, s)
    if url:
        pdf.linkURL(url, (left-2, H-y-3, left+width+2, H-y+size), relative=0, thickness=0)


def frame(page, title, caption):
    rect(L, 30, 4, 15, teal)
    t(L+12, 43, "MARS", 14, navy, True)
    t(L+69, 43, "北京邮电大学  /  雏雁计划", 10.3, light)
    t(R, 43, "2026 年 12 月 21 日 至 27 日", 10.8, teal, True, True)
    line(56)
    t(L, 91, title, 24, navy, True)
    t(L, 114, caption, 11.5)
    line(791)
    t(L, 812, "MARS   /   多模态感知与三维重建智能收纳系统", 9.5, light)
    t(R, 812, f"小组内部   ·   待认领      {page}  /  2", 9.5, light, True, True)


frame(1, "五人任务单", "用同一组柜格照片，查清哪些尺寸可信、哪些要补测，再验证收纳步骤能否照做。")
rect(L, 131, R-L, 56, pale)
t(L+13, 153, "三臂标定件尚未打印完成，先用 A4 纸。", 13.2, teal, True)
t(L+13, 174, "本周不等打印件，不要求交卡尺数据。A4 只作平面标定，高度方向标注“未独立验证”。", 10.8)
t(L, 211, "周五交付清单", 14.2, navy, True)
t(R, 210, "每人预计 4 至 6 小时   /   周一请在群里确认", 10, light, False, True)

assignments = [
    ("贺虹博", "统筹采集与独立验算", "郭瑞鑫",
     "组织拍摄 8 张原图，另存手量值。先锁定预测，再对照手量值；和郭瑞鑫试走一次。",
     "导入测试、预测与验算分表、试走记录。缺输入时列出缺项、影响和需要谁补。",
     "目录写错就报错；无预测不评分；已是毫米的数据不再缩放。"),
    ("杨士杰", "三维重建与原图对应", "杜晟铭",
     "检查 8 张原图的顺序和方向，记录裁剪、缩放。用 DA3-LARGE-1.1 重建，开启 use_ray_pose。",
     "脱敏图片清单、运行与预处理参数、点云文件哈希及复跑命令，交杜晟铭核对。",
     "按图片编号能找到对应点图；画面边缘的有效点可查，越界点必须拒绝。"),
    ("杜晟铭", "物品分割与跨视角编号", "耿東轩",
     "用六类词表和 SAM 2.1 分割物品。将掩码投到三维，检查漏掉的固定件和贴靠错分。",
     "物品编号与视角、掩码对应表，漏检清单，再交一组打乱候选顺序的对照结果。",
     "同一件东西换个角度仍能认出；顺序变化后若无法判断，标明歧义，不强行合并。"),
    ("耿東轩", "标定与尺寸误差分析", "杨士杰",
     "核对 A4 摆放、四角和柜格层数。先校正柜体坐标，再用同一批点比较两版尺寸拟合。",
     "四个合成盒子的宽、深、高误差对照表，逐件写补拍或补测建议。真柜数据另列。",
     "单格不凭空加隔板；只有正面时，不能把 5 mm 当作可信厚度。柜体与物品分开评估。"),
    ("郭瑞鑫", "收纳规划与失败提示", "贺虹博",
     "测试固定件越界、开盖空间不足、物品未放入、临时区未清空四种情况，再和贺虹博试走。",
     "P02、P04、P05 的测试与失败界面示例，另附 P06 临时区仍有物品时的提示。",
     "宽 452 mm 放不下 470 mm；需留 70 mm 却只剩 1 mm 时拒绝。未放完不能提示完成。"),
]
for num, (name, role, reviewer, *items) in enumerate(assignments, 1):
    y = 224 + (num-1)*111
    line(y)
    t(L, y+22, name, 14.3, navy, True)
    t(L+63, y+22, role, 12.5, teal, True)
    t(R-60, y+21, "复核："+reviewer, 10.2, light, False, True)
    t(R, y+21, f"任务 #{num}", 10.2, teal, True, True, url=URL+f"/issues/{num}")
    for i, label in enumerate(("行动", "交付", "验收")):
        t(L, y+45+i*20, label, 10.4, teal if i == 1 else light, True)
        t(L+35, y+45+i*20, items[i], 10.7)
pdf.showPage()

frame(2, "怎么协作与交付", "请先确认自己负责的内容和复核对象。需要调整分工或缺资料，周一就在群里提出。")
t(L, 150, "四个时间点", 15, navy, True)
t(R, 149, "北京时间", 10, light, False, True)
for i, (date, name, first, second) in enumerate((
    ("12/21   周一", "确认分工", "每人回复认领情况。贺虹博和耿東轩定好柜格、纸的位置及拍摄人。",
     "先确认原图和算力是否可用；缺什么、谁来补、何时能补，直接写明。"),
    ("12/23   周三", "对齐数据", "杨士杰、杜晟铭、耿東轩一起抽查一件物品，核对同一批次的",
     "图片编号、点图、掩码、物品编号和标定信息。对不上就先查原因。"),
    ("12/25   周五", "提交复核", "按第一页清单交文件，注明输入来源、操作步骤、实际结果和未完成项。",
     "请指定复核人复跑一个例子，回复“通过”或指出具体差异。"),
    ("12/27   周日", "联合演示", "贺虹博组织，郭瑞鑫演示。先看一条正常流程，再看一条被拦截的方案。",
     "记录卡在哪一步、补测几次、花了多久，并明确下一步由谁跟进。"),
)):
    y = 162+i*60
    line(y)
    t(L, y+22, date, 11.2, navy, True)
    t(L, y+42, name, 10.8, teal, True)
    t(L+102, y+22, first, 10.9)
    t(L+102, y+42, second, 10.9)
line(402)
t(L, 433, "实拍怎么准备", 15, navy, True)
t(R, 432, "首批数据名：scene_real_v1", 10, light, False, True)
for i, (label, a, b) in enumerate((
    ("柜格与物品", "选一个内宽 35 至 50 cm 的柜格，放 4 至 5 件日用品。建议包含固定插排、",
     "翻盖盒、圆柱杯和硬盒。手量柜格与物品的宽、深、高，单独保存供验算。"),
    ("纸张与角点", "把 210 × 297 mm 的 A4 白纸压平。写清在柜外地面还是柜内底板，拍摄中不移动。",
     "至少从两个角度看清四角，按相同顺序记下像素位置，不套用合成图的角点。"),
    ("拍摄与交接", "手机 1 倍主摄拍 8 张清晰原图，覆盖正面、左右斜角和高低角度，上下各留 15%。",
     "全程不挪物品，保留原始方向信息。原图受控传递，不发群聊、不上传 GitHub。"),
)):
    y = 461+i*55
    t(L, y, label, 11.3, teal, True)
    t(L+82, y, a, 10.85)
    t(L+82, y+20, b, 10.85)

rect(L, 609, R-L, 61, "#F1F5F8")
t(L+13, 631, "如果原图、算力或可执行方案还没齐", 11.5, navy, True)
t(L+13, 653, "改交合成回放或人工诊断，标清来源和缺项。没有真人试走，就写“未执行”，不算实拍通过。", 10.65)
t(L, 701, "群内回复格式", 14, navy, True)
t(R, 700, "打开 GitHub 私有仓库  >", 10.2, teal, True, True, url=URL)
t(L, 726, "姓名  /  认领任务或调整建议  /  预计工时  /  还缺什么  /  预计交付日", 11.5, teal, True)
t(L, 750, "有仓库权限：点击第一页的任务编号回复，周五提交分支和草稿 PR，附复现说明。", 10.9)
t(L, 770, "暂时没有权限：在群里确认，把脱敏成果和说明发给贺虹博统一归档。", 10.9)
pdf.showPage()
pdf.save()
print(OUT.name)
