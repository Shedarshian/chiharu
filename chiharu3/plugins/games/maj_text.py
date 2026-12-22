"""麻将牌局的文字部分：显示局面、看懂玩家发的出牌文字、机器人补位的打法。不涉及 Discord 和 QQ。"""
import re
from collections import Counter
from collections.abc import Callable, Iterable
from ..helper.majdsl import Ask, Match, Option, Round, RuleError
from ..helper.majdsl.calls import is_win
from ..helper.majdsl.expr import Vec, halfwidth
from ..helper.majdsl.rule import Kind, Rule, parse_tiles, show_value

WINDS = "东南西北"
MAX_WAITS = 12 # 听牌提示里听的牌多于这么多种时不逐种写

# ---- 显示 ----
def tiles_text(rule: Rule, tiles: Iterable, sort: bool = True) -> str:
    """123m赤5m(10)p东东。tiles 可以是具体的牌，也可以是牌种。"""
    items = [(t, "") if isinstance(t, Kind) else (t.kind, "".join(sorted(t.marks))) for t in tiles]
    if sort:
        items.sort(key=lambda x: (x[0].idx, x[1]))
    out, suit = "", None
    for i, (kind, mark) in enumerate(items):
        if not rule.suits[kind.suit].numeric:
            out += mark + kind.name
            continue
        if mark: # 有标记的单独写，如 赤5m
            out += mark + kind.name
            continue
        out += str(kind.rank) if 0 <= kind.rank <= 9 else f"({kind.rank})"
        following = items[i + 1] if i + 1 < len(items) else None
        if following is None or following[1] or following[0].suit != kind.suit:
            out += kind.suit
    return out

DIGITS = "零一二三四五六七八九"
def chinese_number(n: int) -> str:
    if not 0 <= n < 100:
        return str(n)
    tens, ones = divmod(n, 10)
    return DIGITS[n] if n < 10 else (DIGITS[tens] if tens > 1 else "") + "十" + (DIGITS[ones] if ones else "")

def tiles_chinese(rule: Rule, tiles: Iterable) -> str:
    """按钮上用的写法：五万、赤五万、四六万。几张一样的牌只写一次。"""
    names: list[tuple[str, str]] = [] # 数字（没有就是空的）和其余部分
    for kind, marks in dict.fromkeys((t.kind, "".join(sorted(t.marks))) for t in sorted(tiles, key=lambda t: t.kind.idx)):
        suit = rule.suits[kind.suit]
        names.append((marks + chinese_number(kind.rank), suit.label) if suit.numeric else (marks + kind.name, ""))
    if len({label for _, label in names}) == 1 and all(len(number) == 1 for number, _ in names):
        return "".join(number for number, _ in names) + names[0][1]
    return "".join(number + label for number, label in names)

def value_text(value) -> str:
    if isinstance(value, Vec):
        return "".join(f"{n}{unit}" for unit, n in value.items() if n)
    return str(value)

def wind_name(game: Round, seat: int) -> str:
    wind = (seat - game.dealer) % game.n
    return WINDS[wind] if wind < len(WINDS) else str(wind + 1)

def round_name(game: Round) -> str:
    begin = {"passed": 0, "honba": 0, **game.begin["vars"]} # game.vars 在一局结束后已经变成下一局的
    text = f"{WINDS[begin['passed'] // game.n % 4]}{begin['passed'] % game.n + 1}局"
    if begin["honba"] and "日麻" in game.rule.use:
        text += f" {begin['honba']}本场"
    return text

def melds_text(game: Round, melds: list, names: list[str], seat: int) -> str:
    texts = []
    for m in melds:
        text = tiles_text(game.rule, m["tiles"]) or f"（{m['hidden']}张）"
        how = "→".join(m["path"]) if len(m["path"]) > 1 else m["via"] # 碰→加杠
        texts.append(f"{how}{text}" + (f"←{names[m['src']]}" if m["src"] >= 0 and m["src"] != seat and game.n > 2 else ""))
    return " ".join(texts)

