"""Build this self-contained team handoff (Windows, YaHei, ReportLab 4.4)."""
from math import atan2, cos, sin
from pathlib import Path
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "team" / "MARS_项目交接与独立探索任务_20261221-1227.pdf"
REPO = "https://github.com/Lingfengalg/mars-platform"
REF = "codex/20261214-triscale-week-plan"
TREE = REPO + "/tree/" + REF
BLOB = REPO + "/blob/" + REF
ARCHIVE = REPO + "/archive/refs/heads/" + REF + ".zip"
PHOTOS = TREE + "/ai-storage-assistant/role_a_recon/data/dev_synthetic_cabinet/00_raw_images"
for tag, name in [("R", "msyh.ttc"), ("B", "msyhbd.ttc")]:
    pdfmetrics.registerFont(TTFont(tag, str(Path("C:/Windows/Fonts") / name), subfontIndex=0))
W, H = A4
L, R = 36, W-36
C = Canvas(str(OUT), pagesize=A4, pageCompression=1, invariant=1)
C.setTitle("MARS 项目交接与独立探索任务（群发版） | 2026.12.21 至 12.27")
C.setAuthor("MARS 项目组")
C.setSubject("北邮雏雁计划 | 独立选题、GitHub 与 Agent 上手、三臂标定件试打")
navy, ink, muted = "#112F46", "#233F51", "#506777"
teal, blue, rust, amber = "#006C60", "#225997", "#A54422", "#B55B28"
pale, fog, line = "#E6F5EF", "#F1F5F8", "#CFDBE0"


def t(x, y, text, size=11.2, color=ink, b=False, align="left", limit=R, url=None):
    face = "B" if b else "R"
    width = pdfmetrics.stringWidth(text, face, size)
    left = x - {"left": 0, "right": width, "center": width/2}[align]
    assert left >= L-1 and left + width <= limit + 0.1, (text, round(left+width-limit, 1), left)
    C.setFillColor(HexColor(color))
    C.setFont(face, size)
    C.drawString(left, H-y, text)
    if url:
        C.linkURL(url, (left, H-y-3, left+width, H-y+size), relative=0, thickness=0)


def box(x, y, w, h, fill, edge=None, radius=0):
    C.setLineWidth(1)
    C.setFillColor(HexColor(fill))
    if edge:
        C.setStrokeColor(HexColor(edge))
    C.roundRect(x, H-y-h, w, h, radius, fill=1, stroke=int(edge is not None))


def seg(x, y, xx, yy, color=line, width=0.7, dash=False):
    C.setStrokeColor(HexColor(color))
    C.setLineWidth(width)
    C.setDash([3, 2] if dash else [])
    C.line(x, H-y, xx, H-yy)
    C.setDash([])


def arrow(x, y, xx, yy, col=teal):
    a = atan2(yy-y, xx-x)
    seg(x, y, xx, yy, col, 1.3)
    for r in (a-0.49, a+0.49):
        seg(xx, yy, xx-5*cos(r), yy-5*sin(r), col, 1.3)


def anchor(page, label, title, sub):
    C.bookmarkPage(str(page))
    C.addOutlineEntry(title, str(page))
    box(L, 29, 4, 15, teal)
    t(L+11, 42, "MARS", 14, navy, True)
    t(L+68, 41, "北京邮电大学   /   雏雁计划", 10.2, muted)
    t(R, 41, label, 10.3, teal, True, "right")
    seg(L, 55, R, 55)
    t(L, 91, title, 23, navy, True)
    t(L, 116, sub, 11.3)
    seg(L, 791, R, 791)
    t(L, 812, "MARS    /    多模态感知与三维重建智能收纳系统", 9.3, muted)
    t(R, 812, f"2026.12.21 至 12.27       {page}  /  5", 9.5, muted, True, "right")
    if page != 1:
        t(365, 812, "返回分工", 9.4, teal, True)
        C.linkRect("", "1", (361, H-817, 411, H-800), relative=0, thickness=0)


def section(y, title, side=""):
    t(L, y, title, 15.2, navy, True)
    if side:
        t(R, y-1, side, 10.2, muted, False, "right")


