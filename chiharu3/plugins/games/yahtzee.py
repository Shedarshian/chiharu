from asyncio import sleep
import random
from collections import Counter
from collections.abc import Awaitable, Callable
from enum import Enum, auto
from typing import Any
from pydantic.dataclasses import dataclass
from dataclasses import field
from pydantic import ConfigDict
from nonebot.params import CommandArg, Depends, EventMessage
from nonebot.adapters import Bot, Event, Message
from nonebot.adapters.discord.commands import CommandOption
from nonebot.matcher import Matcher
from ..game import GameSameGroup, GameData, DeleteFunc, matcher_message
from ..game import matcher as play
from .achievement import achievement
from ..helper.helper import Group, User, getUser, getGroup, requireNoDM
from ..helper.buttons import ITEMS, NO, YES, Button, Choice, send_with_buttons
from ..helper.platform import qq_command, is_group_admin, is_superuser
from ..helper.yahtzee_ai import best_move

class Player:
    class Name(Enum):
        一 = auto()
        二 = auto()
        三 = auto()
        四 = auto()
        五 = auto()
        六 = auto()
        全选 = auto()
        四骰同花 = auto()
        葫芦 = auto()
        小顺 = auto()
        大顺 = auto()
        快艇 = auto()
    def __init__(self):
        self.scoreboard: dict[Player.Name, int] = {}
        self._fixed_dice: list[int] = []
        self._float_dice: list[int] = []
        self.rolled_count = 3
    @property
    def temp_scoreboard(self):
        d = list(sorted(self._float_dice + self._fixed_dice))
        t = {}
        t[Player.Name.一] = sum((c for c in d if c == 1), 0)
        t[Player.Name.二] = sum((c for c in d if c == 2), 0)
        t[Player.Name.三] = sum((c for c in d if c == 3), 0)
        t[Player.Name.四] = sum((c for c in d if c == 4), 0)
        t[Player.Name.五] = sum((c for c in d if c == 5), 0)
        t[Player.Name.六] = sum((c for c in d if c == 6), 0)
        t[Player.Name.全选] = sum(d, 0)
        ss = set(d)
        s = Counter(d)
        s_val = set(s.values())
        t[Player.Name.快艇] = 50 if s_val == {5} else 0
        t[Player.Name.四骰同花] = sum(d, 0) if s_val == {4, 1} or s_val == {5} else 0
        t[Player.Name.葫芦] = sum(d, 0) if s_val == {3, 2} or s_val == {5} else 0
        t[Player.Name.大顺] = 30 if ss == {1, 2, 3, 4, 5} or ss == {2, 3, 4, 5, 6} else 0
        t[Player.Name.小顺] = 15 if {1, 2, 3, 4} <= ss or {2, 3, 4, 5} <= ss or {3, 4, 5, 6} <= ss else 0
        return t
    @property
    def _all_dice(self):
        return sorted(self._fixed_dice + self._float_dice)
    def roll(self):
        self._float_dice = sorted([random.randint(1, 6) for i in range(5 - len(self._fixed_dice))])
        self.rolled_count -= 1
        if self.rolled_count == 0:
            self._fixed_dice += self._float_dice
            self._float_dice = []
        self._fixed_dice.sort()
    def unfix(self, unfixed: list[int]):
        t = self._all_dice
        for c in unfixed:
            try:
                t.remove(c)
            except ValueError:
                return -1
        self._float_dice = list(unfixed)
        self._fixed_dice = t
    def score(self, name: Name):
        if name in self.scoreboard:
            return -1
        self.scoreboard[name] = self.temp_scoreboard[name]
        self.rolled_count = 3
        self._fixed_dice = []
        self._float_dice = []
        return self.scoreboard[name]
    @property
    def wjscore(self):
        return sum(self.scoreboard[Player.Name.__members__[x]] for x in ['一', '二', '三', '四', '五', '六'] if Player.Name.__members__[x] in self.scoreboard)
    @property
    def final_score(self):
        if self.wjscore >= 63:
            return sum(self.scoreboard.values()) + 35
        else:
            return sum(self.scoreboard.values())
    def __repr__(self):
        return str(self.__dict__)
    @property
    def fixed_dice(self):
        return '无' if len(self._fixed_dice) == 0 else ",".join(map(str, self._fixed_dice))
    @property
    def float_dice(self):
        return '无' if len(self._float_dice) == 0 else ",".join(map(str, self._float_dice))
    @property
    def all_dice(self):
        return '无' if len(a := self._all_dice) == 0 else ",".join(map(str, a))
    @property
    def str_scoreboard(self):
        return '  '.join(f'{name.name}：{self.scoreboard[name]}分' for name in Player.Name if name in self.scoreboard) + f'\n总分：{self.final_score}分'
    @property
    def str_temp_scoreboard(self):
        t = self.temp_scoreboard
        return '  '.join(f'{name.name}：{t[name]}分' for name in Player.Name if name not in self.scoreboard)