def board_text(game: Round, names: list[str], seat: int | None = None) -> str:
    """场上的公开情况。seat 是看的人，None 为旁观者。"""
    view = game.view(seat)
    head = f"{round_name(game)}　余牌{view['wall']}"
    if view["indicators"]:
        head += f"　宝牌指示牌{tiles_text(game.rule, view['indicators'], False)}"
        if gone := [k for k, missing in zip(view["indicators"], view["missing"]) if missing]:
            head += f"（{tiles_text(game.rule, gone, False)} 已被摸走）"
    if view["pot"]:
        head += f"　供托{view['pot']}"
    public = str(game.setup("public", "") or "").split()
    lines = [head]
    for player in view["players"]:
        i = player["seat"]
        line = f"【{wind_name(game, i)}】{names[i]} {player['score']}分"
        if player["left"]:
            line += "　已和牌"
        # 自己的手牌另外显示，这里只写别人公开的牌
        flags = [f for f in player["flags"] if f in public]
        flags += [f"{k}{v}" for k, v in player["vars"].items() if k in public]
        if flags:
            line += "　" + " ".join(flags)
        if player["side"]:
            line += f"　花牌{tiles_text(game.rule, player['side'])}"
        if player["melds"]:
            line += f"　副露 {melds_text(game, player['melds'], names, i)}"
        if player["hand"] and i != seat:
            line += f"　亮出 {tiles_text(game.rule, player['hand'])}"
        lines.append(line)
        lines.append(f"　牌河 {tiles_text(game.rule, player['river'], False) or '无'}")
    return "\n".join(lines)

def hand_text(game: Round, seat: int) -> str:
    me = game.players[seat]
    tiles = list(me.hand)
    drawn = me.drawn if me.drawn in tiles and len(tiles) % 3 == 2 and me.called is None else None
    if drawn:
        tiles.remove(drawn)
    text = f"手牌 {tiles_text(game.rule, tiles)}"
    if drawn:
        text += f"　摸到 {tiles_text(game.rule, [drawn])}"
    if me.melds:
        text += "　副露 " + " ".join(tiles_text(game.rule, m.tiles) for m in me.melds)
    return "\n".join(filter(None, [text, waits_text(game, seat)]))

def waits_text(game: Round, seat: int) -> str:
    me = game.players[seat]
    if len(me.hand) % 3 == 1 and (waits := game.waits(me)):
        return f"听 {tiles_text(game.rule, waits)}"
    return ""

def hints_text(game: Round, seat: int, options: list[Option]) -> str:
    """轮到自己打牌时的听牌提示：打哪些牌能听牌，听什么，各剩几张。听的牌一样的写在一行。
    只算看得见的牌。张数随机的规则不知道一共有几张，改写已经出现几张。"""
    rule, me, seen = game.rule, game.players[seat], game.seen(seat)
    groups: dict[tuple, list[Kind]] = {}
    for kind in dict.fromkeys(t.kind for o in options if is_plain_discard(o) for t in option_tiles(o)):
        if waits := game.waits(me, without=kind):
            groups.setdefault(tuple(sorted(waits, key=lambda k: k.idx)), []).append(kind)
    lines = []
    for waits, kinds in groups.items():
        count = {k: seen[k] if game.uncertain else max(0, game.copies[k] - seen[k]) for k in waits}
        each = [f"{tiles_text(rule, [k])}{'出现' if game.uncertain else '剩'}{n}张" for k, n in count.items()]
        text = "、".join(each) if len(each) <= MAX_WAITS else f"{tiles_text(rule, waits)}，{len(waits)}种"
        total = f"，共{sum(count.values())}张" if len(each) > 1 and not game.uncertain else ""
        lines.append(f"打{tiles_text(rule, kinds)}：听 {text}{total}")
    return "\n".join(["【听牌提示】" + "（出现：看得见的张数）" * game.uncertain] + lines) if lines else ""

