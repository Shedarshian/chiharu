"""麻将的配置。单独放在这里，因为 game.py 注册指令时就要知道有哪些规则，而 games 里的模块又都要先读 game.py。"""
from pathlib import Path
from .helper import rel
from .majdsl import Config

DATA = Path(rel("games/maj/config.toml")).parent
config = Config(DATA)
