# Starts the relief poster app on http://127.0.0.1:8790 and opens it in the default browser.
# Ctrl+C in this window stops it.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
& "$here\.venv\Scripts\python.exe" "$here\app\server.py" 8790 --open
