"""日麻的向听数，给电脑玩家用。只支持每种 4 张的 34 种牌、四组加一对的牌型，以及七对和国士。

手牌写成 34 个数：0-8 万、9-17 筒、18-26 索、27-33 东南西北白发中。听牌是 0，和了是 -1。
不管要的牌是不是已经全在自己手里，例如 1111m 等 1m 也算听牌，要另外看还有没有进张。
mode 限制能用哪些面子：run 什么都可以，pon 只有刻子和对子（对对和），yao 每组都带幺九（带幺）。
"""
from functools import lru_cache

HONOR = 27
YAO = (0, 8, 9, 17, 18, 26, *range(27, 34))
MOST = 5                          # 孤张多于这么多时没有区别
RUNS = {'run': [(i, i + 1, i + 2) for i in range(7)], 'pon': [], 'yao': [(0, 1, 2), (6, 7, 8)]}
PAIRS = {m: sorted({p for r in RUNS[m] for p in ((r[0], r[1]), (r[0], r[2]), (r[1], r[2]))}) for m in RUNS}

@lru_cache(200000)
def ways(count, mode):
    """一门花色的拆法：{(面子, 搭子, 孤张, 头)}，头是 0 没有、1 只有一张、2 有一对。去掉处处不如别人的。字牌用 pon。"""
    out, seen = set(), set()
    same = lambda i: mode != 'yao' or i in (0, 8)              # 这种牌能不能组成刻子、对子
    seed = lambda i: same(i) or any(i in r for r in RUNS[mode])
    def go(c, i, m, t, s, h):
        while i < len(c) and not c[i]: i += 1
        if i == len(c): out.add((m, t, s, h)); return
        if (c, i, m, t, s, h) in seen: return
        seen.add((c, i, m, t, s, h))
        def take(tiles, *state):
            d = list(c)
            for j in tiles: d[j] -= 1
            go(tuple(d), i, *state)
        if same(i):
            if c[i] >= 3: take((i,) * 3, m + 1, t, s, h)
            if c[i] >= 2:
                take((i,) * 2, m, t + 1, s, h)
                if not h: take((i,) * 2, m, t, s, 2)
            if not h: take((i,), m, t, s, 1)
        for r in RUNS[mode]:
            if r[0] == i and c[r[1]] and c[r[2]]: take(r, m + 1, t, s, h)
        for p in PAIRS[mode]:
            if p[0] == i and c[p[1]]: take(p, m, t + 1, s, h)
        take((i,), m, t, min(MOST, s + seed(i)), h)
    go(count, 0, 0, 0, 0, 0)
    return frozenset(x for x in out if not any(y != x and all(a >= b for a, b in zip(y, x)) for y in out))

@lru_cache(200000)
def merge(a, b):
    out = {(m + x, t + y, min(MOST, s + z), max(h, k)) for m, t, s, h in a for x, y, z, k in b if m + x < 5}
    return frozenset(x for x in out if not any(y != x and all(p >= q for p, q in zip(y, x)) for y in out))

def standard(c, melds, mode='run'):
    """四组加一对的向听数。melds 是已经有的面子数，不在 c 里。"""
    c = tuple(c)
    a = merge(merge(ways(c[:9], mode), ways(c[9:18], mode)), merge(ways(c[18:27], mode), ways(c[27:], 'pon')))
    best = 99
    for m, t, s, h in a:
        need = 4 - melds - m
        if need < 0: continue
        use = min(t, need)
        best = min(best, 3 * need - 2 * use - min(s, need - use) + 2 - h - 1)                 # 剩下的面子从孤张开始，没有孤张就要多一张
    return best
def pairs(c): return sum(x >= 2 for x in c)
def seven_pairs(c): return 6 - pairs(c) + max(0, 7 - sum(x > 0 for x in c))
def orphans(c): return sum(c[i] > 0 for i in YAO)
def thirteen(c): return 13 - orphans(c) - any(c[i] > 1 for i in YAO)
