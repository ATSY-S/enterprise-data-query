# -*- coding: utf-8 -*-
"""开题报告插图（图1~图4）——按学术插图规范重绘，坐标单位均为厘米（cm）。

规范要点：
  1. 画布按最终嵌入尺寸 14.0 cm 宽、300 dpi 绘制，图内字号即印刷字号（正文 6.2~7.4 pt）。
  2. 中文正文用宋体（STSong）、标题用黑体（SimHei），西文与数字沿用同族衬线体。
  3. 语义化用色：浅灰＝数据/起止，浅蓝＝系统关键处理，浅红＝异常/拒绝，白＝一般处理；
     同一含义在各图中颜色一致。
  4. 流程符号遵循常规：圆角框＝起止，矩形＝处理，菱形＝判定，折线连接并加“是/否”标注。
  5. 线宽 0.7 pt，箭头 1.7 mm，连接线正交走线、尽量不交叉。

运行方式（项目根目录）：
    .venv/Scripts/python.exe docs/figures/make_figures.py
输出：docs/figures/fig1_architecture.png 等 4 张 300 dpi 图片。
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon, Rectangle

PT = 0.0352778          # 1 pt = 0.0352778 cm
FAM_BODY = "STSong"     # 宋体（正文）
FAM_HEAD = "SimHei"     # 黑体（标题/强调）

INK = "#1A1A1A"
EDGE = "#333333"
ARROW = "#333333"
MUTED = "#595959"

NAVY = "#2F4A6B"       # 关键处理描边（低饱和深蓝）
NAVY_L = "#E6EDF6"     # 关键处理浅底
CARD_F = "#F4F6F9"
CARD_E = "#AEB6C2"
ITEM_E = "#C3C9D2"
GREY_F = "#F0F0F0"
GREY_E = "#7F7F7F"
GREY_L = "#FAFAFA"

OUT = os.path.dirname(os.path.abspath(__file__))
DPI = 300


# ----------------------------------------------------------------------------
# 基础绘图工具
# ----------------------------------------------------------------------------
def new_fig(w, h):
    fig = plt.figure(figsize=(w / 2.54, h / 2.54), dpi=DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax


FS = 1.05               # 全图字号统一放大系数（相对设计字号）


def txt(ax, x, y, s, fs=7.0, head=False, color=INK, ha="center", va="center", ls=1.2, **kw):
    return ax.text(x, y, s, fontsize=fs * FS, color=color, ha=ha, va=va,
                   fontfamily=FAM_HEAD if head else FAM_BODY, linespacing=ls, zorder=6, **kw)


def stack(ax, cx, cy, items):
    """在 (cx, cy) 处垂直居中堆叠多行文字。items: [(text, fs, head, color)]"""
    hs = [fs * FS * PT * 1.28 for (_, fs, _, _) in items]
    y = cy + sum(hs) / 2
    for (s, fs, head, color), h in zip(items, hs):
        txt(ax, cx, y - h / 2, s, fs=fs, head=head, color=color)
        y -= h


def rect(ax, x, y, w, h, fc="#FFFFFF", ec=EDGE, lw=0.7, radius=0.0, ls="-", z=2):
    if radius > 0:
        p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={radius}",
                           linewidth=lw, edgecolor=ec, facecolor=fc, linestyle=ls,
                           zorder=z, mutation_aspect=1)
    else:
        p = Rectangle((x, y), w, h, linewidth=lw, edgecolor=ec, facecolor=fc,
                      linestyle=ls, zorder=z)
    ax.add_patch(p)
    return p


def node(ax, x, y, w, h, title, subs=(), fc="#FFFFFF", ec=EDGE, lw=0.7, tfs=7.2, sfs=6.2,
         tcolor=INK, scolor=INK, radius=0.0, ls="-", head=True, z=2):
    rect(ax, x, y, w, h, fc=fc, ec=ec, lw=lw, radius=radius, ls=ls, z=z)
    items = [(title, tfs, head, tcolor)] + [(s, sfs, False, scolor) for s in subs]
    stack(ax, x + w / 2, y + h / 2, items)


def diamond(ax, cx, cy, hw, hh, lines, fs=6.8, fc="#FFFFFF", ec=EDGE, lw=0.7):
    pts = [(cx, cy + hh), (cx + hw, cy), (cx, cy - hh), (cx - hw, cy)]
    ax.add_patch(Polygon(pts, closed=True, facecolor=fc, edgecolor=ec, lw=lw, zorder=2))
    ax.text(cx, cy, "\n".join(lines), fontsize=fs * FS, color=INK, ha="center", va="center",
            fontfamily=FAM_BODY, linespacing=1.15, zorder=6)


def _head(ax, p_tail, p_tip, color, hl=0.17, hw=0.072):
    dx, dy = p_tip[0] - p_tail[0], p_tip[1] - p_tail[1]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    bx, by = p_tip[0] - ux * hl, p_tip[1] - uy * hl
    ax.add_patch(Polygon([p_tip, (bx + px * hw, by + py * hw), (bx - px * hw, by - py * hw)],
                         closed=True, facecolor=color, edgecolor="none", zorder=6))


def arrow(ax, pts, color=ARROW, lw=0.7, ls="-", start=False, end=True, z=4):
    """正交折线箭头；pts 为端点序列。"""
    pts = [tuple(p) for p in pts]
    line = list(pts)
    if end:
        line[-1] = (pts[-1][0] - (pts[-1][0] - pts[-2][0]) * 0.02,
                    pts[-1][1] - (pts[-1][1] - pts[-2][1]) * 0.02)
    if start:
        line[0] = (pts[0][0] + (pts[1][0] - pts[0][0]) * 0.02,
                   pts[0][1] + (pts[1][1] - pts[0][1]) * 0.02)
    ax.plot([p[0] for p in line], [p[1] for p in line], color=color, lw=lw, ls=ls,
            solid_capstyle="butt", solid_joinstyle="miter", zorder=z)
    if end:
        _head(ax, pts[-2], pts[-1], color)
    if start:
        _head(ax, pts[1], pts[0], color)


def save(fig, name):
    path = os.path.join(OUT, name)
    fig.savefig(path, dpi=DPI, facecolor="white")
    plt.close(fig)
    print("saved", path)


# ----------------------------------------------------------------------------
# 图1 系统总体架构
# ----------------------------------------------------------------------------
def fig_architecture():
    """分层架构图：自上而下为 用户 → 展示层 → 接口层 → 服务层 → 数据层，
    层间以成对的向下/向上箭头表示请求与响应，并标注协议/用途。"""
    W, H = 14.0, 9.00
    fig, ax = new_fig(W, H)
    tag_x, tag_w = 0.18, 2.36
    cx0 = 2.74

    # ---- 用户（入口） ----
    node(ax, 3.60, 8.30, 6.80, 0.52, "用户：业务用户、数据分析师、系统管理员",
         fc=GREY_F, ec=EDGE, tfs=6.9, radius=0.26, head=False)
    arrow(ax, [(7.00, 8.30), (7.00, 7.90)])
    txt(ax, 7.14, 8.10, "浏览器访问", fs=5.9, color=MUTED, ha="left")

    # ---- 四层外框与左侧层标签 ----
    layers = [
        (6.74, 1.16, "展示层", ["Vue 3、Element Plus", "ECharts，18 个页面"]),
        (5.16, 1.00, "接口层", ["FastAPI", "114 个接口"]),
        (1.84, 2.72, "服务层", ["9 大能力域", "93 项功能点"]),
        (0.18, 1.06, "数据层", ["业务库、元数据库", "大语言模型"]),
    ]
    for y, h, name, subs in layers:
        rect(ax, 0.18, y, 13.64, h, fc=GREY_L, ec="#C4CAD3", lw=0.6)
        rect(ax, tag_x, y, tag_w, h, fc="#E9ECF0", ec="#B6BDC7", lw=0.6)
        items = [(name, 8.4, True, INK)] + [(s, 5.9, False, MUTED) for s in subs]
        stack(ax, tag_x + tag_w / 2, y + h / 2, items)

    # ---- 展示层：18 个页面，两行文字 ----
    pages1 = "智能查询、数据概览、指标口径、数据导入、导入审批、数据源管理、评测平台、系统监控、系统设置"
    pages2 = "查询历史、我的收藏、我的账号、用户与角色、操作审计、我的申请、系统说明、协议与隐私、登录"
    txt(ax, 2.78, 7.50, pages1, fs=6.2, ha="left")
    txt(ax, 2.78, 7.12, pages2, fs=6.2, ha="left")

    # ---- 接口层 ----
    api = [("REST 业务接口", "/api/*"),
           ("SSE 流式问数", "/api/query/stream"),
           ("开放问数（API Key）", "/api/v1/query")]
    w = 3.54
    for i, (t, sub) in enumerate(api):
        node(ax, 2.75 + i * (w + 0.15), 5.24, w, 0.84, t, [sub],
             fc="#FFFFFF", ec=EDGE, tfs=7.2, sfs=6.3)

    # ---- 服务层：四组能力（组内条目为纯文字，不再套卡片） ----
    groups = [
        ("可信问数", ["多轮对话与澄清", "语义层口径注入", "SQL 生成与纠错重试", "SSE 步骤与缓存"]),
        ("质量与评测", ["导入质量校验", "导入审批", "批次回滚", "147 题评测与看板"]),
        ("洞察与分享", ["自动洞察", "图表与导出", "Word/PDF 报告", "只读分享与收藏"]),
        ("平台与治理", ["RBAC 与行级权限", "列级脱敏", "审计与 API Key", "监控告警与备份"]),
    ]
    gw, ggap = 2.65, 0.12
    for gi, (gt, items) in enumerate(groups):
        gx = cx0 + gi * (gw + ggap)
        rect(ax, gx, 2.42, gw, 2.04, fc=CARD_F, ec=CARD_E, lw=0.7)
        txt(ax, gx + gw / 2, 4.20, gt, fs=7.4, head=True, color=INK)
        ax.plot([gx + 0.22, gx + gw - 0.22], [4.02, 4.02], color="#D5DAE1", lw=0.5, zorder=3)
        for k, item in enumerate(items):
            txt(ax, gx + gw / 2, 3.82 - k * 0.35, item, fs=6.3)
    node(ax, cx0, 1.92, 10.96, 0.40,
         "公共支撑：元数据库访问（store）、配置（settings）、缓存（cache）、鉴权（dependencies）",
         tfs=6.1, fc="#FFFFFF", ec=ITEM_E, lw=0.6, head=False)

    # ---- 数据层 ----
    data = [
        ("业务库", ["SQLite（可切换 MySQL）", "8 张业务表，61,929 行"], 3.24),
        ("元数据库", ["20 余张表：语义、权限、会话", "审计、评测、告警"], 4.06),
        ("大语言模型", ["DeepSeek API"], 3.36),
    ]
    x = 2.74
    centers = []
    for t, subs, dw in data:
        node(ax, x, 0.25, dw, 0.87, t, subs, fc=GREY_F, ec=GREY_E, tfs=7.2, sfs=6.2)
        centers.append(x + dw / 2)
        x += dw + 0.14

    # ---- 层间调用方向：成对的向下（请求）与向上（响应）箭头 ----
    # 展示层 ↔ 接口层
    arrow(ax, [(6.45, 6.74), (6.45, 6.16)])
    arrow(ax, [(7.05, 6.16), (7.05, 6.74)])
    txt(ax, 6.28, 6.45, "请求 / 响应", fs=5.9, color=MUTED, ha="right")
    txt(ax, 7.22, 6.45, "HTTP / JSON、SSE 流式", fs=5.9, color=MUTED, ha="left")
    # 接口层 ↔ 服务层
    arrow(ax, [(6.45, 5.16), (6.45, 4.56)])
    arrow(ax, [(7.05, 4.56), (7.05, 5.16)])
    txt(ax, 6.28, 4.86, "请求 / 响应", fs=5.9, color=MUTED, ha="right")
    txt(ax, 7.22, 4.86, "路由分发、鉴权校验", fs=5.9, color=MUTED, ha="left")
    # 服务层 → 数据层
    for cx, lb in zip(centers, ["SQL 读写", "元数据读写", "模型推理"]):
        arrow(ax, [(cx, 1.84), (cx, 1.12)])
        txt(ax, cx + 0.10, 1.48, lb, fs=5.8, color=MUTED, ha="left")

    save(fig, "fig1_architecture.png")


# ----------------------------------------------------------------------------
# 图2 自然语言问数执行流程
# ----------------------------------------------------------------------------
def fig_query_flow():
    W, H = 14.0, 8.56
    fig, ax = new_fig(W, H)

    # ---- 第一行：理解与生成（y 7.43 ~ 8.38）----
    y1, h1 = 7.43, 0.95
    c1 = y1 + h1 / 2
    node(ax, 0.20, y1, 1.50, h1, "用户提问", fc=GREY_F, ec=EDGE, radius=h1 / 2, tfs=7.2)
    diamond(ax, 2.80, c1, 0.93, 0.50, ["信息是否", "充分？"])
    node(ax, 4.20, y1, 2.60, h1, "多轮改写与语义注入", ["已发布口径、表结构"], tfs=7.0)
    node(ax, 7.15, y1, 2.25, h1, "模型生成 SQL", ["DeepSeek API"], fc=NAVY_L, ec=NAVY, tfs=7.2)

    arrow(ax, [(1.70, c1), (1.87, c1)])
    arrow(ax, [(3.73, c1), (4.20, c1)])
    txt(ax, 3.965, 8.06, "是", fs=6.0, color=MUTED)
    arrow(ax, [(6.80, c1), (7.15, c1)])

    # 不充分 → 澄清 → 回到提问
    node(ax, 1.30, 6.05, 3.00, 0.80, "返回澄清问题与候选选项", ["等待用户补充后重新提问"],
         fc="#FFFFFF", ec=EDGE, tfs=6.9, sfs=6.2)
    arrow(ax, [(2.80, 7.40), (2.80, 6.85)])
    txt(ax, 2.93, 7.12, "否", fs=6.0, color=MUTED, ha="left")
    arrow(ax, [(1.30, 6.45), (0.72, 6.45), (0.72, 7.43)])

    # 生成 SQL → 安全校验（跨行走线）
    arrow(ax, [(7.70, 7.43), (7.70, 5.55), (1.13, 5.55), (1.13, 5.23)])

    # 人工确认与干预（可选）
    node(ax, 9.75, 6.35, 2.80, 0.95, "人工确认与干预", ["确认模式：先看 SQL", "编辑 SQL、重新生成"],
         fc="#FFFFFF", ec=EDGE, lw=0.7, ls="--", tfs=6.9, sfs=6.1)
    arrow(ax, [(9.75, 6.82), (9.15, 6.82), (9.15, 7.43)], ls="--")

    # ---- 第二行：校验与执行（y 4.18 ~ 5.23）----
    y2, h2 = 4.18, 1.05
    c2 = y2 + h2 / 2
    node(ax, 0.20, y2, 2.95, h2, "SQL 安全校验", ["只读、单语句、表白名单", "行级范围、EXPLAIN 阈值"],
         fc="#FFFFFF", ec=EDGE, tfs=7.2, sfs=6.1)
    diamond(ax, 4.12, c2, 0.78, 0.50, ["校验", "通过？"])
    node(ax, 5.25, y2, 1.60, h2, "执行 SQL", ["行数上限保护"], fc="#FFFFFF", ec=EDGE, tfs=7.0, sfs=6.1)
    diamond(ax, 7.93, c2, 0.88, 0.50, ["执行", "成功？"])

    arrow(ax, [(3.15, c2), (3.40, c2)])
    arrow(ax, [(4.90, c2), (5.25, c2)])
    txt(ax, 5.075, 4.90, "是", fs=6.0, color=MUTED)
    arrow(ax, [(6.85, c2), (7.05, c2)])

    # 校验不通过 → 拒绝并留痕
    node(ax, 2.40, 2.85, 3.60, 1.00, "安全类错误", ["直接拒绝并写入审计日志"],
         fc="#F5DFDD", ec="#8B2A22", tfs=7.0, sfs=6.2)
    arrow(ax, [(4.12, 4.15), (4.12, 3.85)])
    txt(ax, 4.26, 4.02, "否", fs=6.0, color=MUTED, ha="left")

    # 执行失败 → 错误分类与重试
    node(ax, 9.30, 3.01, 4.50, 1.04, "执行失败：错误分类处理",
         ["语法、字段类：回灌模型重试（≤ 3 次）", "安全类：直接拒绝并留痕"],
         fc="#F5DFDD", ec="#8B2A22", tfs=7.0, sfs=6.1)
    arrow(ax, [(8.81, c2), (9.08, c2), (9.08, 3.53), (9.30, 3.53)])
    txt(ax, 9.02, 4.86, "否", fs=6.0, color=MUTED, ha="right")
    arrow(ax, [(13.00, 4.05), (13.00, 8.05), (9.40, 8.05)], ls="--")
    txt(ax, 12.85, 5.70, "重试 ≤ 3 次", fs=6.3, color=MUTED, ha="right")

    # 执行成功 → 结果规范化
    arrow(ax, [(7.93, 4.15), (7.93, 1.66), (1.43, 1.66), (1.43, 1.40)])
    txt(ax, 8.06, 2.75, "是", fs=6.0, color=MUTED, ha="left")

    # ---- 第三行：规范化 → 洞察 → 结果去向（y 0.18 ~ 1.28）----
    y3, h3 = 0.18, 1.22
    c3 = y3 + h3 / 2
    node(ax, 0.20, y3, 2.45, h3, "结果规范化", ["列级脱敏、截断提示"], fc="#FFFFFF", ec=EDGE, tfs=7.0)
    node(ax, 2.90, y3, 2.30, h3, "自动洞察与图表", ["口径溯源、步骤耗时"], fc="#FFFFFF", ec=EDGE, tfs=7.0, sfs=6.1)
    node(ax, 5.50, y3, 4.70, h3, "结果呈现与导出",
         ["数据表格：列显隐、筛选、排序、下钻", "Excel 导出、Word/PDF 报告", "只读分享、收藏"],
         fc=NAVY_L, ec=NAVY, tfs=7.0, sfs=6.1)
    arrow(ax, [(2.65, c3), (2.90, c3)])
    arrow(ax, [(5.20, c3), (5.50, c3)])

    save(fig, "fig2_query_flow.png")


# ----------------------------------------------------------------------------
# 图3 数据导入质量校验与审批闭环
# ----------------------------------------------------------------------------
def fig_import_flow():
    W, H = 14.0, 8.68
    fig, ax = new_fig(W, H)

    # ---- 第一行：上传 → 校验（y 7.66 ~ 8.56）----
    y1, h1 = 7.66, 0.90
    c1 = y1 + h1 / 2
    top = [
        (0.20, 1.95, "上传文件", ["CSV / Excel 模板"]),
        (2.40, 2.20, "解析与预览", ["表头、行数、预览"]),
        (4.85, 2.50, "选择目标表", ["字段映射与类型核对"]),
        (7.60, 3.30, "行级质量校验", ["必填、类型、重复、外键"]),
    ]
    for x, w, t, subs in top:
        node(ax, x, y1, w, h1, t, subs, fc="#FFFFFF", ec=EDGE, tfs=7.2, sfs=6.1)
    for a, b in zip(top, top[1:]):
        arrow(ax, [(a[0] + a[1], c1), (b[0], c1)])

    # ---- 判定：是否存在异常行 ----
    diamond(ax, 9.25, 6.90, 0.95, 0.52, ["存在", "异常行？"])
    arrow(ax, [(9.25, 7.66), (9.25, 7.42)])

    # 存在异常 → 异常标注与处理
    node(ax, 8.60, 4.80, 5.20, 1.20, "异常标注与处理",
         ["逐行标注：行号、字段、原因、级别", "修正后重新校验，或跳过异常行（skip_invalid）"],
         fc="#F5DFDD", ec="#8B2A22", tfs=7.2, sfs=6.1)
    arrow(ax, [(9.25, 6.38), (9.25, 6.00)])
    txt(ax, 9.12, 6.19, "存在异常", fs=6.2, color=MUTED, ha="right")

    # 修正后重新校验（回到行级质量校验）
    arrow(ax, [(13.00, 6.00), (13.00, 8.10), (10.90, 8.10)])
    txt(ax, 11.95, 8.30, "修正后重新校验", fs=6.2, color=MUTED)

    # 无异常 → 直接提交入库
    arrow(ax, [(8.30, 6.90), (2.30, 6.90), (2.30, 2.25)])
    txt(ax, 2.45, 6.58, "无异常：可直接提交", fs=6.2, color=MUTED, ha="left")

    # ---- 右侧：异常数据的申请与审批 ----
    node(ax, 8.60, 3.65, 5.20, 0.85, "提交导入申请（附质量报告）", ["记录文件、目标表与申请人"],
         fc="#FFFFFF", ec=EDGE, tfs=7.2, sfs=6.1)
    arrow(ax, [(11.20, 4.80), (11.20, 4.50)])

    node(ax, 8.60, 2.52, 5.20, 0.85, "管理员审批", ["预览质量报告后执行导入"],
         fc="#FFFFFF", ec=EDGE, tfs=7.2, sfs=6.1)
    arrow(ax, [(11.20, 3.65), (11.20, 3.37)])

    # ---- 左下：入库与批次回滚 ----
    node(ax, 0.20, 1.30, 4.20, 0.95, "提交入库", ["写入业务表、生成批次记录"],
         fc=NAVY_L, ec=NAVY, tfs=7.2, sfs=6.1)
    node(ax, 0.20, 0.18, 4.20, 0.95, "批次回滚", ["按批次删除、全过程写入审计日志"],
         fc=GREY_F, ec=GREY_E, tfs=7.2, sfs=6.1)
    arrow(ax, [(2.30, 1.30), (2.30, 1.13)], start=True, end=True)

    # 审批通过 → 入库
    arrow(ax, [(8.60, 2.94), (6.30, 2.94), (6.30, 1.78), (4.40, 1.78)])
    txt(ax, 6.16, 2.58, "审批通过", fs=6.2, color=MUTED, ha="right")

    save(fig, "fig3_import_flow.png")


# ----------------------------------------------------------------------------
# 图4 评测与运营监控双闭环
# ----------------------------------------------------------------------------
def fig_eval_monitor():
    W, H = 14.0, 7.10
    fig, ax = new_fig(W, H)

    panels = [
        (0.15, 6.40, "（a）评测闭环", [
            ("评测集 147 题", "随机生成、人工编写、扩展题目", GREY_F, GREY_E),
            ("批量执行与逐格比对", "执行准确率、分类通过率、失败类型", "#FFFFFF", EDGE),
            ("Badcase 分析", "错题回流为评测用例", "#FFFFFF", EDGE),
            ("改进措施", "补充口径、调整提示词、修正规则", NAVY_L, NAVY),
            ("版本回归与看板对比", "准确率趋势、验证改进效果", NAVY_L, NAVY),
        ]),
        (7.45, 6.40, "（b）运营监控闭环", [
            ("事件与指标采集", "成功率、P50/P95、缓存命中、Token、慢查询", GREY_F, GREY_E),
            ("后台巡检（每 300 秒）", "失败率 / 模型失败 / 慢查询规则评估", "#FFFFFF", EDGE),
            ("生成告警并通知管理员", "写入告警、站内通知", "#FFFFFF", EDGE),
            ("告警处理与归档", "监控趋势复盘", NAVY_L, NAVY),
            ("调整系统配置与规则", "修正阈值、定位并解决问题", NAVY_L, NAVY),
        ]),
    ]
    bh, gap = 0.92, 0.34
    top = 6.25
    for px, pw, title, steps in panels:
        rect(ax, px, 0.15, pw, H - 0.30, fc="#FAFAFB", ec="#B4BCC7", lw=0.6)
        txt(ax, px + pw / 2, 6.60, title, fs=8.0, head=True, color=INK)
        bx, bw = px + 0.35, pw - 0.70
        for i, (t, sub, fc, ec) in enumerate(steps):
            y = top - i * (bh + gap) - bh
            node(ax, bx, y, bw, bh, t, [sub], fc=fc, ec=ec, tfs=7.2, sfs=6.2)
            if i:
                arrow(ax, [(bx + bw / 2, y + bh + gap), (bx + bw / 2, y + bh)])
        # 闭环回线：左面板走左侧通道，右面板走右侧通道
        y_last = top - 4 * (bh + gap) - bh / 2
        y_first = top - bh / 2
        if px < 7:
            lane, bx_out = px + 0.18, bx
        else:
            lane, bx_out = px + pw - 0.18, bx + bw
        arrow(ax, [(bx_out, y_last), (lane, y_last), (lane, y_first), (bx_out, y_first)],
              ls="--", color="#4B5563")

    # 两闭环相互反哺
    arrow(ax, [(6.55, 3.05), (7.45, 3.05)], start=True, end=True, color="#4B5563")
    txt(ax, 7.00, 3.40, "反哺", fs=6.6, color="#4B5563")

    save(fig, "fig4_eval_monitor.png")


if __name__ == "__main__":
    fig_architecture()
    fig_query_flow()
    fig_import_flow()
    fig_eval_monitor()