class AI(Player):
    def process(self) -> tuple[str, list[int]]:
        used = sum(1 << name.value - 1 for name in self.scoreboard)
        category, reroll = best_move(used, self.wjscore, self._all_dice, self.rolled_count)
        if category is None:
            return "重扔", reroll
        return "计分", [category + 1]
    async def turn(self, matcher: Matcher, interval: float, last: bool=False):
        """走完一回合。last: 最后一回合不报当前得分，由调用者报最终得分。"""
        self.roll()
        while True:
            if self.rolled_count == 0:
                await matcher.send(f'AI骰子为{self.fixed_dice}\n剩余重扔次数：0')
            else:
                await matcher.send(f'AI扔出骰子{self.float_dice}，已固定骰子{self.fixed_dice}，总骰子{self.all_dice}\n剩余重扔次数：{self.rolled_count}')
            await sleep(interval)
            do, which = self.process()
            if do == "计分":
                choose = Player.Name(which[0])
                self.score(choose)
                await matcher.send("AI计分" + choose.name + ("。" if last else "，当前得分：\n" + self.str_scoreboard))
                await sleep(1)
                return
            await matcher.send("AI重扔" + ",".join(str(i) for i in which) + "。")
            await sleep(1)
            self.unfix(which)
            self.roll()

# Required to all have default parameters
@dataclass(config=ConfigDict(arbitrary_types_allowed=True))
class YahtzeeGameData(GameData):
    boards: list[Player] = field(default_factory=list)
    current_player: int = 0
    ai: AI | None = None
    ai_moving: bool = False
    @property
    def current_name(self):
        return self.players[self.current_player].name

yahtzee = GameSameGroup('yahtzee', '快艇骰子', (1, 4), YahtzeeGameData,
    qq_hint="\n可使用-play.yahtzee.addai添加AI。")

async def send_dice(bot: Bot, group: Group, matcher: Matcher, data: YahtzeeGameData, text: str):
    "发送当前骰子，在 QQ 群里可以点表情选择要重扔的"
    index, p = data.current_player, data.boards[data.current_player]
    if p.rolled_count == 0:
        await matcher.send(text)
        return
    count, turn = p.rolled_count, len(p.scoreboard)
    def who(user: User, admin: bool) -> bool:
        return user == data.players[index]
    dice = p._float_dice + p._fixed_dice # 与文字里的顺序相同
    choices = [Choice(emoji, str(point), who) for emoji, point in zip(ITEMS, dice)]
    def reroll() -> str | None:
        chosen = [choice.label for choice in choices if choice.chosen]
        return "重扔 " + ",".join(chosen) if chosen else None
    await send_with_buttons(bot, group, matcher.send, text, [*choices, Button(YES, "", who, reroll)],
        lambda: yahtzee.center.get(group) is data and data.current_player == index
            and p.rolled_count == count and len(p.scoreboard) == turn,
        "　".join(f"{c.emoji}{c.label}" for c in choices) + f"\n也可以点选要重扔的骰子，再点{YES}重扔")

@yahtzee.start()
async def yahtzee_begin(matcher: Matcher, bot: Bot,
                        group: Group=Depends(getGroup),
                        data: YahtzeeGameData=yahtzee.data):
    # data: {'players': [qq], 'game': GameSameGroup instance, 'args': [args], 'anything': anything}
    await matcher.send('游戏开始，任何时候输入"查看分数"可以查看全部玩家当前分数')
    # await bot.send_to(group.channel_id, '游戏开始，任何时候输入"查看分数"可以查看全部玩家当前分数')
    #开始游戏
    data.boards = [Player() for qq in data.players]
    data.current_player = 0
    p = data.boards[0]
    p.roll()
    await send_dice(bot, group, matcher, data, f'玩家{data.current_name}扔出骰子{p.float_dice}，已固定骰子{p.fixed_dice}\n剩余重扔次数：{p.rolled_count}\n输入如"重扔 5,5,6"重扔，如"计分 快艇"计分')

