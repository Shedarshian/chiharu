"""牌局引擎：窗口 + 行动 + 效果。只产出询问、接收回答，与 Discord / QQ 无关。"""
import random, itertools, ast
from collections import Counter
from dataclasses import dataclass, field, replace
from .expr import Env, ExprError
from .rule import Kind
from .score import Scorer, Meld
from . import lib

@dataclass
class Tile:
    id: int
    kind: object
    marks: frozenset = frozenset()
    shown: frozenset = frozenset()    # 在手里时，除了自己还有哪些座位看得见
    def __repr__(self): return repr(self.kind) + ''.join(self.marks)

@dataclass
class RealMeld:
    type: str
    tiles: list
    open: bool
    src: int                      # 最初从谁那里鸣来，自己的是 -1
    via: str                      # 现在这组副露由哪个行动得到
    claimed: object = None        # 鸣的那张
    history: list = field(default_factory=list)   # [(行动名, 来自谁, 第几手)]
    added: list = field(default_factory=list)     # 后来加上去的牌，按先后：加杠的第四张、五杠的第五张……
    @property
    def path(self): return tuple(h[0] for h in self.history)

@dataclass
class Cast:
    """牌河里的一次出牌。被鸣走、被和走的也保留，taken 是拿走它的座位。"""
    tile: Tile
    drawn: bool                   # 是不是摸切
    action: str                   # 由哪个行动打出：打、立直……
    declare: bool                 # 是不是宣言牌：这个行动同时立下别人看得见的状态，例如立直
    turn: int                     # 全场第几手
    taken: int | None = None
    @property
    def kind(self): return self.tile.kind

class Player:
    def __init__(self, seat):
        self.seat, self.score, self.left = seat, 0, False
        self.hand, self.melds, self.river, self.flags, self.vars = [], [], [], {}, {}
        self.casts = []               # 全部出牌的记录 [Cast]
        self.side = []                # 亮在一边的牌，例如花牌
        self.discarded = []           # 打过的牌种，被鸣走也算
        self.drawn = None
        self.called = None            # 本巡刚鸣的副露，打出牌后清空（食替用）
    @property
    def kinds(self): return [t.kind for t in self.hand]
    @property
    def shown(self): return [t.kind for t in self.hand if t.shown]
    @property
    def smelds(self): return [Meld(m.type, tuple(t.kind for t in m.tiles), m.open, m.src, m.via, m.claimed and m.claimed.kind, m.path) for m in self.melds]
    @property
    def closed(self): return not any(m.open for m in self.melds)

@dataclass
class Option:
    action: object
    choice: object = None         # Tile 列表 / (实例, Tile 列表) / (副露序号, 目标面子, Tile)
    claimed: object = None
    drawn: bool = False           # 打的就是刚摸的那张（摸切）
    def __repr__(self): return f'{self.action.name}{self.choice or ""}'

@dataclass
class Ask:
    window: str
    src: int
    tiles: list
    options: dict                 # {座位: [Option]}，每个人只能看到自己的；响应窗口里可以回答 None 表示过

