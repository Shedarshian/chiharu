"""和牌判定与算分。"""
from collections import Counter
from itertools import combinations_with_replacement, product
from math import comb
from dataclasses import dataclass
from .expr import Env, Vec
from .rule import parse_tiles
from .solve import Solver

@dataclass(frozen=True)
class Meld:
    type: str
    tiles: tuple           # 牌种
    open: bool = True
    src: int = -1          # 从谁那里来
    via: str = ''          # 由哪个行动得到：碰、大明杠、加杠、暗杠……
    claimed: object = None # 鸣的那张
    path: tuple = ()       # 一路由哪些行动得到，例如 ('碰', '加杠')；大明杠是 ('大明杠',)

def nonzero(v): return any(v.values()) if isinstance(v, Vec) else bool(v)

class Block:
    __slots__ = ('kind', 'tiles', 'open', 'fulu', 'win', 'wilds', 'suit', 'rank', 'via', 'src', 'path')
    def __init__(self, kind, tiles, open=False, fulu=False, win=False, wilds=0, via='', src=-1, path=()):
        self.via, self.src, self.path = via, src, path
        self.kind, self.tiles, self.open, self.fulu, self.win, self.wilds = kind, tiles, open, fulu, win, wilds
        ss = {t.suit for t in tiles if t}
        self.suit = ss.pop() if len(ss) == 1 else None
        self.rank = tiles[0].rank if tiles and tiles[0] else None
    @property
    def size(self): return len(self.tiles)
    def __repr__(self): return f'{self.kind}{"明" if self.open else ""}({"".join(map(str, self.tiles))})'

# 依赖拆法的变量；番种里没有直接或间接用到它们，就只需要算一次
PER_SPLIT = {'blocks', 'of', 'winblock'}

@dataclass
class Result:
    total: object
    yaku: list
    blocks: list
    shape: str
    count: int = 0
    valid: bool = True
    env: object = None

