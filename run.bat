@echo off
cd /d "%~dp0"

rem 优先使用 python.org 的 py 启动器（避免 Anaconda 打包 Python 的旧版运行库与 Qt 冲突）
set "PYCMD=python"
py -3 -c "import sys" >nul 2>nul && set "PYCMD=py -3"

if not exist "venv\Scripts\python.exe" (
    echo [PhotoCull] 首次运行，正在创建虚拟环境并安装依赖，请稍候...
    %PYCMD% -m venv venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败。请安装 Python 3.11+ 后重试。
        pause
        exit /b 1
    )
    "venv\Scripts\python.exe" -m pip install --upgrade pip
    "venv\Scripts\python.exe" -m pip install -r requirements.txt
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [警告] 未找到 ffmpeg，视频预览功能将不可用。
    echo        请从 https://www.gyan.dev/ffmpeg/builds/ 下载并加入 PATH 后重试。
    echo.
)

"venv\Scripts\python.exe" -m photocull.app %*