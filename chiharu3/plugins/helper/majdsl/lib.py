"""写死的规则函数库。规则文件写「use 日麻」后，表达式里可以直接用这些名字，配套的状态也会自动维护。"""
import itertools
from collections import Counter, defaultdict

class Lib:
    def __init__(self): self.funcs, self.hooks, self.pure = {}, defaultdict(list), {}
    def fn(self, *names):
        """函数收到 (牌局, 自己, 环境)。返回值就是表达式里这个名字的值；需要参数时返回一个函数。"""
        def deco(f):
            for n in names: self.funcs[n] = f
            return f
        return deco
    def on(self, ev):
        def deco(f): self.hooks[ev].append(f); return f
        return deco
LIBS, PHASES = {'通用': Lib(), '日麻': Lib(), '川麻': Lib(), '国标': Lib()}, {}
common, riichi, sichuan, guobiao = LIBS.values()

def yao(g, k):
    """是不是幺九牌。规则里定义了 幺(t) 时以它为准。"""
    if '幺' in g.rule.defs: return bool(g.env(g.players[g.dealer])['幺'](k))
    s = g.rule.suits[k.suit]; return not s.numeric or k.rank in (s.ranks[0], s.ranks[-1])

# ---- 通用 ----
def first(g, me, kw):
    """还没有任何人鸣牌，自己也没打过牌。"""
    return not me.discarded and not any(p.melds for p in g.players)
def best(g, me, kw):
    """某家听牌时可能得到的最高分，没听是 0。"""
    def f(seat):
        p = g.players[seat]
        return max((r.total for k in g.waits(p) if (r := g.result(p, None, None, k))), default=0)
    return f
for L in LIBS.values(): L.fn('first')(first); L.fn('最高可得')(best)

# ---- 日麻 ----
@riichi.on('pass')
def _pass(g, me, kw):
    if kw.get('window') in ('discard', 'upgrade') and kw['tile'] in g.waits(me):
        me.flags['同巡振听'] = {'own_discard'}
        if '立直' in me.flags: me.flags['立直振听'] = set()
@riichi.fn('振听')
def furiten(g, me, kw):
    """舍牌振听、同巡振听、立直振听。"""
    return '同巡振听' in me.flags or '立直振听' in me.flags or any(k in me.discarded for k in g.waits(me))
@riichi.fn('食替')
def kuikae(g, me, kw):
    """食替(t)：打出 t 是否构成食替。手里拿出的那几张换成 t 也能组成同样的面子，就是食替；包括刚鸣的那张本身。"""
    def f(t):
        c = me.called
        if c is None: return False
        own = [x.kind.idx for x in c.tiles if x is not c.claimed]
        return g.rule.blocks[c.type].fits(tuple(sorted(own + [t.idx])))
    return f
@riichi.fn('鸣后可打')
def can_discard(g, me, kw):
    """这样鸣了以后，手里至少还有一张不算食替的牌可以打。全是食替牌时不能鸣。"""
    inst, use = kw['choice']; own = [t.kind.idx for t in use]; insts = {i for b in g.rule.blocks.values() if inst in b.insts for i in b.insts}
    return any(tuple(sorted(own + [t.kind.idx])) not in insts for t in me.hand if t not in use)
@riichi.fn('包牌')
def pao(g, me, kw):
    """包牌('大三元', '大四喜')：该负责的座位，没有就是 None。看凑齐的那一组副露最初来自谁，加杠不改变责任。"""
    need = {'大三元': set('白发中'), '大四喜': set('东南西北')}
    def f(*names):
        for y in names:
            if y in kw.get('got', names):
                ms = [m for m in me.melds if (len(m.tiles) >= 4 if y == '四杠子' else m.tiles[0].kind.name in need[y] and len({t.kind for t in m.tiles}) == 1)]
                if len(ms) == (4 if y == '四杠子' else len(need[y])):
                    last = max(ms, key=lambda m: m.history[0][2])
                    if last.src >= 0: return last.src
    return f
@riichi.fn('九种九牌')
def nine(g, me, kw): return first(g, me, kw) and len({k for k in me.kinds if yao(g, k)}) >= 9
@riichi.fn('四风连打')
def four_winds(g, me, kw):
    d = [p.discarded for p in g.players]
    return g.n == 4 and all(len(x) == 1 for x in d) and not any(p.melds for p in g.players) and len({x[0] for x in d}) == 1 and d[0][0].name in '东南西北'
@riichi.fn('四杠散了')
def four_kans(g, me, kw):
    c = [sum(len(m.tiles) >= 4 for m in p.melds) for p in g.players]
    return sum(c) >= 4 and max(c) < 4
@riichi.fn('杠数')
def kan_count(g, me, kw):
    """这一局里大家一共开了几次杠，加杠到五张、六张也各算一次。"""
    return sum(len(m.path) - (len(m.tiles) - len(m.path) + 1 < 4) for p in g.players for m in p.melds if len(m.tiles) >= 4)
@riichi.fn('四家立直')
def four_riichi(g, me, kw): return g.n == 4 and all('立直' in p.flags for p in g.players)
@riichi.fn('流局满贯')
def nagashi(g, me, kw):
    """流局满贯：做到的座位列表。打出的全是幺九，且没有被鸣走。"""
    return [p.seat for p in g.players if p.discarded and len(p.river) == len(p.discarded) and all(yao(g, k) for k in p.discarded)]
