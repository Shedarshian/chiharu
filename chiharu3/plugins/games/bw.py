import random
import itertools
from dataclasses import field
from pydantic import ConfigDict
from pydantic.dataclasses import dataclass
from nonebot.adapters import Bot, Message
from nonebot.matcher import Matcher
from nonebot.params import Depends, EventMessage
from ..game import GameSameGroup, GameData, DeleteFunc
from ..helper.helper import getGroup, getUser, Group, User
from ..helper.platform import mention, send_to
from .xiangqi import ChessError, ChessWin

class ChessCantMove(ChessError):
    pass

class BwBoard:
    def __init__(self):
        height_half = 4
        self.height = height_half * 2
        self.board = list(map(lambda x: list(map(lambda y: 0, range(height_half * 2))), range(height_half * 2)))
        self.board[height_half - 1][height_half - 1] = 2
        self.board[height_half - 1][height_half] = 1
        self.board[height_half][height_half] = 2
        self.board[height_half][height_half - 1] = 1
    def __str__(self):
        row = 'ＡＢＣＤＥＦＧＨＩＪ'
        f = lambda x, i, j: '●○'[x - 1] if x != 0 else '┌┬┐├┼┤└┴┘'[(1 - int(j == 0) + int(j == self.height - 1)) + \
                3 * (1 - int(i == 0) + int(i == self.height - 1))]
        s = '\n'.join(itertools.starmap(lambda i, a, b: a + ''.join( \
                itertools.starmap(lambda j, y: f(y, i, j), enumerate(b))), \
                zip(itertools.count(0), row, self.board)))
        return '┏１２３４５６７８\n' + s
    def process(self, i, j, isBlack: bool):
        if self.board[i][j] != 0:
            raise ChessError('此处已有棋子')
        todo_all = [(i, j)]
        black_need = 2 - int(isBlack) # 己方
        for (di, dj) in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
            i2, j2 = i + di, j + dj
            todo = []
            while 0 <= i2 <= self.height - 1 and 0 <= j2 <= self.height - 1:
                if self.board[i2][j2] == 0:
                    break
                if self.board[i2][j2] != black_need:
                    todo.append((i2, j2))
                else:
                    todo_all.extend(todo)
                    break
                i2 += di
                j2 += dj
        if len(todo_all) == 1:
            raise ChessError('行棋必须吃掉对方的子')
        for i2, j2 in todo_all:
            self.board[i2][j2] = black_need
        white_need = 3 - black_need # 对方
        safe = [False, False]
        for i, x in enumerate(self.board):
            for j, y in enumerate(x):
                if y == white_need:
                    for (di, dj) in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
                        i2, j2 = i + di, j + dj
                        todo = []
                        while 0 <= i2 <= self.height - 1 and 0 <= j2 <= self.height - 1:
                            if self.board[i2][j2] == 0:
                                if len(todo) >= 1:
                                    safe[1] = True
                                break
                            if self.board[i2][j2] == black_need:
                                todo.append((i2, j2))
                            else:
                                break
                            i2 += di
                            j2 += dj
                elif y == black_need:
                    for (di, dj) in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
                        i2, j2 = i + di, j + dj
                        todo = []
                        while 0 <= i2 <= self.height - 1 and 0 <= j2 <= self.height - 1:
                            if self.board[i2][j2] == 0:
                                if len(todo) >= 1:
                                    safe[0] = True
                                break
                            if self.board[i2][j2] == white_need:
                                todo.append((i2, j2))
                            else:
                                break
                            i2 += di
                            j2 += dj
                if safe == [True, True]:
                    return
        #unsafe!
        if safe == [False, False]:
            num = [0, 0, 0]
            for x in self.board:
                for y in x:
                    num[y] += 1
            if num[1] > num[2]:
                raise ChessWin("黑方胜出")
            elif num[1] < num[2]:
                raise ChessWin("白方胜出")
            else:
                raise ChessWin("平局！")
        if not safe[1]:
            raise ChessCantMove("黑白"[int(isBlack)] + "方无法移动，" + "白黑"[int(isBlack)] + "方继续移动")

@dataclass(config=ConfigDict(arbitrary_types_allowed=True))
class BwGameData(GameData):
    black_id: int = field(default_factory=lambda: random.randint(0, 1))
    board: BwBoard | None = None
    nowBlack: bool = True
    @property
    def black(self):
        return self.players[self.black_id]

bw = GameSameGroup('bw', "黑白棋", (2, 2), BwGameData)

@bw.start()
async def chess_begin_complete(bot: Bot, data: BwGameData=bw.data, group: Group=Depends(getGroup)):
    data.board = BwBoard()
    await send_to(bot, group, mention(data.black) + "执黑，请先走，输入坐标如C4落子")
    await send_to(bot, group, str(data.board))

str_all = 'ABCDEFGHabcdefgh12345678'
@bw.process()
async def chess_process(matcher: Matcher,
                        data: BwGameData=bw.data,
                        delete_func: DeleteFunc=bw.delete_func,
                        message: Message=EventMessage(),
                        user: User=Depends(getUser)):
    if data.board is None or user not in data.players:
        return
    command = message.extract_plain_text().strip()
    if command in {"认输", "认负", "我认输", "我认负"}:
        await matcher.send(('黑' if data.black != user else '白') + '方胜出')
        await delete_func()
        return
    if len(command) != 2:
        return
    c1, c2 = sorted((str_all.find(c) for c in command), reverse=True)
    if c1 < 16 or not 0 <= c2 < 16:
        return
    if (data.black == user) != data.nowBlack:
        await matcher.send('现在应该' + ('黑' if data.nowBlack else '白') + '方走')
        return
    try:
        data.board.process(c2 % 8, c1 % 8, data.nowBlack)
        data.nowBlack = not data.nowBlack
        await matcher.send(str(data.board))
    except ChessCantMove as e: # 对方无子可下，继续由己方走
        await matcher.send(str(data.board))
        await matcher.send(e.args[0])
    except ChessWin as e:
        await matcher.send(str(data.board))
        await matcher.send(e.args[0])
        await delete_func()
    except ChessError as e:
        await matcher.send(e.args[0])
