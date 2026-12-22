"""机器人停止后等几秒，重新运行 start-all.bat 的更新步骤并启动。由项目根目录的 loop.bat 调用。

不直接在批处理里循环，是因为按 Ctrl+C 后 cmd 会停下来问“终止批处理操作吗(Y/N)?”。
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
WAIT_SECONDS = 5


def run_once():
    # start-all.bat 负责更新代码和依赖。CHIHARU_PREPARE 让 start.py 什么都不做就返回，
    # 没有输入时 pause 会直接跳过
    subprocess.call(["cmd", "/c", "start-all.bat"], cwd=ROOT, stdin=subprocess.DEVNULL,
                    env={**os.environ, "CHIHARU_PREPARE": "1"})
    subprocess.call([sys.executable, "start.py"], cwd=HERE,
                    env={**os.environ, "CHIHARU_LOOP": "1"})


def main():
    while True:
        # Ctrl+C 会同时发给机器人和这里。运行期间只让机器人停止，等待期间才退出循环
        signal.signal(signal.SIGINT, lambda signum, frame: None)
        run_once()
        signal.signal(signal.SIGINT, signal.default_int_handler)
        print(f"{WAIT_SECONDS} 秒后重新启动。现在再按一次 Ctrl+C 就不再重启。", flush=True)
        time.sleep(WAIT_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已退出循环。")