@riichi.fn('立直暗杠')
def riichi_kan(g, me, kw):
    """立直后只能杠刚摸到的牌，而且听的牌不能变。"""
    c = kw.get('choice')
    if not c or not me.drawn or c[1][0].kind != me.drawn.kind: return False
    before = g.waits(me, without=me.drawn.kind)
    ks = [t.kind for t in me.hand if t not in c[1]]
    from .score import Meld
    return before == g.scorer.waits(ks, me.smelds + [Meld('杠', (me.drawn.kind,) * len(c[1]), False)], g.wild(me), g.kinds)

# ---- 川麻 ----
class _Act:
    def __init__(self, name): self.name, self.window, self.effects = name, name, []
def simultaneous(g, name, options):
    """所有人同时选择：一次问所有人，全部回答后再继续。"""
    from .engine import Ask, Option
    opts = {p.seat: [Option(_Act(name), c) for c in options(p)] for p in g.players}
    ans = yield Ask(name, -1, [], opts)
    return {s: opts[s][i].choice for s, i in ans.items()}
def phase(name):
    def deco(f): PHASES[name] = f; return f
    return deco
@phase('换三张')
def exchange(g):
    """每人选同花色三张，随机顺时针、逆时针或对家交换。"""
    def options(p):
        for s in g.rule.suits:
            ts = [t for t in p.hand if t.kind.suit == s]; seen = set()
            for c in itertools.combinations(ts, 3):
                k = tuple(sorted(t.kind.idx for t in c))
                if k not in seen: seen.add(k); yield list(c)
    got = yield from simultaneous(g, '换三张', options)
    step = g.rng.choice(range(1, g.n)); g.log.append(('换三张', -1, step))
    for s, ts in got.items():
        for t in ts: g.players[s].hand.remove(t)
    for s, ts in got.items(): g.players[(s + step) % g.n].hand += ts
@phase('定缺')
def void_suit(g):
    got = yield from simultaneous(g, '定缺', lambda p: list(g.rule.suits))
    for s, v in got.items(): g.players[s].vars['缺'] = v; g.log.append(('定缺', s, v))
@sichuan.fn('缺')
def void(g, me, kw): return me.vars.get('缺')
@sichuan.fn('有缺门牌')
def has_void(g, me, kw): return any(k.suit == me.vars.get('缺') for k in me.kinds)
@sichuan.fn('花猪')
def pigs(g, me, kw): return [p.seat for p in g.players if not p.left and any(k.suit == p.vars.get('缺') for k in p.kinds + [t.kind for m in p.melds for t in m.tiles])]
@sichuan.fn('听家')
def ready(g, me, kw):
    bad = pigs(g, me, kw)
    return [p.seat for p in g.players if not p.left and p.seat not in bad and best(g, me, kw)(p.seat) > 0]

# ---- 国标 ----
@guobiao.fn('绝张')
def last_one(g, me, kw):
    """绝张(t)：不看手牌，牌河和明着的副露里已经有 3 张 t（和的那张不算）。"""
    c = kw.get('claimed')
    return lambda t: sum(x.kind == t and x is not c for p in g.players for x in [*p.river, *(y for m in p.melds if m.open for y in m.tiles)]) == 3
SEQ3 = {'一色三同顺': 24, '清龙': 16, '一色三步高': 16, '花龙': 8, '三色三同顺': 8, '三色三步高': 6}
def _seq3(bs):
    """三副顺子组成的番种。"""
    (a, b, c), ss = sorted(x.rank for x in bs), len({x.suit for x in bs})
    if ss == 1: return '一色三同顺' if a == c else '清龙' if (a, b, c) == (1, 4, 7) else '一色三步高' if b - a == c - b in (1, 2) else None
    if ss == 3: return '花龙' if (a, b, c) == (1, 4, 7) else '三色三同顺' if a == c else '三色三步高' if b - a == c - b == 1 else None
def _seq2(x, y):
    d = abs(x.rank - y.rank)
    if x.suit != y.suit: return '喜相逢' if d == 0 else None
    return {0: '一般高', 3: '连六'}.get(d) or ('老少副' if d == 6 else None)
def sequences(blocks):
    """顺组合(of(顺))：顺子之间的番种，已按国标的不重复和套算一次原则选出总分最高的一组，返回番种名的列表。"""
    bs = list(blocks); n = len(bs)
    if n == 4:
        r = sorted(b.rank for b in bs); step = {b - a for a, b in zip(r, r[1:])}
        if len({b.suit for b in bs}) == 1:
            if step == {0}: return ['一色四同顺']
            if step in ({1}, {2}): return ['一色四步高']
    best = []; score = lambda x: sum(SEQ3.get(k, 1) for k in x)
    for tri in itertools.combinations(range(n), 3):
        if not (name := _seq3([bs[i] for i in tri])): continue
        extra = next((k for i in range(n) if i not in tri for j in tri if (k := _seq2(bs[i], bs[j]))), None)
        best = max(best, [name] + [extra] * bool(extra), key=score)
    if not best:                                  # 两副两副地组合，每副新的顺子只能和已经组合过的再组合一次
        root = list(range(n))
        for i, j in itertools.combinations(range(n), 2):
            if (k := _seq2(bs[i], bs[j])) and root[i] != root[j]:
                best.append(k); old = root[j]; root = [root[i] if x == old else x for x in root]
    return best
guobiao.pure['顺组合'] = sequences
