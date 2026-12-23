"""补位的电脑玩家。只用自己看得见的信息。

摸切：摸什么打什么，不鸣牌也不和牌。
简单：日麻里按牌理打，规则见 Simple；其他规则里能和就和，打最孤立的牌，不鸣牌。
"""
import random
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
from ..helper.majdsl import Ask, Option, Round
from ..helper.majdsl.calls import is_win
from ..helper.majdsl.engine import RealMeld, Tile
from ..helper.majdsl.rule import Kind, Rule
from ..helper.majdsl.shanten import HONOR, YAO, orphans, pairs, seven_pairs, standard, thirteen
from .maj_text import is_plain_discard, option_tiles

def ai_answer(strategy: str, game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    """strategy 是 AIS 里的名字。"""
    return AIS[strategy](game, seat, options, ask)

def ai_draw_discard(game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    """摸什么打什么，不鸣牌也不和牌。不能照做时按孤立的牌选。"""
    if ask.window != "turn" and ask.src >= 0:
        return None
    for i, option in enumerate(options):
        if is_plain_discard(option) and option.drawn:
            return i
    return ai_lonely(game, seat, options, ask)

def ai_simple(game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    if has_simple(game.rule):
        return Simple(game, seat, options, ask).answer()
    return ai_lonely(game, seat, options, ask)

def ai_lonely(game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    """能和就和，能立直就立直，不鸣牌，打出最孤立的牌。什么规则都能用。"""
    for i, option in enumerate(options):
        if is_win(option):
            return i
    if ask.window != "turn" and ask.src >= 0:
        return None
    me, rule = game.players[seat], game.rule
    counts = Counter(t.kind for t in me.hand)
    wild = {x[0] if isinstance(x, tuple) else x for x in game.wild(me)}
    def worth(kind: Kind) -> float:
        value = 3.0 * (counts[kind] - 1)
        if kind.idx in wild:
            value += 100
        if rule.suits[kind.suit].numeric:
            near = {k.rank - kind.rank for k in counts if k.suit == kind.suit}
            value += 2 * ((1 in near) + (-1 in near)) + (2 in near) + (-2 in near)
            ranks = rule.suits[kind.suit].ranks
            value += 0.3 * min(kind.rank - ranks[0], ranks[-1] - kind.rank, 2) + 0.5
        return value
    def cost(i: int) -> float:
        option = options[i]
        tiles = option_tiles(option)
        value = sum(worth(t.kind) + 0.1 * len(t.marks) for t in tiles)
        if isinstance(option.choice, str): # 定缺：选最少的花色
            return sum(k.suit == option.choice for k in counts.elements())
        if "立直" in option.action.name:
            after = game.waits(me, without=tiles[0].kind)
            return -1000 - sum(rule.kinds[k.idx].copies for k in after)
        if not isinstance(option.choice, list): # 杠、流局等，不主动做
            return 1000
        return value
    return min(range(len(options)), key=cost)

# ---- 日麻的简单电脑 ----
def has_simple(rule: Rule) -> bool:
    """这个规则能不能用按牌理打的电脑：日麻，而且是每种 4 张的 34 种牌。"""
    return ("日麻" in rule.use and [k.suit for k in rule.kinds] == [*"m" * 9, *"p" * 9, *"s" * 9, *"z" * 7] and {k.copies for k in rule.kinds} == {4}
        and not any(op in ("count", "change") for op, *_ in rule.ops) and {"立直", "吃", "碰", "暗杠", "加杠"} <= set(rule.actions) and {"七对", "国士"} <= set(rule.shapes))

COUNTS = list[int] # 34 种牌各几张，顺序见 shanten.py
SUITS = {s: range(9 * i, 9 * i + 9) for i, s in enumerate("mps")}

@dataclass(frozen=True)
class Plan:
    """鸣牌以后靠哪个役和牌。只算能保住这个役的牌型。"""
    mode: str = "run"
    without: frozenset[int] = frozenset() # 不能用的牌
    keep: tuple[int, ...] = () # 手里已经完成、不能拆的牌
    sure: bool = False # 役已经完成，后面怎么和都有
    def shanten(self, count: COUNTS, melds: int) -> int:
        count = [0 if i in self.without else n for i, n in enumerate(count)]
        for i in self.keep:
            count[i] -= 1
        return 99 if min(count) < 0 else standard(count, melds + len(self.keep) // 3, self.mode)

@dataclass(frozen=True)
class Block:
    """一组副露里的牌"""
    tiles: tuple[int, ...]
    open: bool
    @property
    def triplet(self) -> bool:
        return len(set(self.tiles)) == 1
    @property
    def key(self) -> tuple[int, ...]:
        return self.tiles[:3] # 杠当作刻子

@dataclass
class Tenpai:
    value: int # 最高的荣和点数
    count: int # 听几张

class Simple:
    """按牌理打：
    打牌：向听数能前进就前进，再选进张多的（4 减去自己手里的，不看场上，不看宝牌和振听），再按客风、役牌、19、28、其他的顺序。
    听牌：选最高打点大的，再选张数多的；能立直就立直。
    鸣牌：确定有役而且向听数前进才鸣。副露以后，向听数只算能保住役的牌型。
    杠：向听数和进张数都不变差才暗杠、加杠，不大明杠。
    不防守。"""
    def __init__(self, game: Round, seat: int, options: list[Option], ask: Ask):
        self.game, self.options, self.ask = game, options, ask
        self.me, self.rule = game.players[seat], game.rule
        self.wind = (seat - game.dealer) % game.n
        self.honors = {HONOR + 4, HONOR + 5, HONOR + 6, HONOR + self.wind, HONOR + game.vars["round_wind"] % 4}
        self.hand = self.count(self.me.hand)
        self.melds = [Block(tuple(sorted(t.kind.idx for t in m.tiles)), m.open) for m in self.me.melds]
        self.pairs, self.orphans = pairs(self.hand) >= 4, orphans(self.hand) >= 10 # 够多才算七对、国士
    @staticmethod
    def count(tiles: list[Tile]) -> COUNTS:
        count = [0] * 34
        for t in tiles:
            count[t.kind.idx] += 1
        return count
    @cached_property
    def old(self) -> bool:
        return bool(self.rule.yaku and any(y.name == "三连刻" for y in self.rule.yaku))
    # ---- 向听数和进张 ----
    def plans(self, count: COUNTS, melds: list[Block]) -> list[Plan]:
        """副露的手牌可以靠哪些役和牌。"""
        triplets = [b.tiles[0] for b in melds if b.triplet]
        if self.honors & set(triplets):
            return [Plan(sure=True)]
        out = [Plan(keep=(k,) * 3, sure=True) for k in self.honors if count[k] >= 3]
        for blocks in self.patterns(): # 三组都完成了的役
            rest = list(blocks)
            for b in melds:
                if b.key in rest:
                    rest.remove(b.key)
            keep = tuple(i for b in rest for i in b)
            if all(count[i] >= n for i, n in Counter(keep).items()):
                out.append(Plan(keep=keep, sure=True))
        hidden = [k for k in range(34) if count[k] >= 3]
        need = 3 - sum(b.triplet and not b.open for b in melds)
        if len(hidden) >= need: # 三暗刻
            out.append(Plan(keep=tuple(k for k in hidden[:max(0, need)] for _ in range(3)), sure=True))
        used = {i for b in melds for i in b.tiles}
        if self.rule.chosen.get("食断", True) and not used & set(YAO):
            out.append(Plan(without=frozenset(YAO)))
        for suit in SUITS.values(): # 混一色、清一色
            other = frozenset(range(HONOR)) - set(suit)
            if not used & other:
                out.append(Plan(without=other))
        if len(triplets) == len(melds):
            out.append(Plan("pon"))
        if all(set(b.tiles) & set(YAO) for b in melds):
            out.append(Plan("yao"))
        return out
    def patterns(self) -> Iterator[list[tuple[int, ...]]]:
        run = lambda s, r: (9 * s + r, 9 * s + r + 1, 9 * s + r + 2)
        same = lambda s, r: (9 * s + r,) * 3
        for r in range(7):
            yield [run(s, r) for s in range(3)] # 三色同顺
        for s in range(3):
            yield [run(s, r) for r in (0, 3, 6)] # 一气通贯
        for r in range(9):
            yield [same(s, r) for s in range(3)] # 三色同刻
        if self.old:
            for s in range(3):
                for r in range(7):
                    yield [same(s, r + i) for i in range(3)] # 三连刻
                    yield [run(s, r)] * 3 # 一色三顺
    def measure(self, count: COUNTS, melds: list[Block]) -> Callable[[COUNTS], int]:
        """这副牌用哪个向听数。count 只用来决定有哪些役。"""
        n = len(melds)
        if any(b.open for b in melds):
            plans = self.plans(count, melds)
            return lambda c: min((p.shanten(c, n) for p in plans), default=99)
        def closed(c: COUNTS) -> int:
            best = standard(c, n)
            if not n and self.pairs:
                best = min(best, seven_pairs(c))
            if not n and self.orphans:
                best = min(best, thirteen(c))
            return best
        return closed
    def accepted(self, count: COUNTS, melds: list[Block], shanten: Callable[[COUNTS], int]) -> dict[int, int]:
        """进张：{牌: 还有几张}。count 是打完以后的手牌。"""
        now, own = shanten(count), list(count)
        for b in melds:
            for i in b.tiles:
                own[i] += 1
        out = {}
        for i in range(34):
            if own[i] < 4:
                count[i] += 1
                if shanten(count) < now:
                    out[i] = 4 - own[i]
                count[i] -= 1
        return out
    # ---- 打点 ----
    @contextmanager
    def suppose(self, hand: list[Tile], melds: list[RealMeld]):
        me = self.me
        old = me.hand, me.melds
        me.hand, me.melds = hand, melds
        try:
            yield
        finally:
            me.hand, me.melds = old
    def tenpai(self, hand: list[Tile], melds: list[RealMeld], riichi: bool) -> Tenpai | None:
        """hand 是打完以后的手牌，没有听牌时是 None。副露时只算有役的牌。听的牌全在自己手里不算听牌。"""
        count = self.count(hand)
        blocks = [Block(tuple(sorted(t.kind.idx for t in m.tiles)), m.open) for m in melds]
        n, closed = len(blocks), not any(b.open for b in blocks)
        shape = (lambda c: standard(c, n)) if not closed else self.measure(count, blocks)
        if shape(count) != 0:
            return None
        waits = self.accepted(count, blocks, shape)
        flags = set(self.me.flags) - {"岭上", "一发"}
        if riichi:
            flags.add("立直")
        values = {}
        with self.suppose(hand, melds):
            for i in waits:
                result = self.game.result(self.me, None, None, self.rule.kinds[i], flags=flags, ura=[], first=False)
                values[i] = -(-result.total * (6 if self.wind == 0 else 4) // 100) * 100 if result else 0
        if not closed:
            waits = {i: k for i, k in waits.items() if values[i]}
        return Tenpai(max(values[i] for i in waits), sum(waits.values())) if waits else None
    # ---- 决定 ----
    def answer(self) -> int | None:
        for i, option in enumerate(self.options):
            if is_win(option):
                return i
        if self.ask.window == "turn":
            return self.turn()
        if self.ask.window == "discard":
            return self.call()
        return None if self.ask.src >= 0 else ai_lonely(self.game, self.me.seat, self.options, self.ask)
    def turn(self) -> int:
        named = lambda name: [i for i, o in enumerate(self.options) if o.action.name == name]
        if (draw := named("九种九牌流局")) and orphans(self.hand) < 10:
            return draw[0]
        kans = [i for i in named("暗杠") + named("加杠") if self.good_kan(self.options[i])]
        if kans:
            return kans[0]
        return self.discard(named("打"), named("立直"))
    def good_kan(self, option: Option) -> bool:
        """杠完以后向听数和进张数都没有变差。"""
        def look(count: COUNTS, melds: list[Block]) -> tuple[int, int]:
            shanten = self.measure(count, melds)
            return -shanten(count), sum(self.accepted(count, melds, shanten).values())
        before = []
        for i in range(34):
            if self.hand[i]:
                count = list(self.hand)
                count[i] -= 1
                before.append(look(count, self.melds))
        count, melds = list(self.hand), list(self.melds)
        tiles = option_tiles(option)
        for t in tiles:
            count[t.kind.idx] -= 1
        if option.action.name == "暗杠":
            melds.append(Block(tuple(t.kind.idx for t in tiles), False))
        else:
            old = melds[option.choice[0]] # type: ignore
            melds[option.choice[0]] = Block(old.tiles + (tiles[0].kind.idx,), old.open) # type: ignore
        after, best = look(count, melds), max(before)
        return after[0] >= best[0] and after[1] >= best[1]
    def order(self, i: int) -> int:
        """进张一样时先打哪种，小的先打。"""
        if i >= HONOR:
            return 1 if i in self.honors else 0
        return {0: 2, 8: 2, 1: 3, 7: 3}.get(i % 9, 4)
    def discard(self, plain: list[int], riichi: list[int]) -> int:
        """plain、riichi 是打牌和立直的选项。"""
        tile_of = lambda i: self.options[i].choice[0] # type: ignore
        riichi_of = {id(tile_of(i)): i for i in riichi}
        shanten = self.measure(self.hand, self.melds)
        ready: dict[int, tuple] = {}
        others: dict[int, tuple] = {}
        for i in plain:
            tile = tile_of(i)
            count = list(self.hand)
            count[tile.kind.idx] -= 1
            tidy = (-self.order(tile.kind.idx), -len(tile.marks))
            if standard(count, len(self.melds)) == 0 or shanten(count) == 0:
                hand = [t for t in self.me.hand if t is not tile]
                if tenpai := self.tenpai(hand, self.me.melds, id(tile) in riichi_of):
                    ready[i] = (tenpai.value, tenpai.count, *tidy)
                    continue
            others[i] = (count, tidy)
        if ready:
            best = self.pick(ready)
            return riichi_of.get(id(tile_of(best)), best)
        far = {i: max(1, shanten(count)) for i, (count, _) in others.items()} # 听自己手里的牌不算听牌
        near = min(far.values())
        return self.pick({i: (sum(self.accepted(count, self.melds, shanten).values()), *tidy) for i, (count, tidy) in others.items() if far[i] == near})
    def pick(self, scores: dict[int, tuple]) -> int:
        """最好的一个，一样好时随机选一种牌，能摸切就摸切。"""
        top = max(scores.values())
        best = [i for i, score in scores.items() if score == top]
        kind = random.choice(best)
        same = [i for i in best if self.options[i].choice[0].kind == self.options[kind].choice[0].kind] # type: ignore
        return max(same, key=lambda i: self.options[i].drawn)
    # ---- 鸣牌 ----
    def call(self) -> int | None:
        shanten = self.measure(self.hand, self.melds)
        now = shanten(self.hand)
        if now == 0 and not self.accepted(self.hand, self.melds, shanten): # 听的牌全在自己手里
            now = 1
        opened = any(b.open for b in self.melds)
        best: list[tuple[tuple, int]] = []
        for i, option in enumerate(self.options):
            if now > 0 and option.action.name in ("吃", "碰") and (score := self.after_call(option, now, opened)):
                best.append((score, i))
        if not best:
            return None
        top = max(score for score, _ in best)
        return random.choice([i for score, i in best if score == top])
    def after_call(self, option: Option, now: int, opened: bool) -> tuple | None:
        """这样鸣了以后最好的结果，不该鸣时是 None。"""
        used, name = option_tiles(option), option.action.name
        kind = option.claimed.kind.idx # type: ignore
        block = Block(tuple(sorted([kind, *(t.kind.idx for t in used)])), True)
        meld = RealMeld("顺" if name == "吃" else "刻", [*used, option.claimed], True, self.ask.src, name, option.claimed, [(name, self.ask.src, self.game.turns)])
        rest = [t for t in self.me.hand if not any(t is u for u in used)]
        melds = [*self.melds, block]
        best = None
        for i in {t.kind.idx for t in rest}:
            if self.rule.chosen.get("喰替限制", True) and self.rule.blocks[meld.type].fits(tuple(sorted([i, *(t.kind.idx for t in used)]))):
                continue # 食替
            tile = min((t for t in rest if t.kind.idx == i), key=lambda t: len(t.marks))
            hand = [t for t in rest if t is not tile]
            count = self.count(hand)
            if now == 1 and standard(count, len(melds)) == 0:
                tenpai = self.tenpai(hand, [*self.me.melds, meld], False)
                if tenpai and (opened or self.all_valued(count, melds, tenpai)):
                    best = max(best or (0,), (0, tenpai.count, tenpai.value))
                continue
            shanten = self.measure(count, melds)
            far = shanten(count)
            if far >= now or far < 1 or not (opened or self.certain(count, melds)):
                continue
            accepted = sum(self.accepted(count, melds, shanten).values())
            if accepted:
                best = max(best or (-99,), (-far, accepted, 0))
        return best
    def all_valued(self, count: COUNTS, melds: list[Block], tenpai: Tenpai) -> bool:
        """听的每一张都有役。"""
        n = len(melds)
        return sum(self.accepted(count, melds, lambda c: standard(c, n)).values()) == tenpai.count
    def certain(self, count: COUNTS, melds: list[Block]) -> bool:
        """第一次鸣牌以后，不管之后进什么牌都有役。"""
        n = len(melds)
        plain = standard(count, n)
        wanted = self.accepted(count, melds, lambda c: standard(c, n)).keys()
        for plan in self.plans(count, melds):
            if plan.shanten(count, n) == plain:
                if plan.sure:
                    return True
                if any(count[i] for i in plan.without) or plan.mode == "pon" and 1 in count:
                    continue
                if wanted <= self.accepted(count, melds, lambda c: plan.shanten(c, n)).keys():
                    return True
        return False

AIS = {"摸切": ai_draw_discard, "简单": ai_simple}
