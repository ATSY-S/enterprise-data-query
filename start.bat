@echo off
rem 一键启动：后端 8600 + 前端 8601，并打开浏览器。
rem 依赖：Python（已装 requirements.txt）、Node（frontend 已 npm install）。
rem 若 Python 不在 PATH，先设 PYTHON 环境变量指向解释器，例如：
rem   set PYTHON=C:\path\to\venv\Scripts\python.exe
setlocal
cd /d "%~dp0"
if not defined PYTHON set PYTHON=python

echo [1/3] 启动后端 http://127.0.0.1:8600
start "DataQuery-backend" cmd /k "cd /d %~dp0backend && %PYTHON% -m uvicorn api:app --host 127.0.0.1 --port 8600"

echo [2/3] 启动前端 http://127.0.0.1:8601
start "DataQuery-frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

echo [3/3] 等待端口就绪后打开浏览器（约 6 秒）
timeout /t 6 >nul
start "" http://127.0.0.1:8601

echo.
echo 两个窗口各自跑一个服务，关闭窗口即停止。
echo 想先自检一遍：%PYTHON% scripts\smoke.py
endlocal
