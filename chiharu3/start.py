"""依次启动 QQ、NeroNet 和机器人。由项目根目录的 start-all.bat 调用。"""
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from neronet import DATA_DIR, HERE, NERONET_DIR, Server, find_ws_server

NERONET_STATUS_PORT = 5100
WAIT_SECONDS = 300
RESTART_CODE = 2


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def qq_running() -> bool:
    result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq QQ.exe", "/NH"],
                            capture_output=True)
    return b"QQ.exe" in result.stdout


def find_qq() -> Path | None:
    import winreg
    candidates = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\QQ") as key:
            uninstall = winreg.QueryValueEx(key, "UninstallString")[0]
            candidates.append(Path(uninstall.strip('"')).parent / "QQ.exe")
    except OSError:
        pass
    for name in ("ProgramFiles", "ProgramFiles(x86)"):
        if base := os.environ.get(name):
            candidates.append(Path(base) / "Tencent" / "QQNT" / "QQ.exe")
    return next((path for path in candidates if path.is_file()), None)


def start_qq():
    if qq_running():
        print("[1/3] QQ 已在运行")
    elif path := find_qq():
        print("[1/3] 启动 QQ，请登录机器人账号")
        subprocess.Popen([str(path)], cwd=path.parent)
    else:
        print("[1/3] 没有找到 QQ，请自己打开 QQ 并登录机器人账号")


def start_neronet():
    if port_open(NERONET_STATUS_PORT):
        print("[2/3] NeroNet 已在运行")
        return
    print("[2/3] 启动 NeroNet（在新窗口里）")
    subprocess.Popen(["cmd", "/c", "start.bat"], cwd=NERONET_DIR,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


def wait_onebot() -> Server | None:
    print("      等待 NeroNet 接入 QQ，第一次可能要几分钟……")
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        server = find_ws_server()
        if server and port_open(server.port):
            return server
        time.sleep(2)
    return None


def main():
    if os.environ.get("CHIHARU_PREPARE"): # loop.py 只需要 start-all.bat 的更新步骤
        return
    if not (NERONET_DIR / "start.bat").is_file():
        sys.exit(f"没有找到 NeroNet：{NERONET_DIR}")
    if not (DATA_DIR / "account-binding.json").exists():
        print("NeroNet 会记住第一次接入的 QQ 账号，之后不能直接更换。")
        print("请先退出其他 QQ，只登录机器人账号。")
        input("准备好后按回车继续……")
    start_qq()
    start_neronet()
    if server := wait_onebot():
        print(f"      NeroNet 已就绪：{server.url}")
    else:
        print("      NeroNet 还没有就绪，请看 NeroNet 窗口里的原因。这次先启动机器人。")
    print("[3/3] 启动机器人，按 Ctrl+C 停止")
    try:
        # -python.shutdown 以退出码 2 结束，表示要重新启动。由 loop.py 运行时交给它重启
        while (code := subprocess.call([sys.executable, "bot.py"], cwd=HERE)) == RESTART_CODE \
                and not os.environ.get("CHIHARU_LOOP"):
            print("      重新启动机器人")
    except KeyboardInterrupt:
        code = 0
    print("机器人已停止。NeroNet 仍在后台运行，要停止它请运行 NeroNet\\stop.bat。")
    sys.exit(code)


if __name__ == "__main__":
    main()
