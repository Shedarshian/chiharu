"""快艇骰子 AI 的策略：每一步都取期望总分最高的走法。

assets/yahtzee_ai.npz 里是单人玩时各局面的期望剩余得分，由本文件算出（在 chiharu3 目录下运行，约一分钟）：
    .venv\\Scripts\\python -m plugins.helper.yahtzee_ai
改了计分规则之后需要重新生成。局面用两个数表示：
    used: 已经计过分的项，第 i 位对应 Player.Name 里的第 i+1 项
    upper: 一到六这六项目前的总分，超过63按63算
"""
import itertools
from collections import Counter
from functools import cache
from math import factorial, prod
from os import path
import numpy

FILE = path.join(path.dirname(path.dirname(path.abspath(__file__))), "assets", "yahtzee_ai.npz")
CATEGORIES = 12
FULL_UPPER = 63
UPPER_BONUS = 35

def score(dice: tuple[int, ...], category: int) -> int:
    "category 从0开始，与 yahtzee.Player.temp_scoreboard 的规则相同"
    counts, faces = sorted(Counter(dice).values()), set(dice)
    if category < 6:
        return dice.count(category + 1) * (category + 1)
    match category:
        case 6: # 全选
            return sum(dice)
        case 7: # 四骰同花
            return sum(dice) if counts in ([1, 4], [5]) else 0
        case 8: # 葫芦
            return sum(dice) if counts in ([2, 3], [5]) else 0
        case 9: # 小顺
            return 15 if any(faces >= set(range(i, i + 4)) for i in (1, 2, 3)) else 0
        case 10: # 大顺
            return 30 if any(faces == set(range(i, i + 5)) for i in (1, 2)) else 0
        case _: # 快艇
            return 50 if counts == [5] else 0

class Tables:
    "掷骰的概率，与局面无关"
    def __init__(self):
        faces = range(1, 7)
        self.rolls = list(itertools.combinations_with_replacement(faces, 5))
        self.roll_index = {r: i for i, r in enumerate(self.rolls)}
        self.keeps = [k for n in range(6) for k in itertools.combinations_with_replacement(faces, n)]
        keep_index = {k: i for i, k in enumerate(self.keeps)}
        # chance[k, r]: 留下 keeps[k]、重扔其余骰子后得到 rolls[r] 的概率
        self.chance = numpy.zeros((len(self.keeps), len(self.rolls)))
        for i, keep in enumerate(self.keeps):
            n = 5 - len(keep)
            for new in itertools.combinations_with_replacement(faces, n):
                ways = factorial(n) // prod(map(factorial, Counter(new).values()))
                self.chance[i, self.roll_index[tuple(sorted(keep + new))]] += ways / 6 ** n
        # kept[r, m]: rolls[r] 中只留下 m 的二进制里为1的那几个骰子，对应 keeps 的下标
        self.kept = numpy.array([[keep_index[tuple(d for i, d in enumerate(r) if m >> i & 1)]
                                  for m in range(32)] for r in self.rolls])
        self.scores = numpy.array([[score(r, c) for r in self.rolls] for c in range(CATEGORIES)])

tables = cache(Tables)

@cache
def load() -> numpy.ndarray:
    with numpy.load(FILE) as f:
        return f["value"]

def _score_values(value: numpy.ndarray, used: int, upper) -> dict[int, numpy.ndarray]:
    """各个还没计分的项，在每种骰子下计分后的期望总得分。upper 是一个数或一维数组。"""
    ret = {}
    for c in range(CATEGORIES):
        if used >> c & 1:
            continue
        now = tables().scores[c].reshape((-1,) + (1,) * numpy.ndim(upper))
        after = numpy.minimum(upper + now, FULL_UPPER) if c < 6 else upper + now * 0
        ret[c] = now + value[used | 1 << c][after]
    return ret

def best_move(used: int, upper: int, dice: list[int], rolls_left: int) -> tuple[int | None, list[int]]:
    """返回 (计分项, 要重扔的骰子)，两者只有一个有效，重扔时计分项为 None。"""
    t, i = tables(), tables().roll_index[tuple(sorted(dice))]
    choices = _score_values(load(), used, min(upper, FULL_UPPER))
    category = max(choices, key=lambda c: choices[c][i])
    if rolls_left == 0:
        return category, []
    expect = numpy.max(list(choices.values()), axis=0)
    for _ in range(rolls_left - 1):
        expect = (t.chance @ expect)[t.kept].max(axis=1)
    keep = (t.chance @ expect)[t.kept[i]]
    mask = int(keep.argmax())
    # 全部留下和现在就计分是一回事，相等时直接计分
    if keep[mask] <= keep[31] + 1e-9:
        return category, []
    return None, [d for j, d in enumerate(t.rolls[i]) if not mask >> j & 1]

def generate() -> numpy.ndarray:
    t = tables()
    upper = numpy.arange(FULL_UPPER + 1)
    value = numpy.zeros((1 << CATEGORIES, FULL_UPPER + 1))
    value[-1, FULL_UPPER] = UPPER_BONUS
    for used in reversed(range((1 << CATEGORIES) - 1)): # 计过分的项更多的局面，编号总是更大
        expect = numpy.max(list(_score_values(value, used, upper).values()), axis=0)
        for _ in range(2):
            expect = (t.chance @ expect)[t.kept].max(axis=1)
        value[used] = t.chance[0] @ expect
    return value

if __name__ == "__main__":
    result = generate()
    numpy.savez_compressed(FILE, value=result.astype(numpy.float32))
    print("单人期望总分", result[0, 0])
