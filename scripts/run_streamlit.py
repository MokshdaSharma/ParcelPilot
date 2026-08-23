import subprocess
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

env = os.environ.copy()
env["PYTHONUNBUFFERED"] = "1"
env["PYTHONPATH"] = PROJECT_ROOT

log_path = os.path.join(PROJECT_ROOT, "streamlit_run.log")
print(f"Starting Streamlit, logging to: {log_path}")

with open(log_path, "w", encoding="utf-8") as log_file:
    process = subprocess.Popen(
        ["streamlit", "run", "app/streamlit_app.py", "--server.port", "8504"],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=log_file,
        stderr=log_file,
        text=True,
        bufsize=1
    )
    
    try:
        process.wait()
    except KeyboardInterrupt:
        process.terminate()
