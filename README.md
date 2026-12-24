# 企业数据智能查询系统（v1.0.0）

基于大语言模型的数据库自然语言查询与可视化平台（毕业设计）。中文提问 → 语义层提示词 → DeepSeek 生成只读 SQL → 安全校验与权限改写 → 执行 → 图表 / 自动洞察 / 报告 → 留痕与评测闭环。

平台侧具备账号与 RBAC、行级数据范围、字段脱敏、口径版本治理、导入审批与批次回滚、数据源切换、备份恢复、评测平台、系统监控、操作审计与开放 API，可按生产标准部署与评审。

## 快速开始

```bash
# 1. 建虚拟环境（Python 3.10+）
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. 配置模型
copy .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY

# 3. 生成演示业务库（8 张表，约 6.2 万行模拟数据；已有 data/enterprise.db 可跳过）
python backend/init_db.py

# 4. 启动后端（新开终端）
cd backend
python -m uvicorn api:app --host 127.0.0.1 --port 8600

# 5. 启动前端（新开终端）
cd frontend
npm install
npm run dev
```

**一键启动（Windows）**：双击 `start.bat`（优先 `.venv`、已运行不重复起、缺依赖给出安装提示）。

**演示前自检**：服务起来后跑 `.venv\Scripts\python scripts\smoke.py`（经前端 8601 代理测完整链路，10 项全绿）；回归测试 `.venv\Scripts\python -m pytest -q`（153 用例）。

浏览器打开 http://127.0.0.1:8601，演示账号：

- 管理员 `admin / admin123`：全部权限（用户与角色、审批、口径管理、数据源、审计、监控、系统设置）；
- 普通用户 `user / user123`：查询、收藏、分享、报告、提交导入申请，仅看自己的历史与会话。

首次启动后端自动建元数据库表、初始化内置角色、把默认口径灌入数据库（之后以库内定义为唯一来源）。**生产部署请立即修改默认密码并开启强制改密。**

## Docker 部署

```bash
cp .env.example .env   # 填 DEEPSEEK_API_KEY
docker compose up -d --build
# 前端 http://localhost:8080   后端 http://localhost:8600
```

详见 `docs/运维手册.md`（部署、配置、备份恢复、故障排查、安全清单、压测与升级）。

## 功能矩阵（9 大能力域）

1. **自然语言查询**：语义层提示词（指标 / 维度 / 术语 + 别名）、SQL 自动生成、失败回灌自适应重试、SQL 三层守卫（黑名单 + sqlglot AST + EXPLAIN 全表扫描阈值）、带权限作用域的缓存。
2. **多轮会话与澄清**：会话持久化、指代改写（「那华东呢」自动补全）、信息不足返回澄清选项；左侧会话列表可切换 / 删除。
3. **可视化与洞察**：柱 / 折线 / 饼 / 双轴 / 散点 / 雷达自动选型，图表下钻，结果内筛选与列显隐，规则驱动自动洞察（概览、TopN、集中度、异常点、环比、同比）与口径命中溯源。
4. **口径治理**：指标口径数据库持久化，增删改、别名、审批状态（草稿 / 待审核 / 已发布 / 已停用）、版本快照、回滚、命中溯源测试。
5. **数据接入与治理**：Excel / CSV 上传，逐行质量校验（必填 / 类型 / 外键 / 重复），事务入库、批次回滚、模板下载；普通用户提交导入申请，管理员按质量报告审批并导入；数据字典。
6. **账号与权限**：PBKDF2 密码、密码策略、强制改密、登录失败锁定、在线会话管理；21 个权限点、自定义角色、表级授权、行级数据范围、字段脱敏。
7. **审计与通知**：40+ 操作统一留痕，可筛选、导出 CSV、按天归档清理；站内通知与未读角标。
8. **评测平台**：6 类评测集（去重 147 题，含真实库期望值生成的 58 题）、在线跑批、分类通过率、失败类型分布、Badcase 回流、质量看板。
9. **可观测与运维**：请求量 / 成功率 / P50 / P95 / 缓存命中 / 模型 Token 与费用 / 分阶段耗时 / 慢查询 / 告警；数据源切换（SQLite / MySQL，只读校验）、备份恢复、系统设置热更新、API Key 与开放接口。

体验与工程：Ctrl+K 全局搜索、深色模式、只读分享页（免登录、可撤销、带有效期）、Word / PDF 报告、收藏、SSE 流式执行步骤、Docker、GitHub Actions CI、压测脚本、153 个自动化测试。

## 目录

```
backend/   后端：api 路由 / 查询编排 / SQL 服务与工具（守卫、执行、导出）
           平台服务（rbac、audit、semantic_store、conversation、insight、report、
           eval、monitor、datasource、backup、notification、favorite、share、
           search、api_key、usage、settings、user、request、import 等）
data/      SQLite 业务库、元数据库、导入上传文件
eval/      评测集、出题与期望值生成脚本
frontend/  Vue 3 + Element Plus + ECharts 6（18 个视图）
tests/     153 个测试（守卫、鉴权、语义层、导入质量、评测匹配、报告、平台能力回归）
scripts/   smoke.py 冒烟自检、load_test.py 并发压测
docs/      各版本更新说明、运维手册、图表规范、评测体系说明等
output/    导出 Excel / 报告 / 备份 / 审计归档 / 压测报告（运行产物）
```

## 接口与文档

- 后端地址 `http://127.0.0.1:8600`，OpenAPI 文档 `/docs`（默认仅管理员：`APP_ENV=prod` 或 `docs_access=admin`）；
- 除 `/api/health`、`/api/login`、`/api/share/{token}` 外，所有接口要求 `Authorization: Bearer <token>`；
- 开放接口：`POST /api/v1/query`，请求头 `X-API-Key: dq_xxx`，Body `{ "question": "...", "want_chart": true }`。

## 注意

- `.env` 含 API Key，不要提交或随代码交付；只交 `.env.example`；
- 所有数据均为本地模拟生成，不含真实业务数据；
- 仅支持只读查询（SELECT / WITH / UNION）；深层嵌套子查询不在支持范围；
- 限流器与缓存为单进程内存实现，建议单实例部署；多实例需替换为 Redis 并在网关层处理会话；
- 详细运维与排障见 `docs/运维手册.md`，版本变更见 `docs/v1.0.0更新说明.md`。
