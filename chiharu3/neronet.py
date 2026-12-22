"""读取同一目录结构下 NeroNet 自动生成的 OneBot 连接信息。"""
import json
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
# <项目根目录>/chiharu/chiharu3 和 <项目根目录>/NeroNet
NERONET_DIR = HERE.parent.parent / "NeroNet"
DATA_DIR = NERONET_DIR / "data"


class Server(NamedTuple):
    port: int
    token: str

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}"


def find_ws_server() -> Server | None:
    """NeroNet 第一次接入机器人 QQ 后才会生成这份配置，在那之前返回 None。"""
    files = sorted(DATA_DIR.glob("config/onebot_*.json"),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    for file in files:
        try:
            servers = json.loads(file.read_text(encoding="utf-8"))["networks"]["wsServers"]
        except (OSError, ValueError, KeyError):
            continue
        for server in servers:
            if server.get("enabled", True) and server.get("role", "Universal") == "Universal":
                return Server(server["port"], server.get("accessToken", ""))
    return None