def event_text(game: Round, names: list[str], event: tuple, viewer: int | None = None) -> str:
    """把一个公开事件写成一行。viewer 是看的人，None 为旁观者。"""
    kind, seat, *args = event
    if kind == "补花":
        return f"{names[seat]} 补花{args[0].name}"
    if kind == "win":
        return "" # 和牌的详细内容在一局结束时一起显示
    option, src = args
    name = option.action.name
    if is_win(option):
        tile = f" {tiles_text(game.rule, [option.claimed])}" if option.claimed else ""
        return f"{names[seat]} {name}{tile}" + (f"（{names[src]}打出）" if src is not None else "") + "！"
    text = f"{names[seat]} {name}"
    if isinstance(option.choice, list):
        text += f" {tiles_text(game.rule, option.choice)}"
    elif isinstance(option.choice, tuple):
        if isinstance(option.choice[1], list):
            if option.claimed is None and seat != viewer and game.setup("kan_hidden", False): # 扣着放的暗杠
                return text
            text += f" {tiles_text(game.rule, option.choice[1] + [option.claimed] * bool(option.claimed))}"
        else:
            text += f" {tiles_text(game.rule, [option.choice[2]])}"
    return text

def win_title(game: Round, names: list[str], win: tuple) -> str:
    seat, src, result = win
    how = "自摸" if src is None else f"荣和，{names[src]}放铳"
    return f"{names[seat]} {how}，和 {result.env['win'].name}"

def total_text(game: Round, result) -> str:
    units = game.rule.draw.sum or game.rule.units
    total = [f"{result.env[u]}{u}" for u in units if result.env.get(u)]
    if "日麻" not in game.rule.use: # 日麻的点数看各家的增减
        total.append(f"{result.total}分")
    return "合计 " + " ".join(total)

def win_text(game: Round, names: list[str], win: tuple) -> str:
    seat, _, result = win
    me = game.players[seat]
    return "\n".join([win_title(game, names, win),
        f"{tiles_text(game.rule, me.hand)}" + ("　副露 " + " ".join(tiles_text(game.rule, m.tiles) for m in me.melds) if me.melds else ""),
        "、".join(f"{name} {value_text(value)}" for name, value in result.yaku) or "没有番种", total_text(game, result)])

