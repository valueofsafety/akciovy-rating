@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  echo Prve spustenie: instalujem kniznice, chvilu to potrva...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
python run.py %*
pause
