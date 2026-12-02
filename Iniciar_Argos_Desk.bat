@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

title Argos Desk - Lanzador Local
echo ============================================================
echo   Argos Desk - Iniciando servicios locales
echo ============================================================
echo.

if not exist "frontend\.env.local" (
  if exist "frontend\.env.local.example" (
    copy /y "frontend\.env.local.example" "frontend\.env.local" >nul
    echo [OK] Creado frontend\.env.local desde plantilla ^(modo prod por defecto^).
  )
)

set "ARGOS_MODE="
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /r /b /i "ARGOS_ENV_MODE=" "frontend\.env.local" 2^>nul`) do set "ARGOS_MODE=%%B"
if not defined ARGOS_MODE set "ARGOS_MODE=local"
echo [INFO] Modo API activo en frontend\.env.local: %ARGOS_MODE%
echo.

:: 1. PostgreSQL local (Docker puerto 5433)
where docker >nul 2>&1
if %errorlevel%==0 (
  docker info >nul 2>&1
  if %errorlevel%==0 (
    echo [1/3] Verificando PostgreSQL local ^(Docker puerto 5433^)...
    docker compose up -d
  ) else (
    echo [1/3] Docker Desktop cerrado; omitiendo Postgres local.
  )
) else (
  echo [1/3] Docker no encontrado en PATH; omitiendo Postgres local.
)
echo.

:: 2. Backend FastAPI (puerto 8001)
netstat -ano | findstr /r ":8001 .*LISTENING" >nul 2>&1
if %errorlevel%==0 (
  echo [2/3] Backend FastAPI ya esta corriendo en http://127.0.0.1:8001
) else (
  if exist ".venv\Scripts\uvicorn.exe" (
    echo [2/3] Iniciando Backend FastAPI en ventana nueva ^(puerto 8001^)...
    start "Argos Backend (8001)" /d "%~dp0" cmd /k ".\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8001 --reload"
  ) else (
    echo [WARN] No se encontro .venv\Scripts\uvicorn.exe. Instala dependencias Python primero.
  )
)

:: 3. Frontend Next.js (puerto 3000)
netstat -ano | findstr /r ":3000 .*LISTENING" >nul 2>&1
if %errorlevel%==0 (
  echo [3/3] Frontend Next.js ya esta corriendo en http://127.0.0.1:3000
) else (
  if not exist "frontend\node_modules" (
    echo [INFO] Instalando dependencias npm en frontend...
    pushd frontend && call npm install && popd
  )
  echo [3/3] Iniciando Frontend Next.js en ventana nueva ^(puerto 3000^)...
  start "Argos Frontend (3000)" /d "%~dp0frontend" cmd /k "npm run dev -- -H 127.0.0.1 -p 3000"
)

echo.
echo Esperando a que http://127.0.0.1:3000 responda...
powershell -NoProfile -Command "for($i=0;$i -lt 30;$i++){try{$c=New-Object System.Net.Sockets.TcpClient('127.0.0.1',3000);$c.Close();exit 0}catch{};Start-Sleep -Seconds 1};exit 1" >nul 2>&1
if %errorlevel%==0 (
  echo [OK] Servicio listo en http://127.0.0.1:3000
  if /i not "%~1"=="--no-open" (
    start "" "http://127.0.0.1:3000"
  )
) else (
  echo [WARN] El frontend aun esta compilando; abre http://127.0.0.1:3000 en unos segundos.
)

echo.
echo Para detener los servicios luego, cierra las ventanas "Argos Backend" y "Argos Frontend".
if /i not "%~1"=="--no-open" (
  timeout /t 4 >nul
)
