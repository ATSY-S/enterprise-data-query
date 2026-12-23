# -*- coding: utf-8 -*-
"""生成开题报告插图（四张）：总体架构、问数流程、导入质检与审批、评测与监控闭环。

运行方式（项目根目录）：
    .venv/Scripts/python.exe docs/figures/make_figures.py
输出：docs/figures/*.png
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Polygon

matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
matplotlib.rcParams["axes.unicode_minus"] = False

OUT = os.path.dirname(os.path.abspath(__file__))

NAVY = "#1e3a8a"
BLUE = "#2563eb"
LBLUE = "#e8f0fe"
LBLUE2 = "#dbeafe"
ORANGE = "#c2410c"
LORANGE = "#ffedd5"
GREEN = "#15803d"
LGREEN = "#dcfce7"
SLATE = "#334155"
PURPLE = "#6d28d9"
LPURP = "#ede9fe"
LINE = "#64748b"


def canvas(w, h, ymax=100):
    fig, ax = plt.subplots(figsize=(w, h), dpi=240)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, ymax)
    ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    return fig, ax


def box(ax, x, y, w, h, text, fc="#ffffff", ec=BLUE, fs=10.5, color="#0f172a",
        bold=False, lw=1.4, radius=1.6, ha="center"):
    p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={radius}",
                       linewidth=lw, edgecolor=ec, facecolor=fc, mutation_aspect=1.0)
    ax.add_patch(p)
    tx = x + w / 2 if ha == "center" else x + 1.6
    ax.text(tx, y + h / 2, text, ha=ha, va="center", fontsize=fs, color=color,
            fontweight="bold" if bold else "normal", linespacing=1.45)
    return p


def arrow(ax, p1, p2, color=LINE, lw=1.8, style="-|>", rad=0.0, ls="-", ms=13):
    a = FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=ms, linewidth=lw,
                        color=color, linestyle=ls, connectionstyle=f"arc3,rad={rad}",
                        shrinkA=0, shrinkB=0)
    ax.add_patch(a)


def polyline(ax, pts, color=LINE, lw=1.8, ls="-", ms=13):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ax.plot(xs[:-1], ys[:-1], color=color, lw=lw, ls=ls, solid_capstyle="round", zorder=2)
    arrow(ax, pts[-2], pts[-1], color=color, lw=lw, style="-|>", ls=ls, ms=ms)


def save(fig, name):
    path = os.path.join(OUT, name)
    fig.savefig(path, dpi=240, facecolor="white", bbox_inches="tight", pad_inches=0.1)
    plt.close(fig)
    print("saved", path)


# ----------------------------------------------------------------------------
# 图1 系统总体架构
# ----------------------------------------------------------------------------
def fig_architecture():
    fig, ax = canvas(9.0, 7.7)

    layers = [
        (73.5, 22.5, "展示层", "Vue 3 / Element Plus\n18 个页面"),
        (56.5, 15.5, "接口层", "FastAPI\n112 个接口"),
        (24.5, 30.5, "服务层", "9 大能力域\n93 项功能点"),
        (1.0, 20.0, "数据层", "业务库 · 元数据库\n大语言模型"),
    ]
    for y, h, name, sub in layers:
        box(ax, 0.5, y, 99.0, h, "", fc="#f8fafc", ec="#cbd5e1", lw=1.2, radius=1.2)
        box(ax, 1.6, y + 1.0, 16.4, h - 2.0, f"{name}\n{sub}", fc=NAVY, ec=NAVY,
            fs=10.2, color="white", bold=True)
    for y1, y2 in [(73.5, 72.0), (56.5, 55.0), (24.5, 21.0)]:
        ax.plot([55, 55], [y2, y1], color="#93c5fd", lw=2.2)

    row1 = ["智能查询", "工作台", "指标口径", "数据导入", "导入审批", "数据源管理", "评测平台"]
    row2 = ["系统监控", "系统设置", "查询历史", "我的收藏", "我的账号", "用户与角色", "操作审计"]
    x0, gap, w = 19.4, 1.0, 10.4
    for i, label in enumerate(row1):
        box(ax, x0 + i * (w + gap), 86.4, w, 7.2, label, fc=LBLUE, ec=BLUE, fs=10.2,
            color="#1e3a8a")
    for i, label in enumerate(row2):
        box(ax, x0 + i * (w + gap), 77.8, w, 7.2, label, fc=LBLUE, ec="#93c5fd", fs=10.2,
            color="#1e3a8a")
    ax.text(19.4, 75.3, "另有登录、系统说明、协议与隐私、只读分享 4 个独立页面",
            fontsize=8.2, color="#64748b", ha="left", va="center")

    api = [
        ("REST 业务接口\n/api/*", 19.4, 24.0),
        ("SSE 流式问数\n/api/query/stream", 45.8, 25.5),
        ("开放接口（API Key）\n/api/v1/query", 73.0, 25.4),
    ]
    for label, x, w in api:
        box(ax, x, 58.6, w, 11.2, label, fc="#eff6ff", ec=BLUE, fs=10.2, color="#1e3a8a")

    groups = [
        ("可信问数", ["多轮对话与澄清", "语义层口径注入", "SQL 生成与重试", "SSE 步骤与缓存"],
         "#eef2ff", "#4f46e5", "#312e81", 19.4),
        ("质量与评测", ["导入质量校验", "导入审批", "批次回滚", "143 题评测与看板"],
         "#ecfdf5", "#059669", "#065f46", 39.5),
        ("洞察与分享", ["自动洞察", "Word / PDF 报告", "图表与导出", "只读分享与收藏"],
         "#fff7ed", "#ea580c", "#9a3412", 59.6),
        ("平台与治理", ["RBAC / 行级 / 脱敏", "审计与 API Key", "监控与告警", "设置 / 备份 / 字典"],
         "#f5f3ff", "#7c3aed", "#5b21b6", 79.7),
    ]
    gw = 18.4
    for title, items, fc, ec, tc, x in groups:
        box(ax, x, 29.6, gw, 23.0, "", fc=fc, ec=ec, lw=1.5)
        ax.text(x + gw / 2, 50.6, title, ha="center", va="center", fontsize=11.4,
                fontweight="bold", color=tc)
        for i, it in enumerate(items):
            box(ax, x + 1.0, 43.8 - i * 4.05, gw - 2.0, 3.6, it, fc="#ffffff", ec=ec,
                lw=0.9, fs=9.8, color=SLATE, radius=0.9)
    box(ax, 19.4, 25.6, 79.0, 3.1,
        "公共支撑：store.py 元数据库 · settings_service 配置 · cache_service 缓存 · dependencies 鉴权",
        fc="#ffffff", ec="#94a3b8", fs=8.8, color=SLATE, radius=0.8)

    data = [
        ("业务库（SQLite / 可切 MySQL）\n订单、客户、商品等 8 表 · 61,929 行", 19.4, 30.2, LGREEN, GREEN),
        ("元数据库\n语义 / 权限 / 会话 / 审计 / 评测 / 告警", 51.0, 27.6, LBLUE2, BLUE),
        ("大语言模型\nDeepSeek API", 80.0, 18.4, LPURP, PURPLE),
    ]
    for label, x, w, fc, ec in data:
        box(ax, x, 4.0, w, 11.4, label, fc=fc, ec=ec, fs=9.2, color="#1e293b")

    save(fig, "fig1_architecture.png")


# ----------------------------------------------------------------------------
# 图2 自然语言问数流程
# ----------------------------------------------------------------------------
def fig_query_flow():
    fig, ax = canvas(9.3, 6.4, 101)

    # 第一行：理解与生成
    y1, h1 = 78.0, 12.5
    steps = [
        ("用户提问\n自然语言", 1.5, 15.5, LBLUE, BLUE, "#1e3a8a"),
        ("澄清与多轮改写\n含糊先澄清 · 追问带上下文", 19.0, 23.0, LORANGE, "#ea580c", "#9a3412"),
        ("语义层注入\n已发布口径 + 表结构", 44.0, 23.0, "#eef2ff", "#4f46e5", "#312e81"),
        ("模型生成 SQL\nDeepSeek", 69.0, 22.0, LPURP, PURPLE, "#4c1d95"),
    ]
    for label, x, w, fc, ec, tc in steps:
        box(ax, x, y1, w, h1, label, fc=fc, ec=ec, fs=10.6, color=tc)
    for a, b in zip(steps, steps[1:]):
        arrow(ax, (a[1] + a[2], y1 + h1 / 2), (b[1], y1 + h1 / 2))

    box(ax, 19.0, 69.5, 23.0, 6.5, "信息不足：返回澄清问题与\n候选选项，等待用户补充",
        fc="#fff7ed", ec="#ea580c", fs=8.8, color="#9a3412", radius=1.2)
    arrow(ax, (30.5, y1), (30.5, 76.0), color="#ea580c", ls="--", lw=1.6)

    # 第二行：安全校验 → 执行 → 结果 → 洞察（自左向右）
    y2, h2 = 50.5, 14.5
    row2 = [
        ("SQL 安全校验（只读守卫）\n只读 / 单语句 / 表白名单\n行级范围 · EXPLAIN 阈值", 1.5, 25.5, "#fef2f2", "#dc2626", "#7f1d1d"),
        ("执行 SQL\n行数上限保护", 29.5, 18.5, LGREEN, GREEN, "#14532d"),
        ("结果规范化\n列级脱敏 · 截断提示", 50.5, 20.5, LGREEN, GREEN, "#14532d"),
        ("自动洞察 · 图表\n口径溯源 · 步骤耗时", 73.5, 20.5, "#fff7ed", "#ea580c", "#9a3412"),
    ]
    for label, x, w, fc, ec, tc in row2:
        box(ax, x, y2, w, h2, label, fc=fc, ec=ec, fs=10.2, color=tc)
    for a, b in zip(row2, row2[1:]):
        arrow(ax, (a[1] + a[2], y2 + h2 / 2), (b[1], y2 + h2 / 2))

    # 生成 SQL → 安全校验
    polyline(ax, [(80.0, y1), (80.0, 68.4), (14.25, 68.4), (14.25, y2 + h2)], color=BLUE, lw=1.8)

    # 执行失败 → 分类 / 重试
    box(ax, 43.0, 22.0, 35.0, 13.0,
        "执行失败 → 错误分类\n安全类：直接拒绝并留痕\n语法 / 字段类：错误回灌模型",
        fc="#fef2f2", ec="#dc2626", fs=9.8, color="#7f1d1d")
    arrow(ax, (38.75, y2), (54.0, 35.0), color="#dc2626")
    polyline(ax, [(78.0, 28.5), (98.6, 28.5), (98.6, 84.0), (91.2, 84.0)], color="#dc2626",
             lw=1.6, ls="--")
    ax.text(93.3, 41.5, "最多重试\n3 次", fontsize=9.2, color="#b91c1c",
            ha="center", va="center", linespacing=1.4,
            bbox=dict(facecolor="white", edgecolor="none", pad=1.5))

    box(ax, 1.5, 21.0, 35.0, 14.0,
        "人工确认与干预\n· 确认模式：先看 SQL 再执行\n· 编辑 SQL：人工修改后执行\n· 重新生成：refresh 跳过缓存",
        fc="#f8fafc", ec="#64748b", fs=9.4, color=SLATE)
    arrow(ax, (19.0, 35.0), (14.25, y2), color=SLATE, ls="--", lw=1.5)

    box(ax, 43.0, 2.5, 51.0, 12.5,
        "结果去向：数据表格（列显隐 / 行内筛选 / 排序 / 下钻）\nExcel 导出 · Word / PDF 报告 · 只读分享 · 收藏",
        fc="#eef2ff", ec="#4f46e5", fs=10.2, color="#312e81", radius=1.2)
    arrow(ax, (83.75, y2), (83.75, 15.0), color=GREEN, lw=1.8)
    ax.text(82.3, 42.0, "成功", fontsize=9.6, color=GREEN, ha="right")

    save(fig, "fig2_query_flow.png")


# ----------------------------------------------------------------------------
# 图3 数据导入质量校验与审批闭环
# ----------------------------------------------------------------------------
def fig_import_flow():
    fig, ax = canvas(9.0, 6.0, 100)

    top = [
        ("上传文件\nCSV / Excel 模板", 1.5, 18.5, LBLUE, BLUE, "#1e3a8a"),
        ("解析与预览\n表头 · 行数 · 前若干行", 22.0, 20.5, LBLUE, BLUE, "#1e3a8a"),
        ("选择目标表\n字段映射与类型核对", 44.5, 19.5, LBLUE, BLUE, "#1e3a8a"),
        ("行级质量校验\n必填 / 类型 / 超长 / 格式", 66.0, 21.0, LORANGE, "#ea580c", "#9a3412"),
    ]
    y, h = 76.0, 13.0
    for label, x, w, fc, ec, tc in top:
        box(ax, x, y, w, h, label, fc=fc, ec=ec, fs=10.0, color=tc)
    for a, b in zip(top, top[1:]):
        arrow(ax, (a[1] + a[2], y + h / 2), (b[1], y + h / 2))

    cx, cy, half_w, half_h = 19.0, 51.5, 14.0, 11.0
    diamond = Polygon([(cx, cy + half_h), (cx + half_w, cy), (cx, cy - half_h),
                       (cx - half_w, cy)], closed=True, facecolor="#fffbeb",
                      edgecolor="#d97706", lw=1.6)
    ax.add_patch(diamond)
    ax.text(cx, cy, "质量校验\n是否有异常行", ha="center", va="center", fontsize=10.2,
            color="#92400e", linespacing=1.45)
    arrow(ax, (76.5, y), (cx + 2.0, cy + half_h), rad=-0.1, color="#d97706")

    box(ax, 42.0, 43.0, 28.0, 16.0,
        "异常标注与处理\n逐行标注：行号 / 字段 / 原因\n· 修正后重新校验\n· 勾选跳过异常行（skip_invalid）",
        fc="#fef2f2", ec="#dc2626", fs=9.6, color="#7f1d1d")
    arrow(ax, (cx + half_w, cy), (42.0, cy), color="#dc2626")
    ax.text(cx + half_w + 0.8, cy + 2.2, "存在异常", fontsize=9.2, color="#b91c1c")

    box(ax, 74.5, 43.0, 24.5, 16.0,
        "导入申请与审批\n提交申请（附质量报告）\n管理员预览报告后执行",
        fc="#eef2ff", ec="#4f46e5", fs=9.6, color="#312e81")
    arrow(ax, (70.0, cy), (74.5, cy))

    box(ax, 74.5, 12.0, 24.5, 14.0,
        "提交入库\n写入业务表 · 生成批次记录\n记录导入行数、文件与操作人",
        fc=LGREEN, ec=GREEN, fs=9.6, color="#14532d")
    arrow(ax, (86.75, 43.0), (86.75, 26.0), color=GREEN)
    ax.text(87.5, 33.4, "审批通过", fontsize=9.0, color=GREEN)

    polyline(ax, [(cx, cy - half_h), (cx, 19.0), (74.5, 19.0)], color=GREEN, lw=1.8)
    ax.text(cx + 3.0, 21.6, "无异常：可直接提交", fontsize=9.0, color="#15803d")

    box(ax, 40.0, 12.0, 29.0, 14.0,
        "批次回滚与留痕\n按批次删除已导入数据\n导入 / 审批 / 回滚写审计日志",
        fc="#f8fafc", ec="#64748b", fs=9.4, color=SLATE)
    arrow(ax, (74.5, 19.0), (69.0, 19.0), style="<|-|>", color=SLATE)

    save(fig, "fig3_import_flow.png")


# ----------------------------------------------------------------------------
# 图4 评测与运营监控闭环
# ----------------------------------------------------------------------------
def fig_eval_monitor():
    fig, ax = canvas(9.3, 6.3, 100)

    box(ax, 0.8, 2.0, 48.4, 90.5, "", fc="#f8fafc", ec="#cbd5e1", lw=1.2)
    ax.text(25.0, 87.6, "评测闭环", fontsize=13.0, fontweight="bold", color=NAVY, ha="center")

    e = [
        ("评测集 143 题\n随机生成 / 手工标注 / 扩展", 4.6, 76.0, 41.0, 8.4, LBLUE, BLUE, "#1e3a8a"),
        ("批量执行：语义层 → SQL → 安全校验", 4.6, 64.0, 41.0, 8.4, LBLUE, BLUE, "#1e3a8a"),
        ("逐格比对与自动判定\n执行准确率 · 分类通过率 · 失败类型", 4.6, 52.0, 41.0, 8.4, LORANGE, "#ea580c", "#9a3412"),
        ("结果分析：badcase 明细 · 错题回流用例", 4.6, 40.0, 41.0, 8.4, LORANGE, "#ea580c", "#9a3412"),
        ("改进措施：补口径 · 调提示词 · 修规则", 4.6, 28.0, 41.0, 8.4, LGREEN, GREEN, "#14532d"),
        ("版本回归与看板对比（accuracy 趋势）", 4.6, 16.0, 41.0, 8.4, LGREEN, GREEN, "#14532d"),
    ]
    for label, x, y, w, h, fc, ec, tc in e:
        box(ax, x, y, w, h, label, fc=fc, ec=ec, fs=10.0, color=tc)
    for a, b in zip(e, e[1:]):
        arrow(ax, (25.1, a[2]), (25.1, b[2] + b[4]))
    polyline(ax, [(4.6, 20.2), (2.3, 20.2), (2.3, 80.2), (4.6, 80.2)], color=BLUE, lw=1.5, ls="--")

    box(ax, 50.8, 2.0, 48.4, 90.5, "", fc="#f8fafc", ec="#cbd5e1", lw=1.2)
    ax.text(75.0, 87.6, "运营监控闭环", fontsize=13.0, fontweight="bold", color=NAVY, ha="center")
    m = [
        ("查询 / 模型调用 / 导入 / 审核事件", 54.6, 76.0, 41.0, 8.4, LBLUE, BLUE, "#1e3a8a"),
        ("指标采集：成功率 · P50 / P95 · 趋势\n缓存命中 · Token 与费用 · 慢查询", 54.6, 64.0, 41.0, 8.4, LBLUE, BLUE, "#1e3a8a"),
        ("后台巡检（每 300 秒）\n失败率 / 模型失败 / 慢查询规则评估", 54.6, 52.0, 41.0, 8.4, LORANGE, "#ea580c", "#9a3412"),
        ("生成告警并推送站内通知管理员", 54.6, 40.0, 41.0, 8.4, LORANGE, "#ea580c", "#9a3412"),
        ("告警处理与归档 · 监控趋势复盘", 54.6, 28.0, 41.0, 8.4, LGREEN, GREEN, "#14532d"),
        ("定位问题并修正系统配置 / 规则", 54.6, 16.0, 41.0, 8.4, LGREEN, GREEN, "#14532d"),
    ]
    for label, x, y, w, h, fc, ec, tc in m:
        box(ax, x, y, w, h, label, fc=fc, ec=ec, fs=10.0, color=tc)
    for a, b in zip(m, m[1:]):
        arrow(ax, (75.1, a[2]), (75.1, b[2] + b[4]))
    polyline(ax, [(95.6, 20.2), (97.8, 20.2), (97.8, 80.2), (95.6, 80.2)], color=BLUE, lw=1.5, ls="--")

    arrow(ax, (47.2, 44.8), (52.8, 44.8), style="<|-|>", color=PURPLE, lw=1.6)
    ax.text(50.0, 49.8, "反哺", fontsize=9.4, color=PURPLE, ha="center",
            bbox=dict(facecolor="white", edgecolor="none", pad=0.5))

    save(fig, "fig4_eval_monitor.png")


if __name__ == "__main__":
    fig_architecture()
    fig_query_flow()
    fig_import_flow()
    fig_eval_monitor()