def highlight(y, title, body, color=teal):
    box(L, y, R-L, 59, pale if color == teal else fog)
    box(L, y, 3, 59, color)
    t(L+14, y+23, title, 13, color, True)
    t(L+14, y+45, body, 10.85, ink)


def jump(x, y, title, page, right=False):
    t(x, y, title, 10.6, teal, True, "right" if right else "left")
    w = pdfmetrics.stringWidth(title, "B", 10.6)
    start = x-w if right else x
    seg(start, y+4, start+w, y+4, teal)
    C.linkRect("", str(page), (start-1, H-y-6, start+w+1, H-y+12), relative=0, thickness=0)


anchor(1, "群发版    /    2026.12.14 更新", "MARS 项目交接与独立探索任务",
       "12 月 21 日至 27 日，四名同学各挑一个好奇的问题，做一次小尝试，把一页结果私发给贺虹博。")
highlight(137, "12 月 25 日（周五）交一次，12 月 27 日（周日）由贺虹博汇总。",
          "自己选材料，自己做，不等其他人的结果。不统一数据、不互评、不联调。本版替代旧周任务。")
t(L, 225, "公开仓库", 11.6, navy, True)
t(L+65, 225, REPO, 11.9, blue, True, url=REPO)
seg(L+65, 229, L+65+pdfmetrics.stringWidth(REPO, "B", 11.9), 229, blue)
jump(R, 225, "第 4 页   用 Agent 读项目", 4, True)
t(L, 254, "MARS 希望用几张柜格照片判断物品能否放下、是否方便拿取。目前能回放合成柜数据，", 11.15)
t(L, 275, "也能按给定尺寸排布。真实宿舍从拍摄到照着摆放，还没有完整验证。", 11.15)
t(L, 300, "三臂标定件预计 12 月 14 日晚打好。拿到后先测量，其他人照常开工。", 10.8, navy, True)
jump(R, 300, "第 5 页   试打与汇总", 5, True)
section(334, "找到自己的方向", "建议每人 4 至 6 小时   /   点击姓名所在行跳转")
for i, (name, topic, outcome, page) in enumerate([
    ("杨士杰", "怎么拍，能少漏掉一些细节？", "拍摄路线或补拍提示", 2),
    ("杜晟铭", "两件东西长得一样，怎么区分？", "易混案例或辨认办法", 2),
    ("耿東轩", "哪些尺寸看得见，哪些只能量？", "尺寸判断图或测量小实验", 3),
    ("郭瑞鑫", "放得进去，为什么还是不好用？", "摆法对比或操作草图", 3),
    ("贺虹博", "哪些发现值得下轮尝试？", "收齐后整理成一页建议", 5),
]):
    y = 349+i*39
    seg(L, y, R, y)
    t(L+3, y+25, name, 12.4, navy, True)
    t(L+78, y+25, topic, 11.2)
    t(L+302, y+25, outcome, 10.9, muted)
    t(R-4, y+25, f"第 {page} 页", 10.3, teal, True, "right")
    C.linkRect("", str(page), (L, H-y-38, R, H-y), relative=0, thickness=0)
seg(L, 544, R, 544)
section(577, "只交一页，按这四行写", "一张带字的图、一页文档或一页幻灯片都可以")
for i, (label, hint) in enumerate([
    ("问题", "我想知道什么？只写一个问题，允许换成同方向里自己更感兴趣的题目。"),
    ("做法", "用了什么材料，做了什么比较？写明是实拍观察、合成回放、手绘推演还是资料调研。"),
    ("发现", "放一张标注图或一个小表，写一句它能说明什么。不确定或没效果，也可以交。"),
    ("建议", "写一句能直接放进项目周报的建议，并说明在哪种情况下还不能这样做。"),
]):
    t(L, 606+27*i, label, 11.6, teal, True)
    t(L+51, 606+27*i, hint, 10.95)
box(L, 711, R-L, 62, fog)
t(L+13, 735, "文件名：姓名_短题目    例如：杨士杰_柜角怎么拍", 11.8, navy, True)
t(L+13, 757, "直接私发贺虹博，不用提交 GitHub。示意图或局部照片请避开人脸、姓名、门牌及其他个人信息。", 10.45)
C.showPage()


