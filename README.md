# 企业数据智能查询系统

基于大语言模型的数据库自然语言查询与可视化系统（毕业设计）

## 快速开始

```bash
# 1. 建虚拟环境（Python 3.10+）
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 配置模型
copy .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY

# 3. 生成数据库（8 张表，约 6.2 万行模拟数据）
python backend/init_db.py

# 4. 启动后端（新开一个终端）
cd backend
python -m uvicorn api:app --host 127.0.0.1 --port 8600

# 5. 启动前端（新开一个终端）
cd frontend
npm install
npm run dev
```

**一键启动（Windows，日常就用这个）**：双击 `start.bat`。

- 它会优先用项目内的 `.venv`，没有 `.venv` 才退回系统 `python`；
- 已经在跑时不会重复起进程，只打开浏览器；
- 缺依赖会直接提示该敲哪条 `pip install`，不会不明不白地闪退。

想手动起也行，等价命令就是上面第 4、5 步（后端用 `.venv\Scripts\python.exe -m uvicorn ...`）。

**演示前自检**：服务起来后跑 `.venv\Scripts\python scripts\smoke.py`，10 项检查（存活、401、登录、表规模、语义层转 SQL、执行+图表+导出、留痕、词典、反馈打点）全绿再讲。

浏览器打开 http://127.0.0.1:8601，用演示账号登录：- 管理员 `admin / admin123`（可导入数据、审批申请、看全部历史）
- 普通用户 `user / user123`（可查询、可提交导入申请、只看自己的历史）

## 功能

- 中文提问 → 大模型生成 SQL → 只读执行 → 表格 / 交互式图表 / 导出
- ECharts 图表：悬停看数值、柱状/折线/饼图切换、点击放大、导出 PNG / SVG（矢量）
- SQL 执行失败时自动把错误信息回灌模型修正（最多 3 次），安全类错误直接拒绝
- SQL 预览 + 人工确认模式（前端开关）
- 指标口径词典（semantic.py），让"核销率""客单价"按统一定义计算
- 数据导入：上传 Excel/CSV，预览后追加到业务表，导入后立即可查（仅管理员）
- 导入审批：普通用户上传文件并提交申请，管理员预览内容、批准/驳回、一键执行导入，全程留痕
- 角色权限：admin / user 两种角色，菜单与数据可见范围按角色区分
- 接口鉴权全覆盖：除健康检查与登录外，所有接口都要求 Bearer Token；令牌默认 12 小时过期
- 登录防爆破：同一 IP+账号连续失败 5 次锁定 5 分钟；模型调用按用户限流 20 次/分钟
- 文件下载只允许 `output/` 目录内、且必须登录；CORS 默认只放行本机前端
- 字段名中文化：图表坐标、图例与表格表头统一显示中文
- 登录页微动态背景：光斑漂移 + Canvas 鼠标粒子交互
- SQL 只读守卫，拦截写操作与注入
- 查询历史与导入记录留痕，可追溯
- 图表语义判定：编号列不当指标、二维长表自动透视成多系列、明细清单不出图并说明原因；详见 `docs/图表规范说明.md`
- 图表交互：数值标签按密度降级、导出 PNG / SVG 自带标题与口径且跟随缩放与隐藏系列、点柱子/折线点/饼块下钻、饼图 Top 8 合并
  就近筛选下方表格（选中项高亮，点图例与轴标签不误触发）
- 结果反馈闭环：结果卡片标「有用/没用」并附一句原因，负样本汇总后回流评测集
- 历史留痕可查：服务端分页 + 关键词/状态/反馈筛选、失败原因落库、详情抽屉与「再问一次」、按筛选导出 CSV（v0.9.1）
- 导出画布随内容自适应：类别少不空、类别多不挤，柱宽按类别数反推（v0.9.1）
- 30 道随机评测脚本、标准答案判定与 A/B 消融实验

## 目录

```
backend/   后端：config(类型安全配置)/exceptions(异常体系)/dependencies(依赖注入)
           /logging_config(日志)/api(路由)/query_service/sql_service/llm_client
           /stats_service/cache_service/import_service/request_service/feedback_service/auth/semantic
data/      SQLite 业务库与历史库
eval/      随机出题、标准答案评测与 A/B 消融
frontend/  Vue 3 前端（ECharts 交互图表、登录、数据导入）
tests/     119 个测试（只读守卫、错误分类、语义层口径与方言、库完整性、鉴权、会话过期、限流、图表构造与语义、执行留痕、反馈闭环）
docs/      改动说明与评估文档
output/    运行产物（交付前可清空）
```

## 注意

- `.env` 含 API Key，不要提交或随代码交付；只交 `.env.example`
- 所有数据均为本地模拟生成，不含真实业务数据
- 仅支持 SELECT / WITH；多层嵌套子查询不在支持范围
- 接口默认要求登录（健康检查、登录除外）。直连 8600 端口调试时需先 `POST /api/login` 取 Token
- 限流为进程内实现，适合单实例演示；多实例部署需替换为 Redis