@yahtzee.process()
async def yahtzee_process(matcher: Matcher, bot: Bot,
                          data: YahtzeeGameData=yahtzee.data,
                          delete_func: DeleteFunc=yahtzee.delete_func,
                          message: Message=EventMessage(),
                          user: User=Depends(getUser),
                          group: Group=Depends(getGroup)):
    if not data.boards or data.ai_moving:
        return
    p: Player = data.boards[data.current_player]
    command = message.extract_plain_text().strip()
    if command.startswith('重扔') and user == data.players[data.current_player]:
        if p.rolled_count <= 0:
            await matcher.send("您没有重扔次数！")
            return
        try:
            if p.unfix([int(c) for c in command[2:].strip().replace('，', ',').split(',')]) == -1:
                await matcher.send('未发现骰子，请重新输入')
                return
        except ValueError:
            await matcher.send('未发现骰子，请重新输入')
            return
        p.roll()
        if p.rolled_count == 0:
            await matcher.send(f'玩家{data.current_name}骰子为{p.fixed_dice}\n可选计分项为：{p.str_temp_scoreboard}，\n输入如"计分 快艇"计分')
        else:
            await send_dice(bot, group, matcher, data, f'玩家{data.current_name}扔出骰子{p.float_dice}，已固定骰子{p.fixed_dice}\n剩余重扔次数：{p.rolled_count}\n输入如"重扔 5,5,6"重扔，如"计分 快艇"计分')
    elif command.startswith('计分') and user == data.players[data.current_player]:
        c = command[2:].strip()
        if c not in Player.Name.__members__:
            await matcher.send('未发现此计分项，请重新输入')
            return
        ret = p.score(Player.Name.__members__[c])
        if ret == -1:
            await matcher.send(f'计分项{c}已计过，请重新输入')
            return
        await matcher.send(f'玩家{data.current_name}计分 {c}，{ret}点。')
        data.current_player += 1
        if data.current_player >= len(data.players):
            data.current_player = 0
            if (ai := data.ai) is not None:
                data.ai_moving = True
                try:
                    await ai.turn(matcher, 4)
                finally:
                    data.ai_moving = False
                if yahtzee.center.get(group) is not data:
                    return # AI 行动期间对局被结束了
            if len(data.boards[data.current_player].scoreboard) == 12:
                await matcher.send('游戏结束，计分板如下：\n' + '\n'.join(f'玩家{player.name}分数：\n{board.str_scoreboard}\n总分为：{board.final_score}分' for (player, board) in zip(data.players, data.boards)) + (f'\nAI分数：\n{data.ai.str_scoreboard}\n总分为：{data.ai.final_score}分' if data.ai is not None else ""))
                f = [board.final_score for board in data.boards]
                if data.ai is not None:
                    f.append(data.ai.final_score)
                m = max(f)
                await matcher.send('玩家' + '，'.join([([x.name for x in data.players] + ["AI"])[i] for i, x in enumerate(f) if x == m]) + '胜出！')
                if m > 200:
                    for i, x in enumerate(f):
                        is_ai = data.ai is not None and i == len(f) - 1
                        if not is_ai and x == m:
                            if achievement.yahtzee.get(data.players[i].user_id):
                                await matcher.send(achievement.yahtzee.get_str())
                        if is_ai and x == m:
                            if achievement.yahtzee.get("3335928706"):
                                await matcher.send(achievement.yahtzee.get_str())
                            achievement.yahtzee.get("2711644761")
                await delete_func()
                return
        p = data.boards[data.current_player]
        p.roll()
        await send_dice(bot, group, matcher, data, f'轮到玩家{data.current_name}，扔出骰子{p.float_dice}，已固定骰子{p.fixed_dice}\n剩余重扔次数：{p.rolled_count}\n输入如"重扔 5,5,6"重扔，如"计分 快艇"计分')
    elif command == '查看分数' or command == '查询分数':
        await matcher.send('\n'.join(f'玩家{player.name}分数：\n{board.str_scoreboard}' for (player, board) in zip(data.players, data.boards)) + (f"\nAI分数：\n{data.ai.str_scoreboard}" if data.ai is not None else ""))
    elif command == '重新查询':
        await send_dice(bot, group, matcher, data, f'您当前扔出骰子{p.float_dice}，已固定骰子{p.fixed_dice}\n剩余重扔次数：{p.rolled_count}\n输入如"重扔 5,5,6"重扔，如"计分 快艇"计分')