def diagram(x, y, kind):
    """Small explanatory diagrams: all options, not experimental results."""
    box(x, y, 142, 122, fog, radius=4)
    def label(dx, dy, s, col=muted, size=9):
        t(x+dx, y+dy, s, size, col, True, "center", x+142)
    def bar(dx, dy, w, h, col, edge=None):
        box(x+dx, y+dy, w, h, col, edge)
    if kind == 1:
        bar(20, 13, 102, 4, navy)
        bar(20, 16, 4, 36, navy)
        bar(118, 16, 4, 36, navy)
        bar(33, 21, 24, 18, "#FFD7B9", amber)
        bar(64, 30, 32, 23, "#B2DFD2", teal)
        for a, b in [(22, 82), (71, 91), (120, 82)]:
            bar(a-6, b-5, 12, 9, teal)
            arrow(x+a, y+b-9, x+a+(71-a)*0.55, y+53)
        label(71, 112, "俯视示意：换拍摄位置")
    elif kind == 2:
        for offset in [0, 46]:
            for a in (24, 77):
                bar(a, 12+offset, 39, 28, "#D4E6FA", blue)
                bar(a-1, 11+offset, 41, 5, blue)
            if offset == 0:
                bar(34, 24, 6, 7, rust)
                bar(87, 24, 6, 7, teal)
            else:
                bar(22, 70, 96, 16, "#A7B6C0")
        label(71, 52, "标记可见", blue)
        label(71, 108, "标记被挡住了", muted)
    elif kind == 3:
        for dx, length, caption in [(17, 13, "薄"), (78, 28, "厚")]:
            left = x+dx
            bar(dx, 37, 32, 36, "#D1EDE5", teal)
            h = length*0.60
            for xx, yy in [(left, y+37), (left+32, y+37), (left+32, y+73)]:
                seg(xx, yy, xx+length, yy-h, teal, 1)
            seg(left+length, y+37-h, left+32+length, y+37-h, teal, 1)
            seg(left+32+length, y+37-h, left+32+length, y+73-h, teal, 1)
            label(dx+16, 88, caption, teal)
        label(71, 111, "正面相同，深度不同")
    else:
        for dx, gap in [(12, 9), (77, 28)]:
            bar(dx, 48-gap, 53, 4, navy)
            bar(dx, 81, 53, 4, navy)
            bar(dx+7, 52, 39, 29, "#C4DBF6", blue)
            bar(dx+6, 52, 41, 4, blue)
            bar(dx+7, 52-gap, 39, gap, "#FBD3BD" if gap == 9 else "#B1E6D7")
        label(38, 15, "摆法一", muted)
        label(104, 15, "摆法二", muted)
        label(71, 108, "盒盖上方留了多少空？")

def topic(y, kind, name, title, question, options, start, output):
    col = teal if kind % 2 else blue
    seg(L, y, R, y)
    t(L, y+34, name, 17.4, navy, True)
    t(L+80, y+33, title, 14.2, col, True)
    t(R, y+33, "任选一个方向，也可以自己出题", 9.7, muted, False, "right")
    t(L, y+61, question, 11.8, ink, True)
    diagram(L, y+78, kind)
    for i, (tag, a, b) in enumerate(options):
        top = y+91+i*46
        t(L+159, top, tag, 10.9, col, True)
        t(L+221, top, a, 10.85)
        t(L+221, top+17, b, 10.85)
    t(L, y+230, "最简做法", 11, muted, True)
    t(L+66, y+230, start, 10.85)
    box(L, y+248, R-L, 42, pale if kind % 2 else "#EBF3FC")
    t(L+11, y+274, "一页示例", 11.1, col, True)
    t(L+79, y+274, output, 10.9)


def end_topics():
    t(L, 771, "最迟 12 月 25 日发给贺虹博   /   写清问题、做法、发现、建议。配图仅为选题示意。", 10.2, muted)
    C.showPage()


anchor(2, "独立选题    /    拍摄与辨认", "怎么拍清楚，怎么认得准？",
       "只做自己名字下面的一个小题。手机、纸笔就能开始，不必先跑模型，也不用使用同一组照片。")
