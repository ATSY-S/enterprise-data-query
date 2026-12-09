@echo off
rem ===========================================================================
rem  企业数据智能查询系统 - 一键启动（后端 8600 + 前端 8601）
rem
rem  双击本文件即可。已经在跑的话，它只打开浏览器，不会重复起进程。
rem  手动启动（等价）：
rem    backend 目录： ..\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8600
rem    frontend 目录：npm run dev
rem ===========================================================================
setlocal
cd /d "%~dp0"

echo ============================================================
echo   企业数据智能查询系统  v0.9.0
echo   界面 http://127.0.0.1:8601    接口 http://127.0.0.1:8600
echo ============================================================
echo.

rem ---------- 0. 已经在跑就别重复起 ----------
netstat -ano | findstr /c:":8601" | findstr /c:"LISTENING" >nul 2>&1
if not errorlevel 1 goto already

rem ---------- 1. 选解释器：优先项目内 .venv ----------
set "PYREL=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PYREL=..\.venv\Scripts\python.exe"

if "%PYREL%"=="python" goto chk_sys
"%~dp0.venv\Scripts\python.exe" -c "import fastapi, uvicorn" >nul 2>&1
goto chk_res
:chk_sys
python -c "import fastapi, uvicorn" >nul 2>&1
:chk_res
if not errorlevel 1 goto env_ok

echo [错误] 当前 Python 环境缺少依赖，后端起不来。
echo.
echo   在项目根目录执行一次：
echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
echo   如果连 .venv 都没有，先建环境再装依赖：
echo     python -m venv .venv
echo.
pause
exit /b 1

:env_ok
echo [1/3] Python 环境：%PYREL%

rem ---------- 2. 前端依赖只装一次 ----------
if exist "%~dp0frontend\node_modules" goto has_nm
echo [准备] 首次运行，安装前端依赖（约 1-2 分钟，只做一次）...
pushd "%~dp0frontend"
call npm install
popd
:has_nm

rem ---------- 3. 起两个服务，各自一个窗口 ----------
echo [2/3] 启动后端 http://127.0.0.1:8600
start "DataQuery-backend" /d "%~dp0backend" cmd /k "%PYREL% -m uvicorn api:app --host 127.0.0.1 --port 8600"

echo [3/3] 启动前端 http://127.0.0.1:8601
start "DataQuery-frontend" /d "%~dp0frontend" cmd /k "npm run dev"

rem ---------- 4. 等前端监听再开浏览器 ----------
set /a n=0
:wait
netstat -ano | findstr /c:":8601" | findstr /c:"LISTENING" >nul 2>&1
if not errorlevel 1 goto open
set /a n+=1
if %n% lss 40 goto wait_more
echo [提示] 前端还没起来，请看一眼 DataQuery-frontend 窗口里的报错。
goto open
:wait_more
ping -n 2 127.0.0.1 >nul
goto wait

:open
start "" http://127.0.0.1:8601
echo.
echo 两个窗口各跑一个服务，关闭窗口即停止。
echo 想先自检一遍：.venv\Scripts\python.exe scripts\smoke.py
goto done

:already
echo [跳过] 服务已经在运行，直接打开浏览器。
start "" http://127.0.0.1:8601

:done
echo.
pause
endlocal