class Round:
    def __init__(self, rule, seed=None, scorer=None, dealer=0, scores=None, **vars):
        self.rule, self.rng = rule, random.Random(seed)
        self.scorer = scorer or Scorer(rule)
        self.vars = {'honba': 0, 'hand_no': 0, 'passed': 0, 'round_wind': 0, **vars}
        self.log, self.ledger, self.answers = [], [], []
        self.events = []              # 给界面看的公开事件：('act', 座位, Option, 来自谁)、('补花', 座位, 牌种)、('win', 座位, 来自谁, Result)
        self.begin = dict(seed=seed, dealer=dealer, scores=scores and list(scores), vars=dict(vars))
        self.dealer, self.players, self.wall, self.dead, self.dora = dealer, [], [], [], []
        self.pot, self.revealed, self.turns = 0, 0, 0
        self.over, self.next, self.wins, self.cur, self.src_flags = None, None, [], 'turn', set()
        self.copies = {k: k.copies for k in rule.kinds}
        self.n = rule.setup['players'](Env(rule, dealer=dealer, **self.vars))
        self.players = [Player(i) for i in range(self.n)]
        for p, s in zip(self.players, scores or [0] * self.n): p.score = s
        self.kinds = self.possible()
        for _ in range(100):                      # 张数随机时可能不够发牌，那就重新抽
            self.build()
            need = self.setup('dead', 0) + self.setup('dora', 0) + sum(self.setup('deal', 13, seat=p.seat) for p in self.players)
            if len(self.wall) > need: break
        else: raise ValueError(f'规则「{rule.name}」的牌不够发：需要多于 {need} 张，只有 {len(self.wall)} 张')
        for _ in range(self.setup('dead', 0)): self.dead.append(self.wall.pop())
        for _ in range(self.setup('dora', 0)): self.dora.append(self.wall.pop())
        for p in self.players:
            for _ in range(self.setup('deal', 13, seat=p.seat)): p.hand.append(self.wall.pop())
        self.stack_wall(f'{seed} 牌山')
        self.listen = {a.window for a in rule.actions.values()}
    def possible(self):
        """这一局可能出现的牌种，听牌只看这些。规则里直接写成 0 张的是公开信息，不算；
        张数由表达式算出来的，即使这一局恰好是 0 张也要算，否则会泄露未公开的信息。"""
        maybe = set()
        for op, tgt, _ in self.rule.ops:
            if op == 'change' or op == 'count' and tgt[0] == 'expr': return self.rule.kinds
            if op == 'count': maybe |= {k for k in self.rule.kinds if k.suit == tgt[1]} if tgt[0] == 'suit' else set(tgt[1])
        return [k for k in self.rule.kinds if k.copies > 0 or k in maybe]
    def build(self):
        """每局开始时即时决定牌张：依次计算 [tiles] 里的每局变量、张数、改牌、标记。"""
        marks, self.wall = [], []
        self.uncertain = False                    # 张数、改牌里用了随机数：每种牌有几张只有引擎知道，不能告诉玩家
        def luck(f):
            def g(*a, **kw): self.uncertain = True; return f(*a, **kw)
            return g
        base = self.env(self.players[self.dealer]); lucky = {n: luck(base[n]) for n in ('pick', 'dice', 'chance')}
        self.copies = {k: k.copies for k in self.rule.kinds}
        def targets(t):
            if t[0] == 'suit': return [k for k in self.rule.kinds if k.suit == t[1]]
            v = t[1] if t[0] == 'tiles' else t[1](self.env(self.players[self.dealer]))
            return [v] if isinstance(v, Kind) else list(v or [])
        for op, tgt, e in self.rule.ops:
            env = lambda **kw: self.env(self.players[self.dealer], **kw)
            if op in ('let', 'count', 'change'): env = lambda **kw: self.env(self.players[self.dealer], **lucky, **kw)
            if op == 'let': self.vars[tgt] = e(env())
            elif op == 'mark': marks += [(tgt[0], k, e(env(t=k))) for k in targets(tgt[1])]
            else:
                for k in targets(tgt):
                    v = e(env(t=k, copies=self.copies[k]))
                    if op == 'count': self.copies[k] = max(0, int(v))
                    elif isinstance(v, Kind) and self.copies[k] > 0:       # 改牌：把一张 k 换成 v
                        self.copies[k] -= 1; self.copies[v] += 1
        ids = itertools.count()
        for k in self.rule.kinds:
            tags = [m for m, x, n in marks if x == k for _ in range(n)]
            for j in range(self.copies[k]): self.wall.append(Tile(next(ids), k, frozenset(tags[j:j + 1])))
        self.total = len(self.wall)
        self.rng.shuffle(self.wall)
    def stack_wall(self, seed):
        """牌山的样子，只用来显示：两张一墩，从开口处按摸牌的方向编号。发掉的牌和牌山从 0 往后，王牌从最后一墩往前：
        先是岭上牌，再是每墩一张指示牌、下面压着里指示牌。开口在一圈里的什么位置是随机的，另外取随机数，不影响发牌。"""
        pair = lambda ts: [ts[i:i + 2] for i in range(0, len(ts), 2)]
        half = len(self.dora) // 2 if len(self.dora) % 2 == 0 else 0
        back = pair(self.dead[::-1]) + ([list(x) for x in zip(self.dora, self.dora[half:])] if half else [[t] for t in self.dora])
        self.stacks = pair([t for p in self.players for t in p.hand] + self.wall[::-1]) + back[::-1]
        self.opening = random.Random(seed).randrange(len(self.stacks))
        self.refilled = 0                         # 王牌往前补过几张
        step = self.setup('dead_dora', 0) if half > 0 else 0      # 岭上牌摸完以后接着摸指示牌：1 从第一张往后，-1 从最后一张往前
        self.shared = bool(step)
        if self.shared:                           # 每墩先摸上面的指示牌，再摸下面的里指示牌；self.dead 从末尾开始摸，所以倒过来放
            self.dead = [t for x in list(zip(self.dora, self.dora[half:]))[::step] for t in x][::-1] + self.dead
    def missing(self, t):
        """这张指示牌是不是已经被当作岭上牌摸走了。"""
        return self.shared and not any(x is t for x in self.dead)
    def ring(self):
        """牌山现在的样子，全是公开信息：(墩数, 开口在第几墩, 王牌是否要和牌山断开, {墩: [(是不是王牌, 翻开的牌种或 None, 是否已被摸走)]})，每墩从上到下。"""
        dead, live, up = {t.id for t in [*self.dead, *(t for t in self.dora if not self.missing(t))]}, {t.id for t in self.wall}, {t.id for t in self.dora[:self.revealed]}
        out = {}
        for i, ts in enumerate(self.stacks):
            if row := [(t.id not in live, t.kind if t.id in up else None, t.id not in live | dead) for t in ts if t.id in live | dead | up]: out[i] = row
        return len(self.stacks), self.opening, self.refilled > 0, out
    def setup(self, key, default=None, **kw):
        e = self.rule.setup.get(key)
        return e(self.env(self.players[kw.get('seat', self.dealer)], **kw)) if e else default

    # ---- 环境 ----
    def env(self, me, **kw):
        act = [p for p in self.players if not p.left]
        d = dict(me=me, seat=me.seat, hand=me.kinds, melds=me.smelds, closed=me.closed, flags=set(me.flags), river=me.discarded, vars=me.vars,
                 wall=len(self.wall), dead=len(self.dead), dealer=self.dealer, wind=(me.seat - self.dealer) % self.n, active=[p.seat for p in act],
                 others=[p.seat for p in act if p is not me], players=self.players, turns=self.turns, revealed=self.revealed, window=self.cur,
                 indicators=[t.kind for t in self.dora[:self.revealed]], ura=[t.kind for t in self.dora[len(self.dora) // 2:][:self.revealed]],
                 pot=self.pot, tile=None, src=None, wins=self.wins, winners=[w[0] for w in self.wins], ending=self.over,
                 scores=[p.score for p in self.players], src_flags=self.src_flags, pick=self.rng.choice,
                 shown=me.shown, side=[t.kind for t in me.side], dice=lambda n=1, m=6: sum(self.rng.randint(1, m) for _ in range(n)), chance=lambda p: self.rng.random() < p,
                 plus=self.plus)
        d.update(self.vars); d.update(kw)
        lazy = {'waits': lambda: self.waits(me), 'waits_of': lambda: (lambda s: self.waits(self.players[s])),
                'waits_after': lambda: (lambda t: self.waits(me, without=t)),
                'win_ok': lambda: self.result(me, kw.get('src'), kw.get('claimed')) is not None}
        for u in self.rule.use:
            for name, f in lib.LIBS[u].funcs.items(): lazy[name] = lambda f=f: f(self, me, kw)
        e = Env(self.rule, lazy, **d)
        return e
    def plus(self, k, n=1):
        """同花色里数字大 n 的那种牌，没有就是 None。"""
        return next((x for x in self.rule.kinds if x.suit == k.suit and x.rank == k.rank + n), None)
    def succ(self, k):
        """顺着「下一张」走一步，到头回到本段开头。"""
        return self.rule.consts['succ'](k)
    def wild(self, me=None):
        """这一刻的百搭牌种，可以随翻出的指示牌改变。"""
        me, r, many = me or self.players[self.dealer], self.rule, lambda v: [v] if isinstance(v, Kind) else v or []
        out = set(r.wild)
        if r.wild_expr is not None: out |= {k.idx for k in many(r.wild_expr(self.env(me)))}
        for (how, who), can in r.wild_limits:
            for k in who if how == 'tiles' else many(who(self.env(me))):
                out.add((k.idx, tuple(sorted({x.idx for x in many(can(self.env(me, t=k)))}))))
        return frozenset(out)
    @property
    def public(self):
        """别人看得见的状态名"""
        return (self.setup('public', '') or '').split()
    def upgraded(self, me, choice):
        """加杠一类的选项要升级的那组副露，其他选项是 None"""
        return me.smelds[choice[0]] if isinstance(choice, tuple) and isinstance(choice[1], str) else None
    def view(self, seat=None):
        """某个座位能看到的局面，None 是旁观者。界面只能用它来显示，不能直接读各家的手牌和状态。"""
        pub, ps, covered = self.public, [], self.setup('kan_hidden', False) and not self.over
        def meld(p, m):
            """claimed 是鸣来的那张，来自 src；added 是后来加上去的牌。扣放的暗杠别人只知道张数。"""
            hide = covered and not m.open and p.seat != seat
            return dict(type=m.type, tiles=[] if hide else list(m.tiles), hidden=len(m.tiles) if hide else 0, open=m.open, src=m.src, via=m.via,
                        path=m.path, claimed=m.claimed, added=list(m.added))
        for p in self.players:
            see = [t for t in p.hand if p.seat == seat or (seat in t.shown if seat is not None else len(t.shown) >= self.n - 1)]
            ps.append(dict(seat=p.seat, score=p.score, left=p.left, hand=sorted(see, key=lambda t: t.kind.idx), hidden=len(p.hand) - len(see),
                           melds=[meld(p, m) for m in p.melds], river=list(p.river), casts=[replace(c) for c in p.casts], side=list(p.side), called=p.called is not None,
                           drawn=p.drawn if p.seat == seat and p.drawn in p.hand else None,
                           flags=[f for f in p.flags if f in pub or p.seat == seat], vars={k: v for k, v in p.vars.items() if k in pub or p.seat == seat}))
        return dict(seat=seat, dealer=self.dealer, ring=self.ring(), missing=[self.missing(t) for t in self.dora[:self.revealed]], wall=len(self.wall), pot=self.pot, players=ps, turns=self.turns, indicators=[t.kind for t in self.dora[:self.revealed]],
                    slots=max(self.revealed, len(self.dora) // 2 or len(self.dora)))      # slots 是指示牌一共能翻几张
    def seen(self, seat=None):
        """某个座位（None 是旁观者）看得见的牌，每种几张：自己的手牌、各家的牌河、副露、亮出的牌和翻开的指示牌。"""
        v = self.view(seat); out = {t.id: t for t in self.dora[:self.revealed]}
        for p in v['players']:
            for t in [*p['hand'], *p['river'], *(c.tile for c in p['casts']), *p['side'], *(t for m in p['melds'] for t in m['tiles'])]: out[t.id] = t
        return Counter(t.kind for t in out.values())
    def waits(self, p, without=None):
        ks = p.kinds
        if without is not None: ks.remove(without)
        key = (tuple(sorted(k.idx for k in ks)), tuple((m.type, m.open) for m in p.melds), self.wild(p))
        cache = self.__dict__.setdefault('_waits', {})
        if key not in cache: cache[key] = self.scorer.waits(ks, p.smelds, key[2], self.kinds)
        return cache[key]
    def result(self, me, src, claimed, win=None, **assume):
        """假如现在和牌的结果；win 用来试算某张听牌，这时 assume 可以换掉一些条件，例如 flags、ura。"""
        if claimed is None and win is None and me.called is not None: return None      # 刚吃碰完，没有摸牌，手里凑齐了也不是自摸
        hand = me.kinds + ([claimed.kind] if claimed else [win] if win else [])
        wild = self.wild(me); ms = me.smelds
        ctx = self.env(me, src=src)
        early = any(x.special[2] for x in self.scorer.specials.values()) and 'first' in ctx.lazy and ctx['first']   # 十三不塔一类
        if not early and not self.scorer.ways(hand, ms, wild): return None
        marks = Counter(m for t in me.hand + [x for md in me.melds for x in md.tiles] + ([claimed] if claimed else []) for m in t.marks)
        keep = {k: v for k, v in ctx.items() if k not in ('hand', 'melds', 'closed', 'win', '__builtins__')}
        lazy = {**ctx.lazy, 'marks': lambda: marks}
        if 'first' in ctx.lazy: keep['first'] = ctx['first']
        if win: keep.update(window='查听', wall=max(1, len(self.wall)), src_flags=set(), flags=set(me.flags) - {'岭上'}); keep.update(assume)   # 试算不计海底、岭上这类临时番
        w = win or (claimed.kind if claimed else me.drawn.kind if me.drawn in me.hand else me.hand[-1].kind)
        r = self.scorer.score(hand, ms, win=w, tsumo=claimed is None and win is None, wild=wild, lazy=lazy, **keep)
        return r if r and r.valid else None

    # ---- 列出合法选项 ----
    def legal(self, me, window, src=None, tiles=()):
        out = []; self.cur = window
        for a in self.rule.actions.values():
            if a.window != window: continue
            if src is not None and a.who == 'next' and self.after(src) != me.seat: continue
            for claimed in (tiles or [None]):
                for c in self.choices(me, a, claimed):
                    t = claimed.kind if claimed else c[0].kind if isinstance(c, list) and c else None
                    if isinstance(c, tuple) and claimed is None: t = c[1][0].kind if isinstance(c[1], list) else c[2].kind
                    if a.cond(self.env(me, tile=t, src=src, claimed=claimed, choice=c, old=self.upgraded(me, c))): out.append(Option(a, c, claimed, me.drawn is not None and c == [me.drawn]))
        return out
    def choices(self, me, a, claimed):
        """由效果里第一个需要选牌的步骤列出所有选法；标记不同的牌算不同选法。打一张牌时，手切和摸切也算不同选法。"""
        for e in a.effects:
            m = e.tree; f = m.func.id if isinstance(m, ast.Call) else None
            if f == 'discard':
                n = m.args[0].value if m.args else 1; seen = set()
                for c in itertools.combinations(me.hand, n):
                    k = tuple(sorted((t.kind.idx, tuple(t.marks)) for t in c)), n == 1 and c[0] is me.drawn
                    if k not in seen: seen.add(k); yield list(c)
                return
            if f == 'show' and m.args and isinstance(m.args[0], ast.Constant):      # show(3)：自己选 3 张公开
                seen = set()
                for c in itertools.combinations([t for t in me.hand if not t.shown], m.args[0].value):
                    k = tuple(sorted((t.kind.idx, tuple(t.marks)) for t in c))
                    if k not in seen: seen.add(k); yield list(c)
                return
            if f == 'meld':
                b = self.rule.blocks[m.args[0].id]; have = Counter(t.kind.idx for t in me.hand)
                for inst in b.candidates(have + Counter([claimed.kind.idx] if claimed else [])):
                    need = Counter(inst)
                    if claimed:
                        if claimed.kind.idx not in need: continue
                        need[claimed.kind.idx] -= 1
                    if any(have[i] < k for i, k in need.items()): continue
                    pools = []
                    for i, k in need.items():
                        uniq = {}
                        for c in itertools.combinations([t for t in me.hand if t.kind.idx == i], k):
                            uniq.setdefault(tuple(sorted(''.join(t.marks) for t in c)), c)
                        pools.append(list(uniq.values()))
                    for c in itertools.product(*pools): yield (inst, [t for x in c for t in x])
                return
            if f == 'upgrade':
                fits = self.rule.blocks[m.args[1].id].fits
                for mi, md in enumerate(me.melds):
                    if md.type != m.args[0].id: continue
                    seen = set()
                    for t in me.hand:
                        if (t.kind, t.marks) in seen: continue
                        seen.add((t.kind, t.marks))
                        if fits(tuple(sorted([x.kind.idx for x in md.tiles] + [t.kind.idx]))): yield (mi, m.args[1].id, t)
                return
        yield None

    # ---- 效果 ----
    def effects(self, me, opt, src):
        g = self
        def draw(n=1, zone='wall'):
            for _ in range(n):
                z = g.dead if zone == 'dead' and g.dead else g.wall
                if not z: g.end('荒牌'); return
                t = z.pop(0) if zone == 'dead' and z is g.wall else z.pop()      # 没有王牌的规则，从牌山末尾补
                me.hand.append(t); me.drawn = t; me.called = None
                if z is g.dead and g.wall and g.setup('refill', True): z.insert(0, g.wall.pop(0)); g.refilled += 1
            g.fire('draw', me)
        def discard(n=1):
            says = bool(opt.action.flags & set(g.public))
            for t in opt.choice:
                me.hand.remove(t); me.river.append(t); me.discarded.append(t.kind)
                me.casts.append(Cast(t, t is me.drawn, opt.action.name, says, g.turns))
            me.drawn = None; g.turns += 1; g.src_flags = set(me.flags); me.called = None
            g.expire(me, 'own_discard'); g.fire('discard', me, tile=opt.choice[0].kind)
            return ('discard', list(opt.choice))
        def take():
            """取走被鸣或被和的那张。一炮多响时只有第一家拿到实物。"""
            for c in g.players[src].casts:
                if c.tile is opt.claimed: c.taken = me.seat
            for z in (g.players[src].river, g.players[src].hand, *(m.tiles for m in g.players[src].melds)):
                if opt.claimed in z: z.remove(opt.claimed); return [opt.claimed]
            return []
        def meld(tp, open=True):
            inst, ts = opt.choice; ts = list(ts)
            for t in ts: me.hand.remove(t)
            if opt.claimed: ts += take()
            s = src if opt.claimed else -1
            md = RealMeld(tp, ts, open, s, opt.action.name, opt.claimed, [(opt.action.name, s, g.turns)])
            me.melds.append(md); me.called = md if opt.claimed else None
            if opt.claimed: me.drawn = None
            for p in g.players: g.expire(p, 'meld')
            g.fire('meld', me, tile=ts[0].kind, block=tp)
            if opt.claimed is None: return ('meld', ts[:1])
        def upgrade(a, b):
            mi, tp, t = opt.choice; old = me.melds[mi]
            def done():
                me.hand.remove(t)
                me.melds[mi] = RealMeld(tp, old.tiles + [t], old.open, old.src, opt.action.name, old.claimed, old.history + [(opt.action.name, -1, g.turns)], old.added + [t])
                for p in g.players: g.expire(p, 'meld')
                g.fire('meld', me, tile=t.kind, block=tp)
            return ('upgrade' if old.open else 'meld', [t], done)       # 暗杠再加一张仍是暗杠，能不能抢也和暗杠一样
        def win():
            r = g.result(me, src, opt.claimed)
            if opt.claimed: me.hand += take()
            g.events.append(('win', me.seat, src, r)); g.wins.append((me.seat, src, r)); g.log.append(('win', me.seat, src, r.total, [n for n, _ in r.yaku]))
            g.pay('荣和' if opt.claimed else '自摸', winner=me.seat, loser=src, total=r.total, result=r, got=[n for n, _ in r.yaku])
            g.fire('win', me)
        def turn(draw=0): g.next = (me.seat, draw)
        def flag(name, until=''): me.flags[name] = set(until.split())
        def unflag(name): me.flags.pop(name, None)
        def leave():
            me.left = True; g.fire('leave', me)
            if not g.over: g.next = (g.after(me.seat), g.setup('draw', 1))
        def replace_(*what):
            """补花：把手里这些花色（或牌种）的牌亮到一边，从牌山末尾补同样多张，补到没有为止。"""
            hit = lambda t: any(t.kind == w or t.kind.suit == w for w in what)
            while ts := [t for t in me.hand if hit(t)]:
                for t in ts:
                    me.hand.remove(t); me.side.append(t); g.log.append(('补花', me.seat, t.kind)); g.events.append(('补花', me.seat, t.kind))
                    if not g.wall: g.end('荒牌'); return
                    new = g.wall.pop(0); me.hand.append(new)
                    if me.drawn is t: me.drawn = new
        def deposit(n): me.score -= n; g.pot += n
        def reveal(n=1): g.revealed += n
        def show(what, to=None):
            """公开自己的手牌。what 是张数（行动里由自己选，触发里随机）、牌种列表或具体的牌；to 是给哪些座位看，缺省是所有人。"""
            to = frozenset(p.seat for p in g.players if p is not me) if to is None else frozenset([to] if isinstance(to, int) else to)
            if isinstance(what, int):
                left = [t for t in me.hand if not t.shown]
                ts = opt.choice if opt and isinstance(opt.choice, list) else g.rng.sample(left, min(what, len(left)))
            else:
                ts = []
                for x in [what] if isinstance(what, (Tile, Kind)) else what:
                    t = x if isinstance(x, Tile) else next((t for t in sorted(me.hand, key=lambda t: bool(t.shown)) if t.kind == x and t not in ts), None)
                    if t: ts.append(t)
            for t in ts: t.shown |= to
            g.fire('show', me)
        def hide():
            for t in me.hand: t.shown = frozenset()
        def assign(name, value): g.vars[name] = value
        def settle(name, **kw): g.pay(name, winner=me.seat, loser=src, src=src, **kw)
        def refund(names, seats):
            """退还 seats 里的人此前收到的某几种付分（退税）。"""
            for ev, a, b, x in list(g.ledger):
                if ev in names.split() and b in seats: g.players[a].score += x; g.players[b].score -= x; g.ledger.append(('退还', b, a, x))
        return dict(draw=draw, discard=discard, meld=meld, upgrade=upgrade, win=win, do_win=win, turn=turn, flag=flag, unflag=unflag, leave=leave,
                    end=g.end, deposit=deposit, reveal=reveal, assign=assign, settle=settle, refund=refund, show=show, hide=hide, replace=replace_)
    def end(self, why='和'): self.over = self.over or why
    def expire(self, p, ev):
        for k in [k for k, u in p.flags.items() if ev in u]: del p.flags[k]
    def after(self, s):
        step = self.setup('step', 1)              # -1 就是反向进行
        for i in range(1, self.n + 1):
            q = (s + i * step) % self.n
            if not self.players[q].left: return q
        return s
    def fire(self, ev, me, **kw):
        self.log.append((ev, me.seat, kw.get('tile')))
        for u in self.rule.use:
            for h in lib.LIBS[u].hooks.get(ev, ()): h(self, me, kw)
        for a in self.rule.triggers:
            if a.window == ev and (not self.over or ev == 'end') and a.cond(self.env(me, **kw)):
                e = self.env(me, **kw); e.update(self.effects(me, None, None))
                for x in a.effects: x(e)
    def pay(self, ev, **kw):
        me = self.players[kw.get('winner', self.dealer)]; delta = [0] * self.n; many = lambda v: v if isinstance(v, (list, set, tuple)) else [v]
        for _, name, who, to, amt in self.rule.pay:
            if name != ev: continue
            e = self.env(me, **kw)
            for a in many(who(e)):
                for b in many(to(e)):
                    if a is None or b is None or a == b: continue
                    x = amt(self.env(me, **kw, payer=a, payee=b))
                    if not x: continue
                    if a == 'pot': self.pot -= x
                    else: delta[a] -= x
                    if b == 'pot': self.pot += x
                    else: delta[b] += x
                    self.ledger.append((ev, a, b, x))
        for p, d in zip(self.players, delta): p.score += d

    # ---- 主循环 ----
    def perform(self, seat, opt, src=None):
        """依次执行效果；某个效果开出窗口并被别人截走时，后面的效果作废。"""
        me = self.players[seat]
        self.log.append((opt.action.name, seat, str(opt.choice or opt.claimed or ''))); self.events.append(('act', seat, opt, src))
        old = self.upgraded(me, opt.choice)
        for x in opt.action.effects:
            self.cur = opt.action.window
            e = self.env(me, src=src, choice=opt.choice, tile=opt.claimed.kind if opt.claimed else None, old=old); e.update(self.effects(me, opt, src))
            r = x(e)
            if self.over: return
            if isinstance(r, tuple):
                before = len(self.wins)
                hit = yield from self.window(r[0], seat, r[1])
                if r[0] == 'discard' and not (self.over and len(self.wins) > before):
                    self.fire('discarded', me, tile=r[1][0].kind, called=hit, won=len(self.wins) > before)
                if hit or self.over: return
                if len(r) > 2: r[2]()
            if self.over: return
    def window(self, name, src, tiles):
        opts = {}
        if name in self.listen:
            for p in self.players:
                if p.seat != src and not p.left and (l := self.legal(p, name, src, tiles)): opts[p.seat] = l
        ans = (yield Ask(name, src, tiles, opts)) if opts else {}
        got = {s: opts[s][i] for s, i in ans.items() if i is not None}
        for p in self.players:                    # 没有选项的人也算放过：无役听牌同样进入振听
            if p.seat != src and not p.left and p.seat not in got: self.fire('pass', p, tile=tiles[0].kind, window=name)
        if not got: return False
        top = max(o.action.prio for o in got.values()); step = self.setup('step', 1)
        line = sorted((s for s, o in got.items() if o.action.prio == top), key=lambda s: (s - src) * step % self.n)
        if not all(got[s].action.multi for s in line): line = line[:1]
        for s in got:                             # 想鸣但被更优先的人抢走，对这张牌来说同样是放过
            if s not in line: self.fire('pass', self.players[s], tile=tiles[0].kind, window=name)
        lim = self.setup('ron_abort', 0)
        if lim and len(line) >= lim: self.end(f'{len(line)}家和了'); return True
        if cap := self.setup('ron_limit', 0): line = line[:cap]       # 头跳：1
        self.next = None; over = None
        for s in line:
            self.over = None
            yield from self.perform(s, got[s], src)
            over = over or self.over
        self.over = over
        if self.next is None and not self.over: self.next = (self.after(line[-1]), self.setup('draw', 1))
        return True
    def play(self):
        """对外的生成器：产出 Ask，接收 {座位: 选项序号或 None}。所有回答都记下来，用来存档和重放。"""
        it, ans = self.main(), None
        while True:
            try: ask = it.send(ans)
            except StopIteration: return
            ans = yield ask
            self.answers.append(ans)
    def record(self):
        """存档内容：种子、开局条件、全部回答。规则文件的校验值用来发现规则被改过。"""
        return dict(self.begin, rule=self.rule.name, digest=self.rule.digest, answers=[{str(k): v for k, v in a.items()} for a in self.answers])
    @staticmethod
    def restore(rule, rec, scorer=None):
        """从存档重放到最后一个回答，返回 (牌局, 生成器, 正在等的 Ask；已经结束则为 None)。"""
        if rec['digest'] != rule.digest: raise ValueError(f'规则「{rule.name}」在存档之后改过，不能继续这一局')
        g = Round(rule, rec['seed'], scorer, rec['dealer'], rec['scores'], **rec['vars']); g.pot = rec['pot']; it = g.play()
        try:
            ask = next(it)
            for a in rec['answers']: ask = it.send({int(k): v for k, v in a.items()})
        except StopIteration: ask = None
        return g, it, ask
    def main(self):
        self.begin['pot'] = self.pot
        for name in (self.setup('before', '') or '').split(): yield from lib.PHASES[name](self)
        self.fire('deal', self.players[self.dealer])
        for p in self.players: self.fire('deal_each', p)
        self.next = self.next or (self.dealer, self.setup('draw', 1))
        while not self.over:
            seat, nd = self.next; self.next = None; me = self.players[seat]
            if nd:
                self.effects(me, None, None)['draw'](nd)
                if self.over: break
            opts = self.legal(me, 'turn')
            if not opts: raise RuntimeError(f'{seat} 没有可做的事，手牌 {me.hand}')
            ans = yield Ask('turn', seat, [], {seat: opts})
            yield from self.perform(seat, opts[ans[seat]])
            if self.next is None and not self.over: self.next = (self.after(seat), self.setup('draw', 1))
            self.check()
        self.fire('end', self.players[self.dealer])
        if self.over != '和': self.pay(self.over)
        self.check()
    def check(self):
        n = len(self.wall) + len(self.dead) + (0 if self.shared else len(self.dora)) + sum(len(p.hand) + len(p.river) + len(p.side) + sum(len(m.tiles) for m in p.melds) for p in self.players)
        assert n == self.total, f'牌数不守恒 {n} != {self.total}'

class Match:
    """整场：连庄、换庄、终局。每局都从种子和回答重新得到，所以可以存档。"""
    def __init__(self, rule, seed=0): self.rule, self.seed, self.scorer, self.rounds = rule, seed, Scorer(rule), []
    def record(self):
        return dict(seed=self.seed, rule=self.rule.name, digest=self.rule.digest, answers=[[{str(k): v for k, v in a.items()} for a in r.answers] for r in self.rounds])
    @staticmethod
    def restore(rule, rec):
        """从存档重放，返回 (整场, 生成器, 正在等的 Ask；已经结束则为 None)。"""
        if rec['digest'] != rule.digest: raise ValueError(f'规则「{rule.name}」在存档之后改过，不能继续这一场')
        m = Match(rule, rec['seed']); it = m.play()
        try:
            ask = next(it)
            for a in itertools.chain(*rec['answers']): ask = it.send({int(k): v for k, v in a.items()})
        except StopIteration: ask = None
        return m, it, ask
    def play(self):
        dealer, honba, k, scores, pot, passed = 0, 0, 0, None, 0, 0
        while True:
            n = self.rule.setup['players'](Env(self.rule, dealer=dealer))
            r = Round(self.rule, self.seed * 1000 + k, self.scorer, dealer, scores, honba=honba, hand_no=k, passed=passed, round_wind=passed // n)
            r.pot = pot
            if scores is None and 'start' in self.rule.setup:
                for p in r.players: p.score = r.setup('start')
            self.rounds.append(r); yield from r.play(); k += 1
            scores, pot = [p.score for p in r.players], r.pot
            stay = bool(r.setup('renchan', False)); honba = honba + 1 if stay or r.over != '和' else 0
            passed += not stay
            if not stay: dealer = (dealer + 1) % r.n
            r.vars.update(passed=passed, honba=honba)
            if r.setup('finish', passed >= r.n) or k > 200:
                if r.pot: max(r.players, key=lambda p: (p.score, -p.seat)).score += r.pot; r.pot = 0      # 剩下的立直棒归第一名
                return