def add_ai(group: Group, user: User) -> str:
    if group in yahtzee.center:
        return '正在游戏中，无法加入ai。'
    data = yahtzee.uncomplete.get(group)
    if not isinstance(data, YahtzeeGameData) or user not in data.players:
        return '请先加入游戏再添加ai。'
    data.ai = AI()
    return "已为此局游戏添加ai。"

@play.handle_sub_command('yahtzee', 'addai')
async def yahtzee_addai(group: Group=Depends(getGroup), user: User=Depends(getUser)):
    await play.send_response(add_ai(group, user))
qq_addai = qq_command('play.yahtzee.addai', des='给等待开始的对局添加AI')
@qq_addai.handle()
async def qq_yahtzee_addai(group: Group=Depends(getGroup), user: User=Depends(getUser)):
    await qq_addai.send(add_ai(group, user))

class AIShow:
    "一场AI表演。由发起者输入“确认”开始，每回合之后输入“继续”"
    shows: dict[Group, 'AIShow'] = {}
    def __init__(self, user: User, interval: float):
        self.user = user
        self.interval = interval
        self.ai = AI()
        self.started = False
        self.moving = False

def begin_show(event: Event, group: Group, user: User, interval: float) -> str:
    if not is_group_admin(event) and not is_superuser(user):
        return "本指令仅限管理员使用。"
    if group in yahtzee.center or group in yahtzee.uncomplete:
        return "本群已有对局！"
    if group in AIShow.shows and AIShow.shows[group].started:
        return "AI表演正在进行中。"
    if not 1 <= interval <= 60:
        return "操作间隔不可小于1s或大于60s"
    AIShow.shows[group] = AIShow(user, interval)
    return f"将开始快艇骰子AI表演，操作间隔为{interval:g}s，输入“确认”继续，输入返回退出。"

async def send_show(bot: Bot, group: Group, send: Callable[[str], Awaitable[Any]], text: str):
    "等待发起者确认或继续"
    show = AIShow.shows[group]
    turn = len(show.ai.scoreboard)
    def who(user: User, admin: bool) -> bool:
        return user == show.user
    await send_with_buttons(bot, group, send, text,
        [Button(YES, "继续" if show.started else "确认", who), Button(NO, "返回", who)],
        lambda: AIShow.shows.get(group) is show and not show.moving and len(show.ai.scoreboard) == turn)

@play.handle_sub_command('yahtzee', 'aishow', parameterless=[Depends(requireNoDM)])
async def yahtzee_aishow(event: Event, interval: CommandOption[float | None], group: Group=Depends(getGroup), user: User=Depends(getUser)):
    await play.send_response(begin_show(event, group, user, 4 if interval is None else interval))
qq_aishow = qq_command('play.yahtzee.aishow', args='[操作间隔秒数]', des='快艇骰子AI表演，仅限管理员使用',
    doc='快艇骰子AI表演，仅限管理员使用。操作间隔可加在指令后，默认为4秒。')
@qq_aishow.handle([Depends(requireNoDM)])
async def qq_yahtzee_aishow(bot: Bot, event: Event, message: Message=CommandArg(), group: Group=Depends(getGroup), user: User=Depends(getUser)):
    try:
        interval = float(message.extract_plain_text().strip() or 4)
    except ValueError:
        interval = 4
    old = AIShow.shows.get(group)
    text = begin_show(event, group, user, interval)
    if AIShow.shows.get(group) is not old:
        await send_show(bot, group, qq_aishow.send, text)
    else:
        await qq_aishow.send(text)

@matcher_message.handle()
async def yahtzee_aishow_process(bot: Bot, matcher: Matcher, message: Message=EventMessage(),
        group: Group=Depends(getGroup), user: User=Depends(getUser)):
    show = AIShow.shows.get(group)
    if show is None or show.moving or user != show.user:
        return
    command = message.extract_plain_text().strip()
    if not show.started and command != "确认" or command == "返回":
        AIShow.shows.pop(group)
        await matcher.send("已退出。")
        return
    if show.started and command != "继续":
        return
    show.started = show.moving = True
    ai = show.ai
    last = len(ai.scoreboard) == 11
    try:
        await ai.turn(matcher, show.interval, last)
    except Exception:
        AIShow.shows.pop(group)
        raise
    show.moving = False
    if last:
        AIShow.shows.pop(group)
        await matcher.send("最终得分：\n" + ai.str_scoreboard)
    else:
        await send_show(bot, group, matcher.send, "请输入“继续”继续。")
