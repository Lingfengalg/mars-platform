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
for tag, name in [("R", "msyh.ttc"), ("B", "msyhbd.ttc")]:
    pdfmetrics.registerFont(TTFont(tag, str(Path("C:/Windows/Fonts") / name), subfontIndex=0))
W, H = A4
L, R = 36, W-36
C = Canvas(str(OUT), pagesize=A4, pageCompression=1, invariant=1)
C.setTitle("MARS 项目交接与独立探索任务 | 2026.12.21 至 12.27")
C.setAuthor("MARS 项目组")
C.setSubject("北邮雏雁计划 | 四个独立选题，一次交付，负责人汇总")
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
    t(R, 812, f"2026.12.21 至 12.27       {page}  /  4", 9.5, muted, True, "right")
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


anchor(1, "项目交接    /    2026.12.14 更新", "MARS 项目交接与独立探索任务",
       "12 月 21 日至 27 日，每人选一个自己好奇的问题，做一个小尝试，把一页结果直接发给贺虹博。")
highlight(137, "12 月 25 日（周五）交一次，12 月 27 日（周日）由贺虹博汇总。",
          "各用自己的材料，独立完成。不需要统一数据、开会、互评或联调。以下安排替代上一版周任务。")
section(231, "项目做到哪了")
t(L, 255, "我们想让同学拍几张柜子照片，就能知道东西放不放得下、放好后是否方便取用。")
t(L, 276, "目前能回放合成柜的三维数据，也能用给定尺寸排布。真实宿舍从拍照到照着摆，还没完整验证。")
t(L, 297, "三臂标定件尚未打印完成。需要尺度参考时可用 A4 纸；它不能单独验证高度方向。")
section(334, "找到自己的方向", "建议每人 4 至 6 小时   /   点击姓名所在行跳转")
for i, (name, topic, outcome, page) in enumerate([
    ("杨士杰", "怎么拍，能少漏掉一些细节？", "拍摄路线或补拍提示", 2),
    ("杜晟铭", "两件东西长得一样，怎么区分？", "易混案例或辨认办法", 2),
    ("耿東轩", "哪些尺寸看得见，哪些只能量？", "尺寸判断图或测量小实验", 3),
    ("郭瑞鑫", "放得进去，为什么还是不好用？", "摆法对比或操作草图", 3),
    ("贺虹博", "哪些发现值得下轮尝试？", "收齐后整理成一页建议", 4),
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
t(L+13, 757, "直接私发贺虹博，不要求上传仓库。只交脱敏示意或局部图，避开人脸、姓名、门牌和私人物品。", 10.45)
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
      ("少拍几张", "自选同场景的 4 张与 8 张照片，看哪些柜角仍被挡住。", "也可用第 4 页的合成图，比较各自能看清几处。"),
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
       "可用自带的纸盒、书本、尺子或自画尺寸图。三臂件没到也能做，不需要任何人的点云或识别结果。")
topic(137, 3, "耿東轩", "尺寸判断与测量方法",
      "看不到物品背面时，怎样判断该补拍、该手量，还是暂时不报尺寸？", [
      ("找反例", "画两个正面相同、深度不同的盒子。只给正面，", "什么能量、什么不能量？增加哪条边能消除歧义？"),
      ("换参照", "用尺子或 A4 纸研究摆放位置。比如同一只纸盒，", "参照物靠近和远离盒子时，哪些读数会受影响？"),
      ("想新工具", "画一个能折叠、能夹在柜沿或能露出刻度的参照物。", "标出测量起点和终点，再画一个它不适用的场景。")],
      "手绘两个宽高相同、深度分别为 80 和 160 mm 的盒子。标为假设，别当实测。",
      "一张能测与不能测的示意图，加一条补测建议。纸面参照不等于高度已验证。")
topic(450, 4, "郭瑞鑫", "收纳体验与取放路径",
      "有两种摆法都放得下，你每天会更愿意用哪一种？", [
      ("少搬几次", "选一件每天会用的东西，设计两种摆法。", "只数取出它之前，要先挪开几件别的物品。"),
      ("能否开盖", "找个翻盖盒，比较两种上方留空方式。", "画出盒盖转动范围，看哪一步会碰到层板或别的盒子。"),
      ("换个目标", "把“尽量塞满”改成单手取用、夜间摸取或两人共用。", "给一个新的摆法，说清它方便在哪、牺牲了什么。")],
      "纸上画一个柜格、三件物品。选一件常用物，分别放前排和后排，画出取用步骤。",
      "两幅摆法图、一个比较指标和一条取放规则。纸面推演和真人试用分开写。")
end_topics()

anchor(4, "负责人页    /    贺虹博", "收齐后，怎样整合成一页？",
       "成员交完即结束。贺虹博在 12 月 27 日汇总，不用先准备公共数据，也不要求大家再改同一份稿。")
section(154, "按这四行整理", "没有收到的方向留空，其他结果照常使用")
box(L, 170, R-L, 32, navy)
for x, title in [(L+10, "来源"), (L+92, "从对方材料中摘什么"), (L+334, "可以放进项目的哪里")]:
    t(x, 191, title, 10.7, "#FFFFFF", True)
for i, (name, evidence, dest) in enumerate([
    ("杨士杰", "哪张图补上了哪个盲区，附对照图", "拍摄提示或补拍条件"),
    ("杜晟铭", "一组容易认错的物品和判断依据", "易混案例库或澄清问题"),
    ("耿東轩", "哪个尺寸不可信，怎样能多拿到一条证据", "尺寸提示或手量建议"),
    ("郭瑞鑫", "哪一种摆法更顺手，代价是什么", "摆放偏好或操作提示"),
]):
    y = 202+i*34
    if i % 2 == 0:
        box(L, y, R-L, 34, fog)
    t(L+10, y+22, name, 11, navy, True)
    t(L+92, y+22, evidence, 10.65, ink, limit=L+330)
    t(L+334, y+22, dest, 10.65, teal)
seg(L, 338, R, 338)
t(L, 364, "保留每条发现的来源和适用条件。不同样例不合算一个准确率，有分歧就并列写出各自的条件。", 10.85)
t(L, 385, "结尾只选一件最值得继续试的事：它能避免什么错误？用什么最小实验可以验证？", 10.85)
section(425, "一页成果怎么写", "示范用旧案例，不是本周新增成果")
box(L, 441, R-L, 144, pale)
for i, (tag, text) in enumerate([
    ("问题", "只看物品正面，能不能确定它有多深？"),
    ("做法", "引用 12 月 14 日技术评审 V02：在合成测试中，只给算法一片正面点。"),
    ("发现", "正面点的范围是 180 × 120 mm。旧程序给出了 5 mm 深度，但并没看到背面。"),
    ("建议", "看不到后沿时显示“深度待测”，请用户补拍或手量，别拿 5 mm 直接排布。"),
]):
    t(L+13, 466+27*i, tag, 11.1, teal, True)
    t(L+60, 466+27*i, text, 10.65)
t(L+13, 570, "证据小表    |    已知：正面宽高     |     缺失：背面位置     |     输出：5 mm，不能采信", 10.1, muted)
section(622, "交接给后续开发时")
for i, row in enumerate([
    "这些材料是待验证的想法，不直接改主程序。保留原始证据，标清实拍、合成、手绘或调研。",
    "真正接入时，尺度要有明确来源；先校正柜体坐标，再拟合物品。掩码过滤后在三维中判断身份。",
    "遮挡要提示，不能猜盒子深度。模型属性经三次独立调用，逐次清洗后投票；偏好要用户确认，可撤回。",
    "负责人将脱敏材料按姓名归档，原始照片和个人信息不入库。下方链接仅供已有权限的成员选用。",
]):
    t(L, 648+23*i, row, 10.7)
for x, label, target in [
    (L, "项目私有库", ""),
    (L+111, "合成柜示例图", "/tree/main/ai-storage-assistant/role_a_recon/data/dev_synthetic_cabinet/00_raw_images"),
    (L+244, "技术评审与旧案例", "/blob/main/reviews/MARS-review-20261214/MARS-review.md"),
    (L+405, "六条工程约定", "/blob/main/AGENTS.md"),
]:
    t(x, 761, label, 10.5, teal, True, url=REPO+target)
    seg(x, 765, x+len(label)*10.5, 765, teal)
C.showPage()
C.save()
print(OUT.name)
