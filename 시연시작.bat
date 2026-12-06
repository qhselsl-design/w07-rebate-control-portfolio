@echo off
chcp 65001 >nul
rem W07 시연 시작: 화면 서버(Flask) + Cloudflare 임시 터널
rem 시연 기기에서는 아래에 나오는 https://....trycloudflare.com 주소만 입력하면 된다.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if "%W07_PORT%"=="" set W07_PORT=8507

echo.
echo  [1/2] 화면 서버를 켭니다 (새 창, 포트 %W07_PORT%)
start "W07 화면 서버" cmd /k python -X utf8 -m web.server

set CF=cloudflared
if exist "%~dp0tools\cloudflared.exe" set CF="%~dp0tools\cloudflared.exe"
where %CF% >nul 2>nul
if errorlevel 1 if not exist "%~dp0tools\cloudflared.exe" (
  echo.
  echo  cloudflared가 없습니다. 한 번만 설치하세요:
  echo      winget install --id Cloudflare.cloudflared
  echo  설치 뒤 이 파일을 다시 실행하세요. 지금은 이 컴퓨터에서만 http://localhost:%W07_PORT% 로 열립니다.
  pause
  exit /b 1
)

echo.
echo  [2/2] Cloudflare 터널을 엽니다. 아래 상자 안의 https://....trycloudflare.com 주소를 시연 기기에 입력하세요.
echo        이 창을 닫으면 주소가 끊깁니다. 다시 켜면 주소가 바뀝니다.
echo.
%CF% tunnel --url http://localhost:%W07_PORT%
