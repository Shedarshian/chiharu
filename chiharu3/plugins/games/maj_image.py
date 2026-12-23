"""麻将的图片：牌局图和结算图。先在牌局停着的时候用 board_scene / result_scene 取出要画的内容，再用 draw_board / draw_result 画，
后一步比较慢，可以放到别的线程里。牌局图只用 Round.view 给出的内容，不会画出看图的人不该知道的牌。

牌面图片在 maj_tiles 里，自己的图放在 data/games/maj/tiles。规则文件的 [画图] 可以改画法，都不写也能画。
"""
import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from io import BytesIO
from math import ceil
from pathlib import Path
from nonebot.log import logger
from PIL import Image, ImageChops, ImageDraw, ImageFont
from ..helper.maj_config import DATA
from ..helper.majdsl import Round
from ..helper.majdsl.engine import Tile
from ..helper.majdsl.expr import Env, ExprError
from ..helper.majdsl.rule import COLORS, Kind, Rule
from ..helper.majdsl.score import Block
from .maj_text import hidden_kans, round_name, total_text, value_text, win_title, wind_name

FOLDERS = [DATA / "tiles", Path(__file__).parent / "maj_tiles"]
FONTS = ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "PingFang.ttc", "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc", "wqy-zenhei.ttc")
TABLE, PANEL = "#23483f", "#1d2630"
WHITE, GRAY, YELLOW, BLUE, ORANGE, GREEN, RED = "#ffffff", "#c9d3dc", "#ffd34d", "#7fd8ff", "#ffb14d", "#7fe08a", "#ff9a8a"
BACK = "背面"
SIZE = 1000 # 牌桌的边长
CENTER, HALF = SIZE // 2, 125 # 中央方块的中心和半边长
EDGE = 15 # 手牌离桌边多远
FRAME = 12 # 边框的粗细
MUTE = 34 # 关闭鸣牌的符号的边长
RED_FRAME, BLUE_FRAME = "#ff3b30", "#2f8cff" # 轮到打牌、轮到鸣牌
CORNER = 70 # 四个角留空，免得相邻两家的牌碰到
RIVER_TILE, HAND_TILE, SIDE_TILE, OWN_TILE, OWN_MELD = 40, 34, 26, 62, 46 # 各处牌的宽度
RIVER_ROWS = 4
WALL_TILE, WALL_SPACE, WALL_Y = 30, 660, 872 # 牌山的牌宽、一边最长多少、上沿的位置
THICK = 5 # 牌山下面一张露出多少
WALL_GAP = 14 # 杠过以后王牌和牌山断开多少

# ---- 在别的线程里画 ----
_painter = ThreadPoolExecutor(1, "maj_image") # 只用一个线程，字体和牌面的缓存不会同时被改
async def paint(draw: Callable[..., bytes], scene: Callable[..., "Scene"], *args) -> bytes | None:
    """paint(draw_board, board_scene, …)。画不出来时返回 None，这时改用文字。"""
    try:
        return await asyncio.get_running_loop().run_in_executor(_painter, draw, scene(*args))
    except Exception as e: # 缺字体、图片损坏等，不能让牌局停下来
        logger.opt(exception=e).error("麻将的图片画不出来，改用文字")
        return None

# ---- 文字和牌面 ----
_fonts: dict[int, ImageFont.FreeTypeFont] = {}
_font_name = ""
def font(size: int) -> ImageFont.FreeTypeFont:
    global _font_name
    if size not in _fonts:
        for name in [_font_name] if _font_name else FONTS:
            try:
                _fonts[size] = ImageFont.truetype(name, size)
                _font_name = name
                break
            except OSError:
                continue
        else:
            raise OSError("找不到中文字体：" + "、".join(FONTS))
    return _fonts[size]

def color_of(name: str) -> str:
    return "#" + COLORS.get(name, name)