topic(137, 1, "杨士杰", "拍摄路线与补拍提示",
      "如果用户只愿意多拍一张，你希望他站在哪里？", [
      ("换位置", "一个盒子保持不动，试正面、侧面或略俯拍。", "哪张多露出了一条边？哪张几乎没增加信息？"),
      ("少拍几张", "自选同场景的 4 张与 8 张照片，看哪些柜角仍被挡住。", "也可点第 4 页的合成图链接，比较能看清几处。"),
      ("换个问法", "设计一个拍摄引导画面，或写一句让人听得懂的提示。", "例如，用户无法向右走时，还能怎样补拍？")],
      "用一本书挡住纸盒一角，拍两张，圈出新露出的边。没有相机也可画俯视图。",
      "两张对照图、一个箭头和一句补拍提示。能看见更多，不等于尺寸一定更准。")
topic(450, 2, "杜晟铭", "相似物品与遮挡",
      "两个相似的盒子换个角度再看，什么线索能让人分清它们？", [
      ("看细节", "挑两件外观相近的物品。试试贴纸、瓶盖或小缺口，", "看换角度后哪种线索还在，哪种会消失。"),
      ("找误判", "让两件东西互相遮挡，或让一条线缆紧贴盒子。", "画出最容易被当作一件的地方，试着让它们更好分。"),
      ("允许存疑", "如果实在分不清，设计一句最省事的询问，", "或者画出一个让用户点一下就能区分的界面。")],
      "拿两个同款杯子，给一个贴纸，再遮住贴纸。画出你能确定和不能确定的部分。",
      "一组易混图和一句辨认建议。手工观察只说明线索是否可见，不代表模型准确率。")
end_topics()

anchor(3, "独立选题    /    尺寸与使用", "尺寸能信吗，放好后好用吗？",
       "自带纸盒、书本和尺子，或直接画图即可。拿得到三臂件可加一次对照，不需要别人提供点云。")
topic(137, 3, "耿東轩", "尺寸判断与测量方法",
      "看不到物品背面时，怎样判断该补拍、该手量，还是暂时不报尺寸？", [
      ("找反例", "画两个正面相同、深度不同的盒子。只给正面，", "什么能量、什么不能量？增加哪条边能消除歧义？"),
      ("换参照", "把复测过的三臂件放在盒子前后，比较哪些端点可见。", "没有打印件就用 A4 纸，比较四角被挡住的情况。"),
      ("想新工具", "画一个能折叠、能夹在柜沿或能露出刻度的参照物。", "标出测量起点和终点，再画一个它不适用的场景。")],
      "手绘两个宽高相同、深度分别为 80 和 160 mm 的盒子。标为假设，别当实测。",
      "一张尺寸判断图和一条补测建议。A4 只作平面参考，不能单独验证高度。")
topic(450, 4, "郭瑞鑫", "收纳体验与取放路径",
      "有两种摆法都放得下，你每天会更愿意用哪一种？", [
      ("少搬几次", "选一件每天会用的东西，设计两种摆法。", "只数取出它之前，要先挪开几件别的物品。"),
      ("能否开盖", "找个翻盖盒，比较两种上方留空方式。", "画出盒盖转动范围，看哪一步会碰到层板或别的盒子。"),
      ("换个目标", "把“尽量塞满”改成单手取用、夜间摸取或两人共用。", "给一个新的摆法，说清它方便在哪、牺牲了什么。")],
      "纸上画一个柜格、三件物品。选一件常用物，分别放前排和后排，画出取用步骤。",
      "两幅摆法图、一个比较指标和一条取放规则。纸面推演和真人试用分开写。")
end_topics()

anchor(4, "可选工具    /    GitHub 与 Agent", "怎么让 Agent 读项目？",
       "任选一种方式打开项目，再发下方提示词。只读资料，不用装环境、跑代码或提交。")