class Scorer:
    def __init__(self, rule, limit=20000):
        self.rule, self.limit = rule, limit
        self.solvers = {k: Solver(rule, s) for k, s in rule.shapes.items() if not s.special}
        self.specials = {k: s for k, s in rule.shapes.items() if s.special}
        self.dep = {}
        self.tile_level = [y for y in rule.yaku if not self.uses_split(y.value.names | y.cond.names)]
        self.split_level = [y for y in rule.yaku if y not in self.tile_level]
    def uses_split(self, names, stack=()):
        for n in names:
            if n in PER_SPLIT: return True
            if n in stack: continue
            if n not in self.dep:
                e = self.rule.lets.get(n) or (self.rule.defs.get(n) or (0, None))[1]
                self.dep[n] = bool(e) and self.uses_split(e.names, (*stack, n))
            if self.dep[n]: return True
        return False
    def tiles(self, s): return parse_tiles(self.rule, s)

    def _counts(self, hand, wild=None):
        c = Counter(k.idx for k in hand)
        w = sum(c.pop(i, 0) for i in (self.rule.wild if wild is None else wild))
        return c, w
    def forms(self, hand, wild):
        """范围有限的百搭逐一换成它能代替的牌，给出每种换法：(范围不限的百搭, 换过的手牌, [(百搭, 当作什么)])。
        一张牌总可以当作自己。这类百搭很多、范围又很大时换法会很多，超过上限就报错。"""
        lim = {x[0]: tuple(sorted({x[0], *x[1]})) for x in wild if isinstance(x, tuple)}
        full = frozenset(x for x in wild if not isinstance(x, tuple)); n = Counter(k for k in hand if k.idx in lim)
        if not n: yield full, list(hand), []; return
        total = 1
        for k, c in n.items(): total *= comb(len(lim[k.idx]) + c - 1, c)
        if total > self.limit: raise OverflowError(f'百搭的换法有 {total} 种，超过上限 {self.limit}')
        rest = [k for k in hand if k.idx not in lim]
        for pick in product(*(combinations_with_replacement(lim[k.idx], c) for k, c in n.items())):
            subs = [(k, self.rule.kinds[i]) for k, c in zip(n, pick) for i in c]
            yield full, rest + [v for _, v in subs], subs
    def ways(self, hand, melds=(), wild=None):
        """能否和：{和牌型: 拆法数}，只看牌型，空的就是不能和。wild 是这一刻的百搭，元素是牌种下标或 (下标, 能代替的下标)，
        缺省用规则里固定的。有范围有限的百搭时，只给出第一种能和的换法。"""
        return next((o for full, h, _ in self.forms(hand, self.rule.wild if wild is None else wild) if (o := self._ways(h, melds, full))), {})
    def _ways(self, hand, melds, wild):
        c, w = self._counts(hand, wild); f = [m.type for m in melds]; opened = any(m.open for m in melds)
        out = {n: k for n, s in self.solvers.items() if not (s.shape.closed and opened) and (k := s.count(c, w, f))}
        for n, s in self.specials.items():
            fn, args, instant = s.special
            if not instant and not w and not (s.closed and opened) and (k := len(fn(self.rule, hand, melds, *args))): out[n] = k
        return out
    def waits(self, hand, melds=(), wild=None, kinds=None):
        """听哪些牌。kinds 限定为这一局真正存在的牌种。"""
        return [k for k in (self.rule.kinds if kinds is None else kinds) if self.ways([*hand, k], melds, wild)]

    def score(self, hand, melds=(), win=None, tsumo=True, wild=None, lazy=None, **ctx):
        """hand 含和的那张；win 缺省为最后一张。返回最高的 Result 或 None。"""
        win = win or hand[-1]; best = None; wild = self.rule.wild if wild is None else wild
        names = [self.rule.kinds[x[0] if isinstance(x, tuple) else x] for x in wild]
        for full, h, subs in self.forms(hand, wild):
            for w in {v for k, v in subs if k == win} or {win}:      # 和的那张本身是百搭时，用它当作的牌
                r = self._score(h, melds, w, tsumo, full, lazy, subs, dict(ctx, wildkinds=names))
                if r and (best is None or r.total > best.total): best = r
        return best
    def _score(self, hand, melds, win, tsumo, wild, lazy, subs, ctx):
        best = None; rule = self.rule
        c, w = self._counts(hand, wild); f = [m.type for m in melds]
        fblocks = [Block(m.type, tuple(sorted(m.tiles)), m.open, True, via=m.via, src=m.src, path=m.path) for m in melds]
        rest = list(hand); rest.remove(win); opened = any(m.open for m in melds)
        todo = [(n, sv.shape, sv, sv.count(c, w, f)) for n, sv in self.solvers.items()]
        for n, s in self.specials.items():
            fn, args, instant = s.special
            if not w and (not instant or ctx.get('first')):
                got = fn(rule, hand, melds, *args); todo.append((n, s, got, len(got)))
        for name, shape, sv, n in todo:
            if shape.closed and opened: continue
            if not n: continue
            if n > self.limit: raise OverflowError(f'拆法有 {n} 种，超过上限 {self.limit}')
            base = dict(hand=sorted(hand), rest=sorted(rest), win=win, tsumo=tsumo, melds=fblocks, shape=name,
                        closed=not any(m.open for m in melds), wilds=w + sum(k != v for k, v in subs), subs=subs)
            base.update(ctx)
            fixed = None
            for dec in (sv.decompose(c, w, f) if isinstance(sv, Solver) else sv):
                bl = [(t, tuple(rule.kinds[i] if i is not None else None for i in ks), nw) for t, ks, nw in dec]
                spots = {}
                for i, (t, ks, nw) in enumerate(bl):
                    if (win in ks if win.idx not in wild else nw): spots.setdefault((t, ks, nw), i)
                for i in spots.values():
                    blocks = [Block(t, ks, j == i and not tsumo, False, j == i, nw) for j, (t, ks, nw) in enumerate(bl)]
                    allb = blocks + fblocks
                    tiles = [k for b in allb for k in b.tiles if k]
                    if fixed is None or w:
                        lazy = {'ready': lambda: self.waits(rest, melds, wild), **(lazy or {})}      # 和之前听哪些牌
                        env0 = Env(rule, lazy, **base, tiles=tiles, suits={k.suit for k in tiles})
                        fixed = self._eval(self.tile_level, env0)
                    env = Env(rule, lazy, **base, tiles=tiles, suits={k.suit for k in tiles}, blocks=allb, winblock=blocks[i],
                              of=lambda *ts, _b=allb: [b for b in _b if b.kind in ts])
                    got = self._pick(fixed + self._eval(self.split_level, env))
                    total = self._total(env, got)
                    if best is None or total > best.total:
                        best = Result(total, got, allb, name, n, bool(env.get('valid', True)), env)
        return best
    def _eval(self, ys, env):
        return [(y, v) for y in ys if y.cond(env) and nonzero(v := y.value(env))]
    def _pick(self, got):
        key = lambda v: tuple(sorted(v.items())) if isinstance(v, Vec) else v
        best = {}
        for y, v in got:                            # 同一族只取最高一级
            o = best.get(y.group)
            if o is None or (sum(v.values()) if isinstance(v, Vec) else v) > (sum(o[1].values()) if isinstance(o[1], Vec) else o[1]):
                best[y.group] = (y, v)
        size = lambda v: sum(v.values()) if isinstance(v, Vec) else v
        got = list(best.values()); drop = set()
        for y, _ in sorted(got, key=lambda x: -size(x[1])):       # 从大到小；自己已经不计的番种，不再排除别的
            if y.name in drop: continue
            if y.no_all: drop |= {z.name for z, _ in got if z is not y and z.name not in y.no_except and z.group not in y.no_except}
            drop |= {z.name for z, _ in got if z.name in y.no or z.group in y.no}
        got = [(y, v) for y, v in got if y.name not in drop]
        if any(not y.bonus and not y.fallback for y, _ in got): got = [(y, v) for y, v in got if not y.fallback]
        got = [(y.name, v) for y, v in got]
        for u in self.rule.exclusive:               # 例如有役满时只计役满
            if any(isinstance(v, Vec) and v.get(u) for _, v in got): return [(n, v) for n, v in got if isinstance(v, Vec) and v.get(u)]
        return got
    def _total(self, env, got):
        env['got'] = [n for n, _ in got]; vals = env['values'] = [v for _, v in got]
        size = lambda v: sum(v.values()) if isinstance(v, Vec) else v
        env['top'] = lambda n, xs=None, _v=vals: sorted(_v if xs is None else xs, key=size, reverse=True)[:n]
        bonus = {y.name for y in self.rule.yaku if y.bonus}
        for u in self.rule.units: env['附加' + u] = sum(v.get(u, 0) for n, v in got if n in bonus and isinstance(v, Vec))
        for u in self.rule.units: env[u] = sum(v.get(u, 0) for _, v in got if isinstance(v, Vec)); env['各' + u] = [v[u] for _, v in got if isinstance(v, Vec) and u in v]
        for k, e in self.rule.score.items(): env[k] = e(env)
        return env['total']
