"""一张麻将桌：房间、选项、准备，以及开始后的流程。Discord 和 QQ 的显示方式由 View 的子类实现，在 plugins/maj.py。"""
import asyncio, json, random, time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from nonebot.log import logger
from ..helper.helper import DiscordUser, Group, QQUser, User
from ..helper.maj_config import DATA, config
from .maj_ai import AIS, ai_answer, has_simple
from .maj_text import final_text, is_plain_discard
from ..helper.majdsl import Ask, Match, Round, calls, stats
from ..helper.majdsl.calls import Preset
from ..helper.majdsl.rule import Rule

if config.data["ai"] not in AIS:
    raise ValueError(f"麻将 config.toml 里的 ai 只能是：{' '.join(AIS)}")
SIMPLE = "简单" # 房间里可以单独添加的打法，只有日麻能用

class TableError(Exception):
    "内容是直接回复给玩家的话"

@dataclass
class Player:
    user: User | None # None 是电脑
    name: str
    place: Group | None = None # 从哪里加入的，QQ 上是私聊
    ready: bool = False
    preset: Preset = field(default_factory=Preset)
    ai: str = "" # 电脑的打法，空的是用 config.toml 里的

class View(ABC):
    """牌桌往外发消息的方式。"""
    def __init__(self, table: "Table"):
        self.table = table
    @abstractmethod
    async def room(self, but: User | None = None):
        "开始前的房间情况有变化。but: 已经在回复里看到了的人"
    @abstractmethod
    async def events(self, events: list[tuple], typed: set[int]):
        "公开发生的事，格式见 Round.events。typed: 刚才自己回答的座位，他们知道自己做了什么"
    @abstractmethod
    async def prompt(self, seats: list[int]):
        "询问这些座位"
    @abstractmethod
    async def answered(self, seat: int):
        "这个座位回答了"
    @abstractmethod
    async def round_end(self):
        "一局结束，此时 table.game 还是结束的这一局，table.before 是这一局开始时的分数"
    @abstractmethod
    async def finish(self, text: str):
        "整场结束或者中止"

HINT_FILE = DATA / "no_hint.json" # 关掉了听牌提示的人
def without_hint() -> list[str]:
    return json.loads(HINT_FILE.read_text(encoding="utf-8")) if HINT_FILE.exists() else []
def wants_hint(user: User) -> bool:
    return user_key(user) not in without_hint()
def set_hint(user: User, on: bool):
    others = [key for key in without_hint() if key != user_key(user)]
    HINT_FILE.parent.mkdir(parents=True, exist_ok=True)
    HINT_FILE.write_text(json.dumps(others if on else others + [user_key(user)]), encoding="utf-8")

def user_key(user: User) -> str:
    return f"{'qq' if isinstance(user, QQUser) else 'discord'}:{user.user_id}"
def make_user(key: str, name: str) -> User:
    kind, _, num = key.partition(":")
    return (QQUser if kind == "qq" else DiscordUser)(int(num), name)