box(L, 135, R-L, 65, fog)
t(L+13, 159, "GitHub 公开仓库", 11.7, navy, True)
t(L+128, 159, REPO, 11.9, blue, True, url=REPO)
t(L+13, 183, "本周分支", 10.8, muted, True)
t(L+78, 183, REF, 10.8, navy, True, url=TREE)
t(R-14, 183, "打开交接资料  /  PR #6", 10.6, teal, True, "right", url=REPO+"/pull/6")
section(232, "01   选一种打开方式", "不需要提供账号、口令或令牌")
for y, label, a, b in [
    (260, "在线读取", "把本 PDF 和下方提示词发给能打开网页的 Agent，先让它列出读过的文件。",
     "若只能看到仓库首页，改用下面的 ZIP 或 Git 方式。"),
    (313, "下载 ZIP", "点左侧链接下载并解压。用本地 Agent 打开含 README.md 和 AGENTS.md 的目录。",
     "若只支持传文件，上传这两份说明、team/2026-12-21.md 和相关材料即可。"),
    (366, "使用 Git", "在终端执行下面两行，再用 Codex 或其他本地 Agent 打开 MARS 文件夹。", ""),
]:
    t(L, y, label, 11.6, teal if y == 313 else navy, True, url=ARCHIVE if y == 313 else None)
    if y == 313:
        seg(L, y+4, L+48, y+4, teal)
    t(L+81, y, a, 10.8)
    if b:
        t(L+81, y+19, b, 10.8)
box(L, 380, R-L, 54, navy, radius=3)
t(L+13, 401, "git clone https://github.com/Lingfengalg/mars-platform.git MARS", 11.2, "#F3FCFC")
t(L+13, 421, "git -C MARS switch codex/20261214-triscale-week-plan", 11.2, "#F3FCFC")
section(467, "02   复制给 Agent", "把两个方括号里的文字换成自己的内容")
box(L, 483, R-L, 180, pale)
prompt = [
    "我负责 MARS 的【小题，例如柜角怎么拍】，手头有【材料，例如手机、书和纸盒】。",
    "请只读 https://github.com/Lingfengalg/mars-platform 或我打开的本地目录。",
    "使用分支 codex/20261214-triscale-week-plan，周任务以本次群发 PDF 为准。",
    "先看 README.md、AGENTS.md、team/2026-12-21.md，再看技术交接第 2 章和相关评审。",
    "请先列出实际读到的文件路径和要点。读不到就告诉我缺什么，不要猜测仓库内容。",
    "给三个不同思路，推荐一个我在 4 至 6 小时内能独立完成、不必等打印件的方案。",
    "列出操作步骤和记录表。等我提供观察后，按问题、做法、发现、建议写一页。",
    "区分实测、推演和已有案例。没有数据就留空。不要改代码、推送、发帖或上传资料。",
]
for i, row in enumerate(prompt):
    t(L+13, 505+20*i, row, 10.8, ink)
t(L, 693, "03   怎么确认它读对了？", 13.6, navy, True)
t(L, 717, "让它说出 team/2026-12-21.md 里你的选题和交付日。若它仍要求互评或联调，先核对分支。", 10.8)
t(L, 736, "若分支已合并或链接打不开，就把这份 PDF 和所需文件直接交给它。不要上传私人原图。", 10.8)
for x, label, dest in [
    (L, "本周分工", BLOB+"/team/2026-12-21.md"),
    (L+103, "合成柜示例图", PHOTOS),
    (L+235, "技术评审与旧案例", BLOB+"/reviews/MARS-review-20261214/MARS-review.md"),
    (L+405, "工程交接目录", TREE+"/mars-platform/docs"),
]:
    t(x, 766, label, 10.6, teal, True, url=dest)
    seg(x, 770, x+len(label)*10.6, 770, teal)
C.showPage()


anchor(5, "试打记录    /    负责人汇总", "今晚看首件，下周日汇总",
       "首件由实际拿到它的人记录一次，不给其他人增加前置任务。四位同学的独立作业照常进行。")