def write(image: Image.Image, xy: tuple[float, float], text: str, size: int, color: str = WHITE, anchor: str = "la", width: float = 0) -> float:
    """写一行字，返回宽度。放不进 width 时先缩小，缩到一半还不行就截断。"""
    smallest = max(10, size // 2)
    while width and size > smallest and font(size).getlength(text) > width:
        size -= 1
    if width and font(size).getlength(text) > width:
        while text and font(size).getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    ImageDraw.Draw(image).text(xy, text, color, font(size), anchor)
    return font(size).getlength(text)

@dataclass(frozen=True)
class Look:
    """一张牌怎么画"""
    sideways: bool = False
    dark: bool = False
    corner: str = "" # 左上角色块的颜色
    outline: bool = False
    tint: str = "" # 整张牌染上的颜色
    crossed: bool = False # 已经被摸走的指示牌：变暗，画一条红线

class Faces:
    """一种规则的牌面，画过的留着重复使用。"""
    def __init__(self, rule: Rule):
        self.rule = rule
        self.bases: dict[tuple, Image.Image] = {}
        self.cache: dict[tuple, Image.Image] = {}
    def find(self, folder: str, name: str) -> Image.Image | None:
        for path in [p / folder / f"{name}.png" for p in FOLDERS if folder] + [p / f"{name}.png" for p in FOLDERS]:
            if path.exists():
                return Image.open(path).convert("RGBA").resize((150, 200))
        return None
    def base(self, kind: Kind | None, marks: tuple[str, ...]) -> Image.Image:
        if (key := (kind, marks)) not in self.bases:
            self.bases[key] = self.make(kind, marks)
        return self.bases[key]
    def make(self, kind: Kind | None, marks: tuple[str, ...]) -> Image.Image:
        if kind is None:
            return self.find("", BACK) or Image.new("RGBA", (150, 200), "#d98a2b")
        draw = self.rule.draw
        how, value = draw.tile.get(kind.suit, ("图", ""))
        folder, image = value if how == "图" else "", None
        name = f"{kind.rank}{kind.suit}" if self.rule.suits[kind.suit].numeric else kind.name
        left = list(marks)
        for mark in marks: # 如 赤5m.png
            spec = draw.mark.get(mark, ("图", mark))
            if image is None and spec[0] == "图" and (image := self.find(folder, spec[1] + name)):
                left.remove(mark)
        if image is None and how == "图":
            image = self.find(folder, name) or (self.find(folder, "小丑") if kind.idx in self.rule.wild else None)
        if image is None:
            image = self.text_face(kind, color_of(value) if how == "文字" else "#000000")
        for i, mark in enumerate(left): # 没有专门图片的标记写在右上角
            spec = draw.mark.get(mark, ("", ""))
            word, color = spec[1:] if spec[0] == "角标" else (mark, "红")
            write(image, (142, 6 + 34 * i), word, 32, color_of(color), "ra", 80)
        return image
    def text_face(self, kind: Kind, color: str) -> Image.Image:
        image = self.find("", "白") or Image.new("RGBA", (150, 200), "#f5f0eb")
        suit = self.rule.suits[kind.suit]
        if suit.numeric:
            write(image, (75, 65), str(kind.rank), 84, color, "mm", 126)
            write(image, (75, 142), suit.label, 64, color_of("红"), "mm", 126)
        elif len(kind.name) == 2:
            for i, char in enumerate(kind.name):
                write(image, (75, 58 + 84 * i), char, 80, color, "mm")
        else:
            write(image, (75, 100), kind.name, 104, color, "mm", 130)
        return image
    def get(self, tile: Tile | Kind | None, width: int, look: Look = Look()) -> Image.Image:
        """tile 为 None 是牌背"""
        kind, marks = (tile.kind, tuple(sorted(tile.marks))) if isinstance(tile, Tile) else (tile, ())
        key = (kind, marks, width, look)
        if key not in self.cache:
            image = self.base(kind, marks).copy()
            if look.tint:
                alpha, color = image.getchannel("A"), Image.new("RGB", image.size, color_of(look.tint))
                image = Image.blend(image.convert("RGB"), ImageChops.multiply(image.convert("RGB"), color), 0.6).convert("RGBA")
                image.putalpha(alpha)
            if look.corner:
                ImageDraw.Draw(image).polygon([(0, 0), (56, 0), (0, 56)], color_of(look.corner))
                image.putalpha(Image.composite(image.getchannel("A"), Image.new("L", image.size), self.base(kind, marks).getchannel("A")))
            if look.dark or look.crossed:
                alpha = image.getchannel("A")
                image = image.convert("RGB").point(lambda v: int(v * 0.7)).convert("RGBA")
                image.putalpha(alpha)
            image = image.resize((width, height_of(width)), Image.Resampling.LANCZOS)
            if look.crossed:
                line = Image.new("RGBA", (width * 4, height_of(width) * 4)) # 放大四倍再缩小，斜线才平滑
                ImageDraw.Draw(line).line((width * 0.5, line.height - width * 0.5, line.width - width * 0.5, width * 0.5), "#ff3b30", max(10, width // 2))
                image.alpha_composite(line.resize(image.size, Image.Resampling.LANCZOS))
            if look.outline:
                ImageDraw.Draw(image).rounded_rectangle((0, 0, image.width - 1, image.height - 1), width // 8, outline=YELLOW, width=3)
            if look.sideways:
                image = image.transpose(Image.Transpose.ROTATE_90)
            self.cache[key] = image
        return self.cache[key]

def height_of(width: int) -> int:
    return round(width * 4 / 3)

_faces: dict[int, Faces] = {}
def faces_of(rule: Rule) -> Faces:
    if (faces := _faces.get(id(rule))) is None or faces.rule is not rule:
        faces = _faces[id(rule)] = Faces(rule)
    return faces

# ---- 副露 ----
@dataclass
class Column:
    """副露里的一列。牌从下往上叠，再多也只在这一处往上。"""
    tiles: list
    sideways: bool = False
    over: bool = False # 不占位置，横着叠在整组副露中间的上面
    def width(self, tile: int) -> int:
        return 0 if self.over else (height_of(tile) if self.sideways else tile) + 1
    def height(self, tile: int) -> int:
        return (height_of(tile) + 1) * self.over + (len(self.tiles) * (tile + 1) if self.sideways else height_of(tile))

def meld_columns(meld: dict, place: int, stacked: bool) -> list[Column]:
    """place 是鸣来的牌出自哪一边：1 下家、2 对家、3 上家。"""
    tiles = sorted(meld["tiles"], key=lambda t: t.kind.idx)
    if meld["hidden"]:
        return [Column([None]) for _ in range(meld["hidden"])]
    claimed = next((t for t in tiles if t is meld["claimed"]), None)
    added = [t for t in meld["added"] if any(t is x for x in tiles)]
    if claimed is None:
        tiles = [t for t in tiles if not any(t is a for a in added)]
        above = [Column(added, True, True)] if stacked and added else [Column([t], True) for t in added]
        if meld["open"] or len(tiles) < 3:
            return [Column([t]) for t in tiles] + above
        tiles.sort(key=lambda t: len(t.marks)) # 两头扣着，有标记的放中间
        return [Column([None])] + [Column([t]) for t in tiles[2:]] + [Column([None])] + above
    columns = [Column([t]) for t in tiles if t is not claimed and not any(t is a for a in added)]
    pile = [claimed, *added]
    middle = [Column(pile, True)] if stacked else [Column([t], True) for t in pile]
    at = {3: 0, 1: len(columns)}.get(place, min(1, len(columns)))
    return columns[:at] + middle + columns[at:]

# ---- 要画的内容 ----
@dataclass
class Scene:
    """画一张牌局图需要的全部内容，取出来以后和牌局无关。"""
    faces: Faces
    view: dict
    names: list[str]
    title: str
    info: str
    winds: list[str]
    labels: list[str] # 名字旁边的状态
    active: set[int] # 轮到的座位
    latest: Tile | None # 最后打出的牌，画上框
    corners: dict[Kind, str]
    tints: dict[Kind, str]
    melds: dict[int, list[list[Column]]] = field(default_factory=dict)
    frame: str = "" # 整张图的边框颜色，空的是没有
    mute: bool = False # 看的人关闭了鸣牌，在他的名字旁边画打斜线的「鸣」

def place_of(seat: int, viewer: int, count: int) -> int:
    """seat 在 viewer 的哪一边：0 自己、1 右、2 对面、3 左。五个人以上不分左右。"""
    turn = (seat - viewer) % count
    return {2: (0, 2), 3: (0, 1, 3), 4: (0, 1, 2, 3)}[count][turn] if count <= 4 else 0 if turn == 0 else 2

def draw_env(game: Round, view: dict, viewer: int | None) -> Env:
    """[画图] 里的表达式能看到的东西，全部是公开信息。"""
    wild = {i[0] if isinstance(i, tuple) else i for i in game.wild(None if viewer is None else game.players[viewer])}
    begin = {"passed": 0, "honba": 0, **game.begin["vars"]}
    seen = game.seen(viewer)
    return Env(game.rule, None, seat=viewer, seen=lambda kind: seen[kind], indicators=view["indicators"], wall=view["wall"], pot=view["pot"], dealer=view["dealer"],
        turns=view["turns"], scores=[p["score"] for p in view["players"]], wildkinds=[k for k in game.rule.kinds if k.idx in wild],
        plus=game.plus, 叠放="叠放", 并排="并排", passed=begin["passed"], honba=begin["honba"])

def evaluate(expression, env: Env, default, **names):
    """画法写错时用默认的画法，不能让牌局停下来。"""
    env = Env(env.rule, env.lazy, **{k: v for k, v in env.items() if k not in ("__builtins__", *env.rule.defs)})
    env.update(names)
    try:
        return expression(env)
    except ExprError as e:
        logger.warning(f"麻将规则「{env.rule.name}」的 [画图]：{e}")
        return default

def corners_of(game: Round, env: Env) -> dict[Kind, str]:
    corners = {k: "绿" for k in env["wildkinds"] if k.idx not in game.rule.wild} # 本来就是百搭的牌不用标
    for _, condition, color in game.rule.draw.corner:
        for kind in game.rule.kinds:
            if evaluate(condition, env, False, t=kind):
                corners[kind] = color
    return corners

def tints_of(game: Round, env: Env) -> dict[Kind, str]:
    return {kind: color for _, condition, color in game.rule.draw.tint for kind in game.rule.kinds if evaluate(condition, env, False, t=kind)}

def columns_of(game: Round, env: Env, owner: int, melds: list[dict]) -> list[list[Column]]:
    out = []
    for m in melds:
        stacked = True
        if game.rule.draw.stack and m["added"]:
            block = Block(m["type"], tuple(sorted(t.kind for t in m["tiles"])), m["open"], True, via=m["via"], src=m["src"], path=m["path"])
            stacked = evaluate(game.rule.draw.stack, env, "叠放", b=block) == "叠放"
        out.append(meld_columns(m, place_of(m["src"], owner, game.n) if m["src"] >= 0 else 0, stacked))
    return out

def label_of(game: Round, player: dict) -> str:
    shown = game.rule.draw.label if game.rule.draw.label is not None else game.public
    suits = game.rule.suits
    words = [f for f in player["flags"] if f in shown]
    words += [f"{k}{suits[v].label if v in suits else v}" for k, v in player["vars"].items() if k in shown and k in game.public]
    return " ".join(words + ["已和牌"] * player["left"])

def last_discard(game: Round) -> Tile | None:
    for kind, seat, *args in reversed(game.events):
        if kind == "act" and isinstance(args[0].choice, list) and args[0].action.window == "turn":
            return game.players[seat].casts[-1].tile
    return None

def board_scene(game: Round, names: list[str], viewer: int | None = None, active: set[int] | None = None, frame: str = "",
        mute: bool = False) -> Scene:
    """viewer 是看的人，None 为旁观者。active 是轮到的座位。frame 是边框的颜色。mute 是看的人关闭了鸣牌。"""
    view = game.view(viewer)
    env = draw_env(game, view, viewer)
    center = game.rule.draw.center or ["余牌", *["供托"] * bool(view["pot"]), "指示牌"]
    parts = []
    for item in center:
        match item:
            case "余牌": parts.append(f"余牌 {view['wall']}")
            case "供托": parts.append(f"供托 {view['pot']}")
            case (text, expression): parts.append(f"{text} {evaluate(expression, env, '?')}")
    if "指示牌" not in center:
        view["slots"] = 0
    return Scene(faces_of(game.rule), view, list(names), round_name(game), "　".join(parts), [wind_name(game, i) for i in range(game.n)],
        [label_of(game, p) for p in view["players"]], active or set(), last_discard(game), corners_of(game, env), tints_of(game, env),
        {p["seat"]: columns_of(game, env, p["seat"], p["melds"]) for p in view["players"]}, frame, mute)

# ---- 牌局图 ----
class Sheet:
    """在一张图上摆牌。"""
    def __init__(self, scene: Scene, size: tuple[int, int], color=(0, 0, 0, 0)):
        self.scene, self.image = scene, Image.new("RGBA", size, color)
    def put(self, tile, x: float, y: float, width: int, **look):
        """x、y 是左上角"""
        if tile is not None:
            kind = tile.kind if isinstance(tile, Tile) else tile
            look = dict(corner=self.scene.corners.get(kind, ""), tint=self.scene.tints.get(kind, "")) | look
        image = self.scene.faces.get(tile, width, Look(**look))
        self.image.alpha_composite(image, (max(0, round(x)), max(0, round(y))))
    def melds(self, melds: list[list[Column]], right: float, bottom: float, width: int) -> float:
        """从右往左摆副露，先鸣的在最右边。返回左边界。叠得再高也往上画，挡住别的东西没有关系；整张图都放不下时才叠得密一些。"""
        for columns in melds:
            end = right
            for column in reversed(columns):
                right -= column.width(width)
                tall = width if column.sideways else height_of(width)
                x, low = right, bottom - tall
                if column.over: # 总在最后一项，这时还没有往左走
                    x, low = end - (sum(c.width(width) for c in columns) + height_of(width)) / 2, low - height_of(width) - 1
                step = min(width + 1, low / max(1, len(column.tiles) - 1))
                for i, tile in enumerate(column.tiles):
                    self.put(tile, x, low - i * step, width, sideways=column.sideways)
            right -= width / 3
        return right

def melds_width(melds: list[list[Column]], width: int) -> float:
    return sum(sum(c.width(width) for c in columns) + width / 3 for columns in melds)

def melds_height(melds: list[list[Column]], width: int) -> int:
    return max((c.height(width) for columns in melds for c in columns), default=0)

def fit(width: int, limit: float, measure) -> int:
    """最大的不超过 width 的牌宽，使 measure(牌宽) 不超过 limit"""
    while width > 8 and measure(width) > limit:
        width -= 1
    return width

def river_looks(casts: list) -> list[tuple]:
    """留在牌河里的牌和是否横放。宣言牌被拿走时，下一张代替它横放。"""
    out, pending = [], False
    for cast in casts:
        pending = pending or cast.declare
        if cast.taken is None:
            out.append((cast, pending))
            pending = False
    return out

def draw_river(sheet: Sheet, player: dict, x: float, y: float, space: float, per_row: int, rows: int, tile: int):
    """牌多时先加行，再缩小。space 是宽度，rows 是最多几行。"""
    casts = river_looks(player["casts"])
    room = rows * (height_of(tile) + 3)
    tile = fit(tile, space, lambda w: per_row * (w + 2))
    while per_row * rows < len(casts):
        per_row += 1
        tile = fit(tile, space, lambda w: per_row * (w + 2))
        rows = max(rows, int(room // (height_of(tile) + 3)))
    for i, (cast, sideways) in enumerate(casts):
        if i % per_row == 0:
            left = x
        look = dict(dark=cast.drawn, sideways=sideways, outline=cast.tile is sheet.scene.latest)
        high = height_of(tile)
        sheet.put(cast.tile, left, y + i // per_row * (high + 3) + (high - tile if sideways else 0), tile, **look)
        left += (high if sideways else tile) + 2

def side_tiles(player: dict) -> list[tuple]:
    """亮在一边的牌，一样的合成一张：[(牌, 张数)]"""
    counts: dict = {}
    for t in player["side"]:
        counts.setdefault((t.kind, t.marks), [t, 0])[1] += 1
    return sorted(((t, n) for t, n in counts.values()), key=lambda x: x[0].kind.idx)

def draw_side(sheet: Sheet, player: dict, right: float, y: float, space: float) -> None:
    items = side_tiles(player)
    tile = fit(SIDE_TILE, space, lambda w: len(items) * (w + 2))
    x = right - len(items) * (tile + 2)
    for t, n in items:
        sheet.put(t, x, y, tile)
        if n > 1:
            write(sheet.image, (x + tile, y - 2), f"×{n}", 15, YELLOW, "rb")
        x += tile + 2

@dataclass
class Stack:
    """牌山上的一墩，tiles 从下往上，每项是 (翻开的牌种或 None, 是否已被摸走)"""
    x: float
    tiles: list

def wall_sides(ring: tuple) -> tuple[int, list[list[Stack]]]:
    """把牌山分到四边。返回牌宽和每边的墩，按座位 0 1 2 3 的顺序，都画成坐在下方的样子。"""
    count, opening, apart, stacks = ring
    sizes = [count // 4 + (i < count % 4) for i in (0, 2, 1, 3)] # 除不尽时对面两家一样多
    tile = fit(WALL_TILE, WALL_SPACE, lambda w: max(sizes) * w)
    spots = [(side, i) for side in (0, 3, 2, 1) for i in range(sizes[side])] # 摸牌是顺时针，每边从自己的右手边开始
    border = min((i for i, cells in stacks.items() if any(dead for dead, *_ in cells)), default=None) # 王牌从这一墩开始
    sides: list[list[Stack]] = [[] for _ in range(4)]
    for i, cells in stacks.items():
        side, order = spots[(opening + i) % count]
        x = CENTER + sizes[side] * tile / 2 - (order + 1) * tile
        show = lambda some: [(kind, missing) for _, kind, missing in reversed(some)]
        if not apart or border is None or i < border or spots[(opening + border) % count][0] != side:
            sides[side].append(Stack(x, show(cells)))
            continue
        both = i == border and not cells[0][0] # 这一墩上面是牌山的最后一张，下面已经算王牌
        if both:
            sides[side].append(Stack(x, show(cells[:1])))
        split = not stacks[border][0][0]
        sides[side].append(Stack(x - WALL_GAP - tile * split, show(cells[1:] if both else cells)))
    return tile, sides

def draw_wall(scene: Scene, stacks: list[Stack], tile: int) -> Image.Image:
    sheet = Sheet(scene, (SIZE, SIZE))
    for stack in stacks:
        for level, (kind, missing) in enumerate(stack.tiles):
            sheet.put(kind, stack.x, WALL_Y + THICK * (1 - level), tile, crossed=missing)
    return sheet.image

def draw_strip(scene: Scene, player: dict, own: bool) -> Image.Image:
    """一家的牌河、手牌、副露，画成坐在下方的样子。own: 手牌另外画在桌子下面。"""
    sheet = Sheet(scene, (SIZE, SIZE))
    row, pair = scene.faces.rule.draw.row, len(scene.view["players"]) == 2
    if pair: # 两边没有人，牌河可以宽一倍
        draw_river(sheet, player, CENTER - 2 * HALF, CENTER + HALF + 10, 4 * HALF + 12, row * 2, RIVER_ROWS - 1, RIVER_TILE)
    else:
        draw_river(sheet, player, CENTER - HALF, CENTER + HALF + 10, 2 * HALF + 6, row, RIVER_ROWS, RIVER_TILE)
    left, right, bottom = CORNER, SIZE - CORNER, SIZE - EDGE
    melds = scene.melds[player["seat"]]
    if not own:
        hand = [None] * player["hidden"] + player["hand"] # 公开的牌画正面
        tile = fit(HAND_TILE, right - left, lambda w: len(hand) * (w + 2) + melds_width(melds, w))
        edge = sheet.melds(melds, right, bottom, tile)
        x = max(left, min(CENTER - len(hand) * (tile + 2) / 2, edge - len(hand) * (tile + 2)))
        for t in hand:
            sheet.put(t, x, bottom - height_of(tile), tile)
            x += tile + 2
    # 花牌放在自己右手边的内侧
    draw_side(sheet, player, WALL_Y - 6, 820 if pair else 768, 200)
    return sheet.image

def draw_own(scene: Scene, player: dict, limit: int) -> tuple[Image.Image, int]:
    """自己的手牌一行，放不下时缩小，超过 20 张时分两行。叠得高的副露会伸到上面的桌子上，最多 limit，返回图和伸出去的高度。"""
    hand = [t for t in player["hand"] if t is not player["drawn"]]
    drawn = player["drawn"]
    melds = scene.melds[player["seat"]]
    lines = [hand] if len(hand) <= 20 else [hand[:ceil(len(hand) / 2)], hand[ceil(len(hand) / 2):]]
    def measure(w: int) -> float:
        return len(lines[-1]) * (w + 2) + (w * 1.3 if drawn else 0) + 20 + melds_width(melds, round(w * OWN_MELD / OWN_TILE))
    tile = min(fit(OWN_TILE, SIZE - 40, measure), fit(OWN_TILE, SIZE - 40, lambda w: len(lines[0]) * (w + 2)))
    high = height_of(tile)
    small = round(tile * OWN_MELD / OWN_TILE)
    above = min(limit, max(0, melds_height(melds, small) - high * len(lines) - 5 * (len(lines) - 1) - 20))
    sheet = Sheet(scene, (SIZE, round(above + len(lines) * (high + 5) + 45)))
    for i, line in enumerate(lines):
        x, y = 20.0, 20 + above + i * (high + 5)
        for t in line:
            sheet.put(t, x, y, tile)
            x += tile + 2
    if drawn:
        sheet.put(drawn, x + tile * 0.3, y, tile)
    sheet.melds(melds, SIZE - 20, y + high, small)
    return sheet.image, above

def add_own(image: Image.Image, scene: Scene, player: dict) -> Image.Image:
    """把自己的手牌接在 image 下面。"""
    own, above = draw_own(scene, player, image.height)
    out = Image.new("RGBA", (SIZE, image.height + own.height - above), TABLE)
    out.alpha_composite(image)
    out.alpha_composite(own, (0, image.height - above))
    return out

def draw_center(sheet: Sheet, places: dict[int, int]):
    scene, image = sheet.scene, sheet.image
    ImageDraw.Draw(image).rounded_rectangle((CENTER - HALF, CENTER - HALF, CENTER + HALF, CENTER + HALF), 10, PANEL)
    for seat, place in places.items():
        x, y, room = {0: (CENTER, CENTER + HALF - 22, 230), 1: (CENTER + 62, CENTER - 74, 116), 2: (CENTER, CENTER - HALF + 20, 230), 3: (CENTER - 62, CENTER - 74, 116)}[place]
        wind, score = scene.winds[seat], str(scene.view["players"][seat]["score"])
        size = 22
        while size > 11 and font(size).getlength(f"{wind} {score}") > room:
            size -= 1
        x -= font(size).getlength(f"{wind} {score}") / 2
        x += write(image, (x, y), f"{wind} ", size, YELLOW if seat in scene.active else WHITE, "lm")
        write(image, (x, y), score, size, BLUE, "lm")
    write(image, (CENTER, CENTER - 32), scene.title, 30, WHITE, "mm", 230)
    write(image, (CENTER, CENTER - 2), scene.info, 17, GRAY, "mm", 236)
    draw_indicators(sheet, CENTER, CENTER + 18, 230)

def draw_indicators(sheet: Sheet, x: float, y: float, space: float, tiles: list | None = None, missing: list[bool] | None = None):
    "宝牌指示牌，没有翻开的画牌背。x 是中间。missing: 哪几张已经被摸走"
    if tiles is None:
        tiles, missing = sheet.scene.view["indicators"], sheet.scene.view["missing"]
    slots = max(sheet.scene.view["slots"], len(tiles)) if sheet.scene.view["slots"] else 0
    tile = fit(30, space, lambda w: slots * (w + 4))
    x -= slots * (tile + 4) / 2
    for i in range(slots):
        sheet.put(tiles[i] if i < len(tiles) else None, x, y, tile, crossed=bool(missing) and i < len(missing) and missing[i])
        x += tile + 4

def draw_board(scene: Scene) -> bytes:
    players, viewer = scene.view["players"], scene.view["seat"]
    if len(players) > 4:
        return draw_rows(scene)
    places = {p["seat"]: place_of(p["seat"], viewer or 0, len(players)) for p in players}
    sheet = Sheet(scene, (SIZE, SIZE), TABLE)
    turns = {1: Image.Transpose.ROTATE_90, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_270}
    tile, sides = wall_sides(scene.view["ring"])
    if tile > 8: # 牌太多时一圈放不下，就不画
        for i, stacks in enumerate(sides):
            place = (i - (viewer or 0) * (2 if len(players) == 2 else 1)) % 4
            strip = draw_wall(scene, stacks, tile)
            sheet.image.alpha_composite(strip.transpose(turns[place]) if place else strip)
    near, far = 128, 840
    for seat, place in places.items(): # 名字在自己左手边的内侧，字都是正的
        x, y, anchor = {0: (near, far, "lm"), 1: (SIZE - near, far, "rm"), 2: (SIZE - near, SIZE - far, "rm"), 3: (near, SIZE - far, "lm")}[place]
        write_name(sheet.image, x, y, scene, seat, anchor, 240)
    for p in players: # 叠得高的副露可以挡住牌山和名字
        strip = draw_strip(scene, p, p["seat"] == viewer)
        place = places[p["seat"]]
        sheet.image.alpha_composite(strip.transpose(turns[place]) if place else strip)
    draw_center(sheet, places)
    if viewer is None:
        return encode(sheet.image)
    table = SIZE - EDGE - height_of(HAND_TILE) # 自己的手牌单独画，桌上不用留位置
    return encode(add_frame(add_own(sheet.image.crop((0, 0, SIZE, table)), scene, players[viewer]), scene.frame))

def add_frame(image: Image.Image, color: str) -> Image.Image:
    """轮到这个人时的边框，画在图的最外面一圈，图的大小不变。"""
    if color:
        ImageDraw.Draw(image).rectangle((0, 0, image.width - 1, image.height - 1), outline=color, width=FRAME)
    return image

def write_name(image: Image.Image, x: float, y: float, scene: Scene, seat: int, anchor: str, width: float):
    label = scene.labels[seat]
    used = write(image, (x, y), scene.names[seat], 22, YELLOW if seat in scene.active else WHITE, anchor, width)
    if scene.mute and seat == scene.view["seat"]: # 自己的名字总在左下角，靠左写
        draw_mute(image, x + used + 10, y)
    if label: # 状态写在名字靠桌子中间的一侧
        write(image, (x, y + (-26 if y > SIZE / 2 else 26)), label, 19, ORANGE, anchor, width)

def draw_mute(image: Image.Image, x: float, y: float) -> int:
    """打斜线的「鸣」，表示关闭了鸣牌。x 是左边，y 是正中，返回宽度。"""
    half = MUTE // 2
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((x, y - half, x + MUTE, y + half), 6, PANEL, WHITE, 2)
    write(image, (x + half, y), "鸣", 24, WHITE, "mm")
    draw.line((x + 3, y + half - 3, x + MUTE - 3, y - half + 3), RED_FRAME, 4)
    return MUTE

def draw_rows(scene: Scene) -> bytes:
    """五个人以上：每家一段，从上到下按座位排。"""
    players, viewer = scene.view["players"], scene.view["seat"]
    block = 190
    sheet = Sheet(scene, (SIZE, 70 + block * len(players)), TABLE)
    x = 20 + write(sheet.image, (20, 32), f"{scene.title}　{scene.info}", 24, WHITE, "lm", 560)
    draw_indicators(sheet, x + 110, 12, 200)
    for i, p in enumerate(players):
        y = 70 + i * block
        seat = p["seat"]
        ImageDraw.Draw(sheet.image).line((20, y - 6, SIZE - 20, y - 6), PANEL, 2)
        color = YELLOW if seat in scene.active else WHITE
        x = 20 + write(sheet.image, (20, y + 14), f"{scene.winds[seat]} {scene.names[seat]}", 22, color, "lm", 300) + 16
        if scene.mute and seat == viewer:
            x += draw_mute(sheet.image, x - 6, y + 14) + 10
        x += write(sheet.image, (x, y + 14), str(p["score"]), 22, BLUE, "lm") + 16
        write(sheet.image, (x, y + 14), scene.labels[seat], 19, ORANGE, "lm", 200)
        draw_side(sheet, p, SIZE - 20, y, 300)
        draw_river(sheet, p, 20, y + 40, 440, 14, 3, 28)
        if seat != viewer:
            hand = [None] * bool(p["hidden"]) + p["hand"] # 地方小，牌背只画一张，旁边写张数
            tile = fit(30, 340, lambda w: len(hand) * (w + 1) + melds_width(scene.melds[seat], w))
            x = sheet.melds(scene.melds[seat], SIZE - 20, y + 170, tile) - len(hand) * (tile + 1)
            for j, t in enumerate(hand):
                sheet.put(t, x + j * (tile + 1), y + 170 - height_of(tile), tile)
            if p["hidden"]:
                write(sheet.image, (x - 6, y + 170 - height_of(tile) / 2), f"{p['hidden']}张", 20, WHITE, "rm")
    if viewer is None:
        return encode(sheet.image)
    return encode(add_frame(add_own(sheet.image, scene, players[viewer]), scene.frame))

def encode(image: Image.Image) -> bytes:
    """256 色的 PNG，比原来小很多，看不出差别。"""
    buffer = BytesIO()
    image.convert("RGB").quantize(256, Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(buffer, "PNG")
    return buffer.getvalue()

# ---- 结算图 ----
@dataclass
class Win:
    title: str
    hand: list
    tile: Tile | None # 和的那张
    melds: list[list[Column]]
    yaku: list[tuple[str, str]]
    total: str

@dataclass
class ResultScene(Scene):
    wins: list[Win] = field(default_factory=list)
    ura: list[Kind] = field(default_factory=list)
    ura_missing: list[bool] = field(default_factory=list)
    notes: list[tuple[str, list]] = field(default_factory=list) # 其他要亮出来的牌
    scores: list[tuple[str, str, int, int]] = field(default_factory=list) # 风、名字、原来、现在

def result_scene(game: Round, names: list[str], before: list[int], ura: list[Kind], ready: list[int]) -> ResultScene:
    """ura 是要翻的里宝牌指示牌，ready 是流局时要亮牌的座位，由 maj_text.end_details 给出。"""
    board = board_scene(game, names)
    env = draw_env(game, board.view, None)
    wins = []
    for win in game.wins:
        seat, _, result = win
        me = game.players[seat]
        tile = next((t for t in reversed(me.hand) if t.kind == result.env["win"]), None)
        view = next(p for p in board.view["players"] if p["seat"] == seat)
        wins.append(Win(win_title(game, names, win), sorted((t for t in me.hand if t is not tile), key=lambda t: t.kind.idx), tile,
            columns_of(game, env, seat, view["melds"]), [(n, value_text(v)) for n, v in result.yaku], total_text(game, result)))
    notes = [(f"{names[i]} 听牌", sorted(game.players[i].hand, key=lambda t: t.kind.idx)) for i in ready]
    notes += [(f"{names[i]} 的暗杠", tiles) for i, tiles in hidden_kans(game)]
    title = f"{board.title}　流局：{game.over}" if not wins else board.title
    fields = {k: getattr(board, k) for k in Scene.__dataclass_fields__} | dict(title=title, tints={}) # 已经打完了，不用再标
    return ResultScene(**fields, wins=wins, ura=ura, notes=notes, ura_missing=[game.missing(t) for t in game.dora[len(game.dora) // 2:][:len(ura)]],
        scores=[(board.winds[p.seat], names[p.seat], old, p.score) for p, old in zip(game.players, before)])

def draw_result(scene: ResultScene) -> bytes:
    height = 200 + sum(330 + len(w.yaku) * 20 + melds_height(w.melds, 50) for w in scene.wins) + 80 * len(scene.notes) + 44 * len(scene.scores) + 140
    sheet = Sheet(scene, (SIZE, height), PANEL)
    image, left, right = sheet.image, 24, SIZE - 24
    write(image, (left, 34), scene.title, 28, WHITE, "lm", right - left)
    y = 64
    if scene.view["slots"]:
        for word, tiles, missing in (("宝牌指示牌", scene.view["indicators"], scene.view["missing"]), ("里宝牌", scene.ura, scene.ura_missing)):
            if tiles or word == "宝牌指示牌":
                x = left if word == "宝牌指示牌" else CENTER
                x += write(image, (x, y + 22), word, 20, GRAY, "lm") + 12
                draw_indicators(sheet, x + scene.view["slots"] * 17, y + 2, 300, tiles, missing)
        y += 56
    for win in scene.wins:
        write(image, (left, y + 18), win.title, 26, WHITE, "lm", right - left)
        y += 44
        tile = fit(50, right - left, lambda w: (len(win.hand) + 1.5) * (w + 2) + melds_width(win.melds, w))
        y += max(0, melds_height(win.melds, tile) - height_of(tile))
        x = float(left)
        for t in win.hand:
            sheet.put(t, x, y, tile)
            x += tile + 2
        if win.tile:
            sheet.put(win.tile, x + tile * 0.4, y, tile)
            x += tile * 1.4
        sheet.melds(win.melds, min(right, x + tile * 0.4 + melds_width(win.melds, tile)), y + height_of(tile), tile)
        y += height_of(tile) + 16
        for i, (name, value) in enumerate(win.yaku):
            x, line = left + i % 2 * 436, y + i // 2 * 36 + 16
            write(image, (x, line), name, 24, WHITE, "lm", 280)
            write(image, (x + 400, line), value, 24, YELLOW, "rm", 110)
        y += ceil(len(win.yaku) / 2) * 36 + 8
        write(image, (left, y + 22), win.total, 34, YELLOW, "lm", right - left)
        y += 60
    for text, tiles in scene.notes:
        x = left + write(image, (left, y + 24), text, 22, WHITE, "lm", 260) + 14
        tile = fit(36, right - x, lambda w: len(tiles) * (w + 1))
        for t in tiles:
            sheet.put(t, x, y, tile)
            x += tile + 1
        y += 60
    y += 6
    for wind, name, old, new in scene.scores:
        delta = new - old
        write(image, (left, y + 16), wind, 24, WHITE, "lm")
        write(image, (left + 46, y + 16), name, 24, WHITE, "lm", 300)
        write(image, (500, y + 16), str(old), 24, GRAY, "rm", 140)
        write(image, (680, y + 16), f"{delta:+}" if delta else "0", 24, GREEN if delta > 0 else RED if delta < 0 else GRAY, "rm", 160)
        write(image, (right, y + 16), str(new), 24, WHITE, "rm", 170)
        y += 40
    return encode(image.crop((0, 0, SIZE, y + 14)))
