"""通用拆牌：给定牌种计数和和牌型，判断能否和、有多少种拆法、逐个列出拆法。
不假设每种 4 张、不假设 3n+2、不假设数字 1..9。"""
from collections import Counter, defaultdict
from functools import lru_cache

class Solver:
    def __init__(self, rule, shape):
        self.rule, self.shape = rule, shape
        self.terms = shape.terms
        self.opts = []                               # (项, 面子名, 牌元组, 计数)
        for ti, (types, lo, hi) in enumerate(self.terms):
            for tp in types:
                b = rule.blocks[tp]
                if not b.fulu:
                    self.opts += [(ti, tp, inst, tuple(sorted(Counter(inst).items()))) for inst in b.insts]
        n = len(rule.kinds)
        # 能共用一个面子的牌连成一桶
        par = list(range(n))
        def find(x):
            while par[x] != x: par[x] = par[par[x]]; x = par[x]
            return x
        for o in self.opts:
            for i in o[2]: par[find(i)] = find(o[2][0])
        self.comp = [find(i) for i in range(n)]
        self.members = defaultdict(list)
        for i in range(n): self.members[self.comp[i]].append(i)
        self.pos = {i: j for m in self.members.values() for j, i in enumerate(m)}
        self.low, self.has = defaultdict(list), defaultdict(list)
        for oi, o in enumerate(self.opts):
            self.low[o[2][0]].append(oi)
            for i, _ in o[3]: self.has[i].append(oi)
        self.cap = [hi if hi is not None else lo for _, lo, hi in self.terms]
        self.zero = (0,) * len(self.terms)
        self.ways = lru_cache(None)(self._ways)

    def bump(self, use, ti):
        """某一项多用一个；没有上限的项只记到下限为止。超过上限返回 None。"""
        lo, hi = self.terms[ti][1:]
        if use[ti] >= self.cap[ti]:
            return use if hi is None else None
        return use[:ti] + (use[ti] + 1,) + use[ti + 1:]

    def moves(self, c, cnt, last, w):
        """先处理剩下的最小的牌 t，返回 (面子编号, 新计数, 用掉的百搭, 各位置真牌数)。"""
        mem = self.members[c]
        j = next((j for j, x in enumerate(cnt) if x), None)
        if j is None: return
        t = mem[j]
        for oi in (self.has if w else self.low)[t]:
            if last is not None and last[0] == t and oi < last[1]: continue
            if self.shape.distinct and last is not None and last == (t, oi): continue
            res = [(cnt, 0, ())]
            for i, need in self.opts[oi][3]:
                p = self.pos[i]; new = []
                for cc, used, real in res:
                    for take in range(min(cc[p], need), (1 if i == t else 0) - 1, -1):
                        u = used + need - take
                        if u > w: break
                        new.append((cc[:p] + (cc[p] - take,) + cc[p + 1:], u, real + (take,)))
                res = new
            for cc, u, real in res: yield (t, oi), cc, u, real

    def _ways(self, c, cnt, last, w):
        """{(用量, 用掉的百搭): 拆法数}"""
        if not any(cnt): return {(self.zero, 0): 1}
        out = defaultdict(int)
        for lt, cc, u, _ in self.moves(c, cnt, last, w):
            ti = self.opts[lt[1]][0]
            for (use, uw), k in self.ways(c, cc, lt if cc[self.pos[lt[0]]] else None, w - u).items():
                b = self.bump(use, ti)
                if b is not None: out[b, uw + u] += k
        return dict(out)

    def split(self, counts):
        for i, k in counts.items():
            if k and i not in self.has: return None
        by = defaultdict(lambda: None)
        for c, mem in self.members.items():
            t = tuple(counts.get(i, 0) for i in mem)
            if any(t): by[c] = t
        return by

    def start(self, fulu):
        """副露占用的项；同一面子名可以落在不同的项里。"""
        states = {self.zero}
        for tp in fulu:
            states = {b for s in states for ti, (types, _, _) in enumerate(self.terms) if tp in types
                      if (b := self.bump(s, ti)) is not None}
        return states

    def add(self, a, b):
        out = []
        for x, y, (_, lo, hi) in zip(a, b, self.terms):
            z = x + y
            if hi is None: z = min(z, lo)
            elif z > hi: return None
            out.append(z)
        return tuple(out)

    def full(self, use):
        return all(u >= lo for u, (_, lo, _) in zip(use, self.terms))

    def fill(self, use, w):
        """剩下 w 张百搭自成面子的方法（只枚举到面子名）。"""
        if w == 0: return [()] if self.full(use) else []
        seen, out = set(), []
        def go(use, w, frm, acc):
            if w == 0:
                if self.full(use): out.append(acc)
                return
            for k in range(frm, len(self.kinds_of_block)):
                ti, tp, size = self.kinds_of_block[k]
                if size <= w and (b := self.bump(use, ti)) is not None: go(b, w - size, k, acc + (k,))
        go(use, w, 0, ()); return out
    @property
    def kinds_of_block(self):
        if not hasattr(self, '_kb'):
            self._kb = sorted({(o[0], o[1], len(o[2])) for o in self.opts})
        return self._kb

    def count(self, counts, wild=0, fulu=()):
        """拆法总数（多项式时间，不列举）。"""
        by = self.split(counts)
        if by is None: return 0
        acc = defaultdict(int)
        for s in self.start(fulu): acc[s, 0] = 1
        for c, t in by.items():
            new = defaultdict(int)
            w = self.ways(c, t, None, wild)
            for (u1, w1), a in acc.items():
                for (u2, w2), b in w.items():
                    if w1 + w2 <= wild and (u := self.add(u1, u2)) is not None: new[u, w1 + w2] += a * b
            acc = new
            if not acc: return 0
        return sum(k * len(self.fill(u, wild - w)) for (u, w), k in acc.items())

    def _list(self, c, cnt, last, w):
        if not any(cnt): yield self.zero, 0, (); return
        for lt, cc, u, real in self.moves(c, cnt, last, w):
            nl = lt if cc[self.pos[lt[0]]] else None
            if not self.ways(c, cc, nl, w - u): continue
            for use, uw, rest in self._list(c, cc, nl, w - u):
                b = self.bump(use, self.opts[lt[1]][0])
                if b is not None: yield b, uw + u, ((lt[1], real),) + rest

    def decompose(self, counts, wild=0, fulu=()):
        """逐个给出拆法：[(面子名, 牌元组, 每张是否百搭)]"""
        if not self.count(counts, wild, fulu): return
        by = list(self.split(counts).items())
        def go(i, use, w, acc):
            if i == len(by):
                for f in self.fill(use, wild - w):
                    yield acc + tuple((self.kinds_of_block[k][1], (None,) * self.kinds_of_block[k][2], self.kinds_of_block[k][2]) for k in f)
                return
            c, t = by[i]
            for u, uw, bl in self._list(c, t, None, wild - w):
                if (nu := self.add(use, u)) is not None:
                    yield from go(i + 1, nu, w + uw, acc + tuple(
                        (self.opts[oi][1], self.opts[oi][2], len(self.opts[oi][2]) - sum(real)) for oi, real in bl))
        seen = set()
        for s in self.start(fulu):
            if s in seen: continue
            seen.add(s)
            yield from go(0, s, 0, ())