section(151, "12 月 14 日晚   /   三臂件预计打印完成", "拿件人操作，未收到不填数")
t(L, 178, "等首件冷却后去掉裙边，检查三臂是否翘曲、十字槽是否清楚。需要描线时用对比色细笔，只描槽内。", 10.55)
t(L, 198, "用游标卡尺每轴测 3 次，保留原始读数和均值；避开底沿外扩和凹槽。没有卡尺就标“待测”。", 10.65)
# Front elevation of the marker. Z spans the two top planes, not the total height.
box(L, 217, 180, 141, fog, radius=4)
x0, y0 = L+51, 238
box(x0, y0, 12, 84, teal)
box(x0, y0+72, 115, 12, teal)
for yy in (y0, y0+72):
    seg(x0+14, yy, x0+51, yy, teal, 0.8, True)
arrow(x0+42, y0+35, x0+42, y0, teal)
arrow(x0+42, y0+37, x0+42, y0+72, teal)
t(x0+49, y0+38, "Z = 60", 10.4, teal, True)
for yy in (y0, y0+84):
    seg(x0-20, yy, x0-2, yy, muted, 0.8, True)
arrow(x0-14, y0+42, x0-14, y0, muted)
arrow(x0-14, y0+42, x0-14, y0+84, muted)
t(x0-18, y0+45, "70", 10.2, muted, True, "right")
t(L+90, 346, "正视示意   /   单位 mm", 9.6, muted, True, "center")
t(L+199, 237, "总高 70 mm，标定高度 60 mm", 13.1, navy, True)
for j, row in enumerate([
    "X、Y 量相对外端面，标称值分别为 120、90 mm。",
    "Z 从水平臂上表面量到柱顶，别量总高或两处十字的斜距。",
    "各轴均值与标称值之差的绝对值都不超过 0.3 mm，",
    "才按项目约定用于标定。用实测均值，不直接用标称值。",
    "另量一条柜内边做验算，不拿标定边验证自己。",
]):
    t(L+199, 261+20*j, row, 10.4, ink)
box(L, 371, R-L, 57, pale)
t(L+12, 393, "记录格式：件号  /  轴名  /  读数 1、2、3  /  均值  /  与标称值的偏差  /  可用或待测", 10.9, teal, True)
t(L+12, 414, "若延期或偏差超限，先用 A4 纸作平面参考，注明高度未独立验证。只交脱敏记录，不要求传原图。", 10.3)
section(466, "12 月 27 日   /   贺虹博汇总一页", "缺项留空，收到哪份就用哪份")
box(L, 481, R-L, 30, navy)
for x, title in [(L+10, "来源"), (L+92, "从一页结果中提取"), (L+334, "放进项目的哪里")]:
    t(x, 501, title, 10.8, "#FFFFFF", True)
for i, (name, evidence, dest) in enumerate([
    ("杨士杰", "补拍哪个角度能看到原本被挡住的边", "拍摄提示或补拍条件"),
    ("杜晟铭", "一个易混案例和可用的辨认线索", "易混案例库或澄清问题"),
    ("耿東轩", "哪个尺寸不可信，怎么补测", "尺寸提示或测量建议"),
    ("郭瑞鑫", "哪种摆法更顺手，代价是什么", "摆放偏好或操作提示"),
]):
    y = 511+i*30
    if i % 2 == 0:
        box(L, y, R-L, 30, fog)
    t(L+10, y+20, name, 10.95, navy, True)
    t(L+92, y+20, evidence, 10.65, ink, limit=L+328)
    t(L+334, y+20, dest, 10.65, teal)
seg(L, 631, R, 631)
t(L, 654, "保留每条证据的来源和适用条件。不同样例不合算一个准确率。最后选一件最值得继续验证的事。", 10.65)
box(L, 673, R-L, 103, fog)
t(L+12, 695, "一页成果示范   /   旧评审 V02，非本周新实验", 11.5, navy, True)
for i, row in enumerate([
    "问题：只看正面能判断盒子有多深吗？    做法：查看只提供正面点的合成测试。",
    "发现：正面点覆盖 180 × 120 mm，旧程序输出 5 mm 深度，但未观察到背面。",
    "建议：先显示“深度待测”，请用户补拍或手量，不能直接用 5 mm 排布。",
]):
    t(L+12, 719+i*20, row, 10.5, ink)
C.showPage()
C.save()
print(OUT.name)
