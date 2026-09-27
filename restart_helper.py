import sys
import time
import subprocess
from pathlib import Path

TASK_NAME = "DS_Production"


def task_exists():
    return subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def find_pids(port):
    try:
        out = subprocess.check_output(["netstat", "-ano", "-p", "tcp"], text=True, errors="ignore")
    except Exception:
        return set()
    result = set()
    needle = f":{port}"
    for line in out.splitlines():
        if needle in line and "LISTENING" in line.upper():
            parts = line.split()
            if parts and parts[-1].isdigit():
                result.add(parts[-1])
    return result


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5088
    project = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent
    time.sleep(3)
    if task_exists():
        subprocess.run(["schtasks", "/End", "/TN", TASK_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for pid in find_pids(port):
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    if task_exists():
        subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        vbs = project / "start_production_hidden.vbs"
        subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(project), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
