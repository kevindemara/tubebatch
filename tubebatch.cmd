@echo off
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Setting up Python environment... 1>&2
    python -m venv "%~dp0.venv" 1>&2
    "%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip 1>&2
    "%~dp0.venv\Scripts\pip.exe" install -r "%~dp0requirements.txt" 1>&2
)
"%~dp0.venv\Scripts\python.exe" "%~dp0cli.py" %*