class Table:
    tables: "dict[int, Table]" = {}
    seated: "dict[User, Table]" = {}
    def __init__(self, id: int, rule_name: str, chosen: dict, view: type[View]):
        self.id = id
        self.rule_name = rule_name
        self.chosen = chosen # 和配置文件不同的选项
        self.players: list[Player] = []
        self.view = view(self)
        self.match: Match | None = None
        self.current: Round | None = None # 正在显示的一局。下一局的数据可能已经有了，要等结算显示完才换过去
        self.it = None
        self.ask: Ask | None = None
        self.done: dict[int, int | None] = {}
        self.wait: set[int] = set()
        self.typed: set[int] = set() # 上次公布之后自己回答过的座位，不含电脑和鸣牌预设
        self.serial = 0 # 每次询问加一，用来认出过期的按钮
        self.before: list[int] = [] # 这一局开始时的分数
        self.shown = 0 # 这一局已经公布了几个事件
        self.wake = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.closed = False
    # ---- 房间 ----
    @classmethod
    def create(cls, user: User, place: Group, rule_name: str, chosen: dict, view: type[View]) -> "Table":
        if user in cls.seated:
            raise TableError(f"你已经在{cls.seated[user].id}号房间里了。")
        config.load(rule_name, chosen) # 选项写错时在这里报错
        id = next(i for i in range(1, len(cls.tables) + 2) if i not in cls.tables)
        table = cls.tables[id] = cls(id, rule_name, chosen, view)
        table.join(user, place)
        return table
    @property
    def rule(self) -> Rule:
        return config.load(self.rule_name, self.chosen)
    @property
    def size(self) -> int:
        return self.rule.setup["players"]({})
    @property
    def begun(self) -> bool:
        return self.match is not None
    @property
    def game(self) -> Round:
        assert self.current is not None
        return self.current
    @property
    def names(self) -> list[str]:
        return [p.name for p in self.players]
    @property
    def humans(self) -> list[Player]:
        return [p for p in self.players if p.user is not None]
    def seat_of(self, user: User) -> int:
        return next(i for i, p in enumerate(self.players) if p.user == user)
    def unready(self):
        for p in self.humans:
            p.ready = False
    def check_not_begun(self):
        if self.begun:
            raise TableError("对局已经开始了。")
    def join(self, user: User, place: Group):
        self.check_not_begun()
        if user in self.seated:
            raise TableError("你已经在这个房间里了。" if self.seated[user] is self else f"你已经在{self.seated[user].id}号房间里了。")
        if self.players and type(self.humans[0].user) is not type(user):
            raise TableError("Discord 和 QQ 的玩家不能在同一个房间里。")
        if len(self.players) >= self.size:
            raise TableError("房间已经满了。")
        self.players.append(Player(user, self.unique(user.name), place))
        self.seated[user] = self
    def unique(self, name: str) -> str:
        return name if name not in self.names else next(n for i in range(2, 10) if (n := f"{name}({i})") not in self.names)
    def quit(self, user: User):
        self.check_not_begun()
        self.players.remove(self.players[self.seat_of(user)])
        self.seated.pop(user)
        if not self.humans:
            self.close()
    @property
    def simple_ok(self) -> bool:
        """现在的规则能不能添加简单电脑。"""
        return has_simple(self.rule)
    def ai_name(self, ai: str) -> str:
        used = {n.split("(")[0] for n in self.names}
        return next(n for i in range(1, 10) if (n := f"电脑{i}") not in used) + (f"({ai})" if ai else "")
    def set_ai(self, count: int, ai: str = ""):
        "ai 是打法，不写则用 config.toml 里的。count 为负数时去掉电脑，这时写了 ai 就只去掉这种"
        self.check_not_begun()
        if ai == SIMPLE and count > 0 and not self.simple_ok:
            raise TableError("电脑（简单）只能用在日麻里，这个规则请用普通的电脑。")
        for _ in range(-count):
            if (p := next((p for p in reversed(self.players) if p.user is None and ai in ("", p.ai)), None)) is None:
                raise TableError("房间里没有这种电脑玩家。" if ai else "房间里没有电脑玩家。")
            self.players.remove(p)
        for _ in range(count):
            if len(self.players) >= self.size:
                raise TableError("房间已经满了。")
            self.players.append(Player(None, self.ai_name(ai), ready=True, ai=ai))
    def set_rule(self, rule_name: str, chosen: dict):
        self.check_not_begun()
        config.load(rule_name, chosen)
        self.rule_name, self.chosen = rule_name, chosen
        if not self.simple_ok: # 换成了简单电脑不会打的规则
            for p in self.players:
                if p.ai == SIMPLE:
                    p.ai, p.name = "", p.name.split("(")[0]
        self.unready()
    @property
    def can_start(self) -> bool:
        return not self.begun and len(self.players) == self.size and all(p.ready for p in self.players)
    def toggle_ready(self, user: User):
        self.check_not_begun()
        p = self.players[self.seat_of(user)]
        p.ready = not p.ready
    def close(self):
        self.closed = True
        self.tables.pop(self.id, None)
        for p in self.humans:
            if self.seated.get(p.user) is self: # type: ignore
                self.seated.pop(p.user) # type: ignore
        self.file.unlink(missing_ok=True)
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
    # ---- 对局 ----
    def draw_seats(self):
        """随机排座次，第一位是东家。在公布座次之前调用。"""
        random.shuffle(self.players)
    def start(self):
        self.match = Match(self.rule, random.getrandbits(32))
        self.it = self.match.play()
        self.ask = next(self.it)
        self.new_round()
        self.run()
    def run(self):
        self.task = asyncio.create_task(self.loop())
        self.task.add_done_callback(self.on_done)
    def on_done(self, task: asyncio.Task):
        if not task.cancelled() and (e := task.exception()):
            logger.opt(exception=e).error(f"麻将 {self.id} 号房间出错，对局停在这里，可以用 end 结束")
    def new_round(self):
        assert self.match
        self.current = self.match.rounds[-1]
        self.before = [p.score for p in self.game.players]
        self.shown = 0
        for p in self.players: # 要鸣什么牌每局都不同，不沿用上一局的；关闭鸣牌整场有效
            p.preset = Preset(mute=p.preset.mute)
    async def publish(self, game: Round) -> bool:
        """公布还没公布的事件，返回其中有没有打牌。"""
        new = game.events[self.shown:]
        self.shown = len(game.events)
        if new:
            await self.view.events(new, self.typed)
        self.typed = set()
        return any(e[0] == "act" and isinstance(e[2].choice, list) and e[2].action.window == "turn" for e in new)
    async def loop(self):
        assert self.match and self.it
        while self.ask is not None:
            game, ask = self.game, self.ask
            if await self.publish(game):
                await asyncio.sleep(random.uniform(*config.pause()))
            self.decide(game, ask)
            if self.wait:
                self.wake.clear()
                await self.view.prompt(sorted(self.wait))
                await self.wake.wait()
            answers = {s: self.done.get(s) for s in ask.options}
            self.serial += 1
            try:
                self.ask = self.it.send(answers)
            except StopIteration:
                self.ask = None
            if self.ask is None or self.match.rounds[-1] is not game:
                await self.publish(game)
                await self.end_round(game)
                if self.ask is not None:
                    self.new_round()
            self.save()
        text = final_text(self.match, self.names)
        self.close()
        await self.view.finish(text)
    def decide(self, game: Round, ask: Ask):
        """电脑、鸣牌预设和只有一种选择的人不用问，其余的放进 self.wait。"""
        self.serial += 1
        presets = {s: p.preset for s, p in enumerate(self.players)}
        self.done, wait = calls.triage(ask, presets)
        for s in list(wait):
            options = ask.options[s]
            if self.players[s].user is None:
                self.done[s] = ai_answer(self.players[s].ai or config.data["ai"], game, s, options, ask)
            elif ask.window == "turn" and len(options) == 1 and is_plain_discard(options[0]): # 立直后摸切
                self.done[s] = 0
        self.wait = set(wait) - self.done.keys()
        if calls.settled(ask, self.done, list(self.wait)):
            self.wait = set()
    async def answer(self, seat: int, index: int | None):
        assert self.ask
        self.done[seat] = index
        self.typed.add(seat)
        self.wait.discard(seat)
        if calls.settled(self.ask, self.done, list(self.wait)):
            self.wait = set()
        if not self.wait:
            self.wake.set()
        await self.view.answered(seat)
    async def end_round(self, game: Round):
        record = stats.summarize(game, self.before)
        if len(self.humans) == len(self.players): # 有电脑参加的不计入统计
            record |= dict(time=int(time.time()), who=[user_key(p.user) for p in self.players], name=self.rule_name) # type: ignore
            with open(DATA / "records.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        await self.view.round_end()
    # ---- 存档 ----
    @property
    def file(self) -> Path:
        return DATA / "tables" / f"{self.id}.json"
    def save(self):
        if self.closed or self.match is None:
            return
        self.file.parent.mkdir(exist_ok=True)
        data = dict(id=self.id, rule=self.rule_name, chosen=self.chosen, before=self.before, match=self.match.record(),
            players=[dict(user=p.user and user_key(p.user), name=p.name, place=p.place and p.place.key, ai=p.ai, mute=p.preset.mute) for p in self.players])
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.file)
    @classmethod
    def restore(cls, path: Path, view: type[View]) -> "Table":
        """读取机器人关闭时没有打完的对局，还没有继续，要再调用 run。"""
        data = json.loads(path.read_text(encoding="utf-8"))
        table = cls(data["id"], data["rule"], data["chosen"], view)
        table.players = [Player(make_user(p["user"], p["name"]) if p["user"] else None, p["name"],
            Group.from_key(p["place"]) if p["place"] else None, True, Preset(mute=p.get("mute", False)), p.get("ai", "")) for p in data["players"]]
        table.match, table.it, table.ask = Match.restore(table.rule, data["match"])
        table.current = table.match.rounds[-1]
        table.before, table.shown = data["before"], len(table.current.events)
        cls.tables[table.id] = table
        for p in table.humans:
            cls.seated[p.user] = table # type: ignore
        return table

def saved_tables(qq: bool) -> list[Path]:
    """还没有打完的存档。"""
    paths = []
    for path in sorted((DATA / "tables").glob("*.json")):
        users = [p["user"] for p in json.loads(path.read_text(encoding="utf-8"))["players"] if p["user"]]
        if users[0].startswith("qq:") == qq:
            paths.append(path)
    return paths

def tally(user: User) -> dict[str, "stats.Tally"]:
    """一个人在各个规则下的统计。"""
    key, out = user_key(user), {}
    path = DATA / "records.jsonl"
    if not path.exists():
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            record = json.loads(line)
            for seat, who in enumerate(record["who"]):
                if who == key:
                    out.setdefault(record["name"], stats.Tally()).add(record, seat)
    return out
