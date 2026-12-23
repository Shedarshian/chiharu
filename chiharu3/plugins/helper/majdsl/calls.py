"""鸣牌预设：每个人自己的选项。决定一次响应窗口里谁需要被问、谁直接过、谁直接鸣。

默认全部询问。开启后填写预计要鸣的牌，只有出了这些牌才问；再开「直接鸣」就不问直接鸣，表外的牌都直接过。
每次打牌之后随机停一小会儿（config.toml 的 pause）。有人需要被问时一直等到回答，没有超时。
"""
from dataclasses import dataclass, field
from .rule import parse_tiles

@dataclass
class Want:
    action: str                   # 行动名，如 碰、吃、大明杠；'' 表示任何鸣牌
    tile: object                  # 出了哪种牌
    using: tuple = None           # 吃牌时用手里的哪几张；None 表示不限

@dataclass
class Preset:
    on: bool = False              # 关：每次都问
    direct: bool = False          # 开：表里的牌直接鸣
    auto_win: bool = False        # 开：能和就直接和。默认能和一定会问，不受预设影响
    wants: list = field(default_factory=list)     # 有先后：同一张牌有几种鸣法时，写在前面的优先
    mute: bool = False            # 开：完全不鸣牌，填好的牌留着，关掉以后继续用
    @property
    def silent(self):
        """现在是不是什么都不鸣。打开预设但是一张牌都没填也算。"""
        return self.mute or self.on and not self.wants
    def toggle(self):
        """完全不鸣牌的开关。"""
        if self.silent: self.on, self.mute = self.on and bool(self.wants), False
        else: self.mute = True

def parse(rule, text):
    """「碰5m 吃5m(46,34) 东」-> [Want]。括号里是吃牌时用手里的哪几张，花色同前；用逗号写几种时，前面的优先。
    不写行动名就是什么鸣法都可以。"""
    out, names = [], sorted((a.name for a in rule.actions.values() if a.window == 'discard'), key=len, reverse=True)
    for w in text.replace('，', ',').replace('（', '(').replace('）', ')').split():
        act = next((n for n in names if w.startswith(n)), ''); w = w[len(act):]; uses = [None]
        if w.endswith(')') and not w.startswith('('):
            w, inner = w[:-1].rsplit('(', 1); suit = parse_tiles(rule, w)[0].suit
            uses = [tuple(sorted(k.idx for k in parse_tiles(rule, x + suit))) for x in inner.split(',')]
        for k in parse_tiles(rule, w): out += [Want(act, k, u) for u in uses]
    return out

def wins(action): return any(getattr(getattr(e.tree, 'func', None), 'id', '') in ('win', 'do_win') for e in action.effects)
def is_win(o): return wins(o.action)
def using(o): return tuple(sorted(t.kind.idx for t in o.choice[1])) if isinstance(o.choice, tuple) else ()
def match(x, o):
    if x.action and x.action != o.action.name or o.claimed is None or o.claimed.kind != x.tile: return False
    return x.using is None or using(o) == x.using
def marked(o): return sum(bool(t.marks) for t in o.choice[1]) if isinstance(o.choice, tuple) else 0

def questions(g, me, wants):
    """填预设时马上检查：哪几条在现在的手牌下有几种鸣法。返回 [(Want, [(行动名, 用哪几张)])]，界面当场让玩家选好顺序。"""
    from .engine import Tile
    out = []
    for x in wants:
        if x.using is not None: continue
        t, ways = Tile(-1, x.tile), []
        for a in g.rule.actions.values():
            if a.window != 'discard' or x.action not in ('', a.name): continue
            for c in g.choices(me, a, t):
                if isinstance(c, tuple) and (w := (a.name, tuple(sorted(y.kind.idx for y in c[1])))) not in ways: ways.append(w)
        if len(ways) > 1: out.append((x, ways))
    return out

ASK, PASS = 'ask', None
def decide(preset, opts, wins=is_win):
    """对一个人的选项列表给出 ASK（要问）、PASS（直接过）或选项序号（直接执行）。"""
    w = [i for i, o in enumerate(opts) if wins(o)]
    if w: return w[0] if preset.auto_win else ASK
    if preset.mute: return PASS
    if not preset.on: return ASK
    for x in preset.wants:
        hit = [i for i, o in enumerate(opts) if match(x, o)]
        if not hit: continue
        if not preset.direct: return ASK
        if len({(opts[i].action.name, using(opts[i])) for i in hit}) > 1: return ASK      # 填的时候没有选好，才在这里问
        return min(hit, key=lambda i: marked(opts[i]))                                    # 只差赤牌等标记时，先用没有标记的
    return PASS
def triage(ask, presets):
    """整个窗口：返回 (已经决定的 {座位: 答案}, 还要问的座位列表)。自己回合的询问全部照常问。"""
    done, wait = {}, []
    for s, opts in ask.options.items():
        d = ASK if ask.window != 'discard' or ask.src < 0 else decide(presets.get(s) or Preset(), opts)
        if d == ASK: wait.append(s)
        else: done[s] = d
    return done, wait
def settled(ask, done, wait):
    """还在等的人无论怎么答都改变不了结果时，不用再等，例如已经有人碰，剩下的人只能吃。"""
    top = max((ask.options[s][i].action.prio for s, i in done.items() if i is not None), default=-1)
    return all(o.action.prio < top for s in wait for o in ask.options[s])