def end_details(game: Round) -> tuple[list[Kind], list[int]]:
    """一局结束时另外要亮的牌：(里宝牌指示牌, 流局时听牌的座位)"""
    ura: list[Kind] = []
    if game.dora and game.rule.chosen.get("里宝", True) and any({"立直", "两立直"} & set(game.players[w[0]].flags) for w in game.wins):
        ura = [t.kind for t in game.dora[len(game.dora) // 2:][:game.revealed]]
    ready: list[int] = []
    if not game.wins and game.over == "荒牌" and {"日麻", "川麻"} & set(game.rule.use): # 这两种规则流局时听牌的人要亮牌
        ready = [p.seat for p in game.players if not p.left and game.waits(p)]
    return ura, ready

def hidden_kans(game: Round) -> list[tuple[int, list]]:
    """扣着放的暗杠，一局结束时亮出：[(座位, 牌)]。和牌的人的副露已经显示了，不算。"""
    if not game.setup("kan_hidden", False):
        return []
    won = {w[0] for w in game.wins}
    return [(p.seat, m.tiles) for p in game.players if p.seat not in won for m in p.melds if not m.open]

def end_title(game: Round, names: list[str]) -> str:
    """结算图上面的文字。"""
    return "\n".join([f"—— {round_name(game)}结束 ——"] + ([win_title(game, names, win) for win in game.wins] or [f"流局：{game.over}"]))

def end_text(game: Round, names: list[str], before: list[int]) -> str:
    """一局结束时的结算。"""
    ura, ready = end_details(game)
    lines = [f"—— {round_name(game)}结束 ——"]
    lines += [win_text(game, names, win) for win in game.wins]
    if not game.wins:
        lines.append(f"流局：{game.over}")
    lines += [f"{names[i]} 听牌 {tiles_text(game.rule, game.players[i].hand)}" for i in ready]
    lines += [f"{names[i]} 的暗杠 {tiles_text(game.rule, tiles)}" for i, tiles in hidden_kans(game)]
    if ura:
        lines.append(f"里宝牌指示牌 {tiles_text(game.rule, ura, False)}")
    for p, old in zip(game.players, before):
        lines.append(f"{names[p.seat]} {old} → {p.score}（{p.score - old:+}）")
    return "\n".join(lines)

def final_text(match: Match, names: list[str]) -> str:
    players = sorted(match.rounds[-1].players, key=lambda p: (-p.score, p.seat))
    return "\n".join(["对局结束"] + [f"第{i}名 {names[p.seat]} {p.score}" for i, p in enumerate(players, 1)])

def options_text(rule: Rule, chosen_only: bool = False) -> str:
    """一个规则的全部选项和现在的值。"""
    if chosen_only and rule.default: # 有名字的规则只写改了哪些
        changed = [f"{c.name}={show_value(rule.chosen[c.name])}" for c in rule.options.values() if rule.chosen[c.name] != c.values[0]]
        return rule.default + ("，改了：" + " ".join(changed) if changed else "")
    if chosen_only:
        return " ".join(f"{k}={show_value(v)}" for k, v in rule.chosen.items())
    return "\n".join(f"{c.name} = {show_value(rule.chosen[c.name])}（可选 {' '.join(map(show_value, c.values))}）：{c.doc}"
        for c in rule.options.values()) or "这个规则没有选项。"

# ---- 选项（一次询问里能做的事）----
def option_tiles(option: Option) -> list:
    """执行这个选项时从手里拿出来的牌。"""
    if isinstance(option.choice, list):
        return option.choice
    if isinstance(option.choice, tuple):
        return option.choice[1] if isinstance(option.choice[1], list) else [option.choice[2]]
    return []

def meld_size(option: Option) -> int:
    "鸣牌以后这一组有几张"
    return len(option_tiles(option)) + bool(option.claimed)

def split_size(text: str) -> tuple[str, int]:
    "拿出最后的「5张」，没有就是 0"
    m = re.search(r"(?<=\D)(\d+)张$", text)
    return (text[:m.start()], int(m[1])) if m else (text, 0)

def is_plain_discard(option: Option) -> bool:
    return option.action.name == "打"

def option_labels(rule: Rule, options: list[Option], show: Callable[[Rule, Iterable], str] = tiles_text) -> list[str]:
    """每个选项的文字。同一种牌既能手切又能摸切时写明是哪一种，如 手切5m、立直摸切5m；能选杠几张时写明张数，如 暗杠5m5张。"""
    sizes: dict = {}
    for o in options:
        if isinstance(o.choice, tuple) and isinstance(o.choice[1], list):
            sizes.setdefault((o.action.name, frozenset(t.kind for t in o.choice[1])), set()).add(meld_size(o))
    many = lambda o: isinstance(o.choice, tuple) and isinstance(o.choice[1], list) and len(sizes[o.action.name, frozenset(t.kind for t in o.choice[1])]) > 1
    labels = [option_label(rule, o, show, size=many(o)) for o in options]
    count = Counter(labels)
    return [option_label(rule, o, show, "摸切" if o.drawn else "手切") if count[label] > 1 and isinstance(o.choice, list) and len(o.choice) == 1
        else label for o, label in zip(options, labels)]

def option_label(rule: Rule, option: Option, show: Callable[[Rule, Iterable], str] = tiles_text, cut: str = "", size: bool = False) -> str:
    """show 是牌的写法。默认的写法可以直接当作出牌的文字发送。size: 一样的牌只写一次，后面写张数。"""
    tiles = option_tiles(option)
    if size:
        once = list({(t.kind, t.marks): t for t in tiles}.values())
        return f"{option.action.name}{show(rule, once)}{meld_size(option)}张"
    if is_win(option):
        return option.action.name
    if isinstance(option.choice, str): # 定缺
        return option.action.name + rule.suits[option.choice].label
    text = cut + show(rule, tiles)
    if is_plain_discard(option):
        return text
    return option.action.name + (text if tiles else "")

def group_options(options: list[Option]) -> dict[str, list[int]]:
    """按行动分组：{行动名: [序号]}"""
    groups: dict[str, list[int]] = {}
    for i, option in enumerate(options):
        groups.setdefault(option.action.name, []).append(i)
    return groups

def prompt_text(rule: Rule, ask: Ask, options: list[Option]) -> str:
    """告诉玩家现在能做什么，每一项都是可以直接发送的文字。"""
    parts, labels = [], option_labels(rule, options)
    for name, indices in group_options(options).items():
        if name == "打":
            other = next((f"；手里也有一张，要打手里的就发 {labels[i]}" for i in indices if labels[i].startswith("手切")), "")
            parts.append(f"打牌（直接发牌名，如 {option_label(rule, options[indices[-1]])}{other}）")
        elif len(indices) > 6:
            tiles = option_tiles(options[indices[0]])
            parts.append(f"{name}（后面写{'' if len(tiles) == 1 else f' {len(tiles)} 张'}牌，如 {option_label(rule, options[indices[0]])}）")
        else:
            parts += [labels[i] for i in indices]
    if ask.window != "turn" and ask.src >= 0:
        parts.append("过")
    return "可以：" + "、".join(parts)

PASS_WORDS = {"过", "pass", "不要", "不鸣", "跳过"}
WIN_WORDS = {"和", "胡", "和牌", "胡牌", "荣", "荣和", "自摸", "点炮", "ron", "tsumo"}
MARK_WORDS = {"赤": "赤", "红": "赤"}

def split_cut(text: str) -> tuple[str, str]:
    "拿出「手切」「摸切」，没有就是空的"
    cut = next((word for word in ("手切", "摸切") if word in text), "")
    return text.replace(cut, "", 1), cut

class NotMove(Exception):
    "这句话不是出牌，当作聊天"
class BadMove(Exception):
    "看得出想做什么，但是做不了，内容是告诉玩家的话"

def split_marks(text: str) -> tuple[str, list[str]]:
    "从牌名里拿出赤等标记"
    marks = [MARK_WORDS[c] for c in text if c in MARK_WORDS]
    return "".join(c for c in text if c not in MARK_WORDS), marks

def find_tiles(rule: Rule, text: str, suit: str | None) -> list[Kind]:
    """牌名转牌种，也认 5万、东、46（花色由打出的牌决定）。"""
    for s in rule.suits.values():
        if s.numeric and s.label:
            text = text.replace(s.label, s.key)
    if suit and re.fullmatch(r"(\d|\(-?\d+\))+", text):
        text += suit
    return parse_tiles(rule, text)

def parse_move(rule: Rule, ask: Ask, options: list[Option], text: str) -> int | None:
    """玩家发的文字对应哪个选项，返回序号，None 是过。看不懂时抛出 NotMove 或 BadMove。"""
    text, cut = split_cut(halfwidth(text).replace(" ", ""))
    text, size = split_size(text)
    can_pass = ask.window != "turn" and ask.src >= 0
    if text.lower() in PASS_WORDS:
        if can_pass:
            return None
        raise BadMove("现在轮到你行动，不能过。")
    if text.lower() in WIN_WORDS:
        wins = [i for i, o in enumerate(options) if is_win(o)]
        if wins:
            return wins[0]
        raise BadMove("现在不能和牌。")
    labels = option_labels(rule, options)
    names = sorted({o.action.name for o in options}, key=len, reverse=True)
    if name := next((n for n in names if text.startswith(n)), None):
        rest, some = text[len(name):], [i for i, o in enumerate(options) if o.action.name == name]
    elif text.startswith("杠"): # 不用区分暗杠、加杠和大明杠
        rest, some = text[1:], [i for i, o in enumerate(options) if o.action.name.endswith("杠")]
        if not some:
            raise BadMove("现在不能杠。")
    else:
        action = next((a for a in sorted(rule.actions, key=len, reverse=True) if text.startswith(a)), None)
        if action and action != "打":
            raise BadMove(f"现在不能{action}。")
        rest = text.removeprefix("打")
        try:
            if rest or not cut: # 只说「摸切」也可以
                find_tiles(rule, split_marks(rest)[0], None)
        except (RuleError, IndexError):
            raise NotMove from None
        some = [i for i, o in enumerate(options) if is_plain_discard(o)]
        if not some: # 不当作聊天，免得把手里的牌转发出去
            raise BadMove("现在不能打牌。想聊天请在前面加一个 ' 。")
    if cut:
        some = [i for i in some if options[i].drawn == (cut == "摸切")]
        if not some:
            raise BadMove(f"现在不能{cut}。")
    if size:
        some = [i for i in some if meld_size(options[i]) == size and isinstance(options[i].choice, tuple)] or some
    if not rest:
        if len({option_label(rule, options[i]) for i in some}) == 1:
            return max(some, key=lambda i: options[i].drawn)
        raise BadMove("有几种选法，请写明是哪一种：" + "、".join(labels[i] for i in some[:12]))
    claimed = ask.tiles[0].kind if ask.tiles else None
    if some and isinstance(options[some[0]].choice, str):
        hit = [i for i in some if rest in (options[i].choice, rule.suits[options[i].choice].label)]
        if not hit:
            raise BadMove("请写花色，如 " + option_label(rule, options[some[0]]))
        return hit[0]
    rest, marks = split_marks(rest)
    try:
        tiles = Counter(find_tiles(rule, rest, claimed.suit if claimed else None))
    except (RuleError, IndexError) as e:
        if not re.search(r"\d", rest): # 打得不错、吃饭去了
            raise NotMove from None
        raise BadMove(f"看不懂要用哪几张牌：{e}") from None
    hit = []
    for i in some:
        own = option_tiles(options[i])
        kinds = Counter(t.kind for t in own)
        # 吃46、吃456、碰、杠5m、杠5555m 都可以
        whole = kinds + Counter([claimed] if claimed else [])
        if tiles in (kinds, whole) or (len(tiles) == 1 or size) and set(tiles) == set(kinds) and len(kinds) == 1 and len(own) > 1:
            hit.append(i)
    if len({meld_size(options[i]) for i in hit if isinstance(options[i].choice, tuple)}) > 1: # 能杠几张不止一种
        exact = [i for i in hit if meld_size(options[i]) == sum(tiles.values())]
        if not exact or sum(tiles.values()) == 1:
            raise BadMove("有几种选法，请写明是哪一种：" + "、".join(labels[i] for i in hit[:12]))
        hit = exact
    if not hit:
        raise BadMove("没有这种选法，可以：" + "、".join(labels[i] for i in some[:14]))
    # 只差赤牌等标记：写了标记就用有标记的，没写就用没有标记的
    count = lambda i: sum(len(t.marks) for t in option_tiles(options[i]))
    if marks:
        hit = [i for i in hit if count(i) >= len(marks)] or hit
    return min(hit, key=lambda i: (count(i), not options[i].drawn)) # 没写明时算摸切

# ---- 电脑玩家 ----
def ai_answer(strategy: str, game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    """strategy 是 AIS 里的名字，写在 config.toml 的 ai。不能照做时按简单的打法选。"""
    return AIS[strategy](game, seat, options, ask)

def ai_draw_discard(game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    """摸什么打什么，不鸣牌也不和牌。"""
    if ask.window != "turn" and ask.src >= 0:
        return None
    for i, option in enumerate(options):
        if is_plain_discard(option) and option.drawn:
            return i
    return ai_simple(game, seat, options, ask)

def ai_simple(game: Round, seat: int, options: list[Option], ask: Ask) -> int | None:
    """能和就和，能立直就立直，不鸣牌，打出最孤立的牌。"""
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

AIS = {"摸切": ai_draw_discard, "简单": ai_simple}
