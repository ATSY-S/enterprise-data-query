# 企业数据智能查询系统 · 后端镜像（FastAPI + Uvicorn）
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 中文字体（Word/PDF/报告图表渲染需要）
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY eval ./eval
COPY scripts ./scripts
# 内置演示业务库（8 表 6 万行）；空命名卷首次挂载会继承该目录
COPY data ./data

# 首次构建可用内置演示库；生产可用 volume 挂载 /app/data 与 /app/output
RUN mkdir -p /app/data /app/output /app/logs
COPY .env.example ./.env.example

EXPOSE 8600

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8600/api/health || exit 1

WORKDIR /app/backend
CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8600"]
