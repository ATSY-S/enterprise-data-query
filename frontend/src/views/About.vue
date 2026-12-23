<template>
  <div>
    <div class="card">
      <div class="card-title"><span class="bar"></span>系统简介
        <el-tag size="small" type="success" style="margin-left:6px">v1.0.0</el-tag>
      </div>
      <div class="code-tip">
        企业数据智能查询系统是一套「自然语言 → SQL → 图表 → 洞察 → 报告」的一站式数据分析平台：
        用户用中文提问，系统读取语义层（指标口径 / 维度 / 术语），调用大模型生成只读 SQL，经 AST 安全校验与权限改写后执行，
        自动给出图表、自动洞察、口径命中溯源，并支持多轮追问、Excel / Word / PDF 导出与只读分享。
        平台侧提供账号与 RBAC、行级数据范围、字段脱敏、口径版本管理、导入审批与批次回滚、数据源切换、评测平台、可观测监控与操作审计。
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>技术架构</div>
      <div class="arch">
        <div class="arch-row">
          <div class="arch-box front">
            <b>前端 · Vue 3 + Vite</b>
            <span>Element Plus · ECharts 6 · Axios</span>
            <span>智能查询（SSE 流式步骤）/ 多轮会话 / 指标口径 / 导入审批 / 评测 / 监控 / 审计 / 系统设置</span>
          </div>
        </div>
        <div class="arch-arrow">↓ HTTP / SSE（/api/query/stream）</div>
        <div class="arch-row">
          <div class="arch-box back">
            <b>后端 · FastAPI（分层：路由 → 服务 → 工具 / 存储）</b>
            <span>query_service 编排：澄清 → 多轮改写 → sql_service（生成 / 纠错重试 / 守卫 / 权限改写 / 缓存）→ 脱敏 / 图表 / 洞察 / 报告 / 留痕</span>
            <span>15+ 服务：rbac / audit / semantic_store / datasource / backup / import / request / eval / monitor / report / share / favorite / notification / search / api_key / usage / conversation</span>
          </div>
        </div>
        <div class="arch-arrow">↓ SQL</div>
        <div class="arch-row">
          <div class="arch-box db">
            <b>数据层</b>
            <span>业务库：SQLite（默认，可切换 MySQL，只读校验） · 8 张业务表</span>
            <span>元数据库：SQLite（账号、会话、语义层、口径版本、审计、评测、监控、通知、分享、API Key 等）</span>
            <span>模型：DeepSeek（OpenAI 兼容 SDK，参数可在系统设置中热更新）</span>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>核心能力矩阵</div>
      <div class="feature-grid">
        <div><b>① 自然语言查询</b><br>语义层提示词、SQL 自动生成、执行失败自动回灌纠错、SQL 三层守卫（黑名单 + sqlglot AST + 全表扫描预检）、结果缓存。</div>
        <div><b>② 多轮会话与澄清</b><br>会话持久化、指代改写（「那华东呢」「按月份再看」）、信息不足时给出澄清选项而非硬查。</div>
        <div><b>③ 可视化与洞察</b><br>柱状 / 折线 / 饼图 / 双轴 / 散点 / 雷达自动选型，图表下钻，结果内筛选与列显隐，规则驱动自动洞察与异常点提示。</div>
        <div><b>④ 口径治理</b><br>指标 / 维度 / 术语落库，支持别名、审批状态、版本快照、回滚与命中溯源，修改即时生效。</div>
        <div><b>⑤ 数据接入与治理</b><br>Excel / CSV 解析，逐行质量校验（必填 / 类型 / 外键 / 重复），事务入库，批次回滚，导入申请与审批，数据字典与模板下载。</div>
        <div><b>⑥ 账号与权限</b><br>PBKDF2 密码、强制改密、登录失败锁定、在线会话管理；RBAC 权限点、表级授权、行级数据范围、字段级脱敏。</div>
        <div><b>⑦ 审计与通知</b><br>登录、权限、口径、审批、导入、导出、数据源、备份等操作统一留痕，可筛选、导出 CSV、按天归档清理；站内消息与告警通知。</div>
        <div><b>⑧ 评测平台</b><br>多评测集（random / seed7 / extended / manual / questions / custom，去重 140+ 题）在线跑批、通过率、失败分类、Badcase 回流、质量看板。</div>
        <div><b>⑨ 可观测与运维</b><br>请求量 / 成功率 / P50 / P95 / 缓存命中 / Token 成本 / 分阶段耗时 / 慢查询 / 告警；数据源切换、备份恢复、系统设置热更新。</div>
        <div><b>⑩ 结果导出与共享</b><br>Excel 导出、Word / PDF 报告（含图表与洞察）、收藏、带有效期且可撤销的只读分享链接、开放 API Key（独立限流）。</div>
        <div><b>⑪ 全局搜索与体验</b><br>Ctrl+K 命令面板搜索页面 / 口径 / 示例 / 历史 / 会话；深色模式；通知抽屉；协议与隐私说明；响应式布局。</div>
        <div><b>⑫ 工程质量</b><br>统一响应与异常处理、请求 ID、安全响应头、上传大小限制、限流器、结构化日志、自动化测试 119+ 用例、Docker 与 CI。</div>
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>安全与边界</div>
      <div class="sec-list">
        <div>· 只允许 SELECT / WITH / UNION 等只读查询，拒绝任何写操作、多语句注入、危险函数与系统表访问；</div>
        <div>· sqlglot AST 级校验 + EXPLAIN 全表扫描行数阈值，超过阈值直接拒绝并提示缩小范围；</div>
        <div>· 所有查询与操作写入本地留痕，可按用户、动作、时间、关键字审计与导出归档；</div>
        <div>· 字段脱敏与行级范围在服务端执行，不依赖前端；普通用户无法下载他人生成的文件；</div>
        <div>· 以单表与两到三表关联为主，深层嵌套子查询不在支持范围；数据为本地模拟生成，不含真实业务数据。</div>
      </div>
    </div>
  </div>
</template>

<script setup>
</script>

<style scoped>
.arch { display: flex; flex-direction: column; gap: 6px; }
.arch-row { display: flex; justify-content: center; }
.arch-box { width: 100%; border: 1px solid var(--border); border-radius: 10px; padding: 12px 16px; display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.arch-box b { font-size: 13px; color: var(--brand-dark); }
.arch-box.front { background: #eff6ff; border-color: #bfdbfe; }
.arch-box.back { background: #f8fbff; }
.arch-box.db { background: #f0fdf4; border-color: #bbf7d0; }
.arch-arrow { text-align: center; font-size: 12px; color: var(--muted); }
.sec-list { font-size: 13px; line-height: 2; color: #4b5563; }
html[data-theme="dark"] .sec-list { color: #cbd5e1; }
html[data-theme="dark"] .arch-box.front { background: #12243f; border-color: #1e3a5f; }
html[data-theme="dark"] .arch-box.back { background: #0f1a30; }
html[data-theme="dark"] .arch-box.db { background: #0f2417; border-color: #14532d; }
</style>
