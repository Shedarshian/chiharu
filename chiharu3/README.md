# chiharu3

同时连接 Discord 和 QQ 的机器人，功能从 chiharu2 迁移而来。QQ 一侧经 [NeroNet](https://github.com/RinkaSK/NeroNet) 的 OneBot v11 接入。

## 启动

`NeroNet` 和 `chiharu` 两个文件夹放在同一个项目根目录下，双击根目录的 `start-all.bat`。第一次会安装依赖，并打开 `.env` 让你填 Discord 令牌。想让机器人停止后自动重启，改为双击 `loop.bat`：按 Ctrl+C 或用 `-python.shutdown` 停止后，等 5 秒更新并重新启动，等待时再按一次 Ctrl+C 就退出。只启动机器人：在本目录运行 `.venv\Scripts\python bot.py`。

机器人令牌同一时间只能给一个进程用。启动 chiharu3 前先停掉用同一令牌的 chiharu2，否则两边会重复回复。

`.env` 里的其他设置见 `.env.example`。存档、成就等数据默认放在 `chiharu3/data`（不进 git）。要沿用旧数据，把旧的 data 文件夹内容复制进来，或用 `CHIHARU_DATA` 指过去。其中成就功能需要 `games/achievement.json`。

## 指令

QQ 指令以 `-` 开头、用 `.` 分割，不需要 at，`-help` 查看全部。普通聊天不会触发机器人，只有对局中的玩家发送的文字会被当成游戏操作。

| 功能 | Discord | QQ |
| --- | --- | --- |
| 开始对局 | `/play xiangqi begin`，按钮参加、立即开始、关闭 | `-play.xiangqi.begin` 创建或加入，`-play.xiangqi.confirm` 开始 |
| 对局邀请 | 按钮 | 也可以点邀请消息上的表情：👍 参加（取消则退出）、🎉 开始、❌ 关闭 |
| 对局中的固定选项 | 发送文字 | 发送文字，或点提问消息上的表情：卡卡颂的不放、使用/不用等，快艇骰子选要重扔的骰子 |
| 结束对局 | `/play xiangqi end` | `-play.xiangqi.end`，玩家或群管理员可用 |
| 卡卡颂扩展 | 开局消息里的菜单 | `-play.cacason.extension check`、`open ex1`、`close ex1a`、`open random1` |
| 卡卡颂资料 | `/cacason version\|changelog\|help\|rule\|check` | `-cacason.rule ex1` 等 |
| 计算器 | `/tools cal` | `-tools.calculator` 或 `-cal` |
| 函数绘制 | `/tools function` | `-tools.function -b 0 -e 2*pi sin(x)` |
| Unicode | `/tools asc check\|trans` | `-tools.asc.check -h 千春`、`-tools.asc.trans 21315` |
| 麻将 | `/tools maj ten\|train` | `-tools.maj.ten 3番40符 亲家`、`-tools.maj.train 0`、`-tools.maj.train -a` |
| 麻将对局 | `/play maj begin` 后用按钮 | 私聊 `-play.maj.begin 国标 花牌=关`、`-play.maj.join 1`、`-play.maj.confirm`、`-play.maj.quit`、`-play.maj.end` |
| 麻将规则和选项 | `/play maj rule`、`option`，或房间消息里的菜单 | `-play.maj.rule 日麻`、`-play.maj.option 食断=关` |
| 麻将电脑玩家 | `/play maj addai`，或按钮 | `-play.maj.addai`（补满）、`-play.maj.addai 1`、`-play.maj.addai 3 简单`（日麻，按牌理打） |
| 麻将听牌提示开关 | `/play maj hint` | `-play.maj.hint off` |
| 麻将鸣牌预设、统计 | `/play maj preset`、`stats` | `-play.maj.preset direct 碰白发 吃5m(46)`、`-play.maj.preset none`（开关鸣牌）、`-play.maj.stats` |
| 聊天室 | 无 | 私聊 `-room.new 名字`、`-room.join 1`、`-room.leave`、`-room.list` |
| 骰子 | `/tools r` | `-tools.r 3d20+d6+2d` |
| 面基算钱 | `/tools money`，用分号分隔 | `-tools.money`，每行一条或用分号分隔 |
| LaTeX 记号转 Unicode | `/tools token` | `-tools.token {\alpha}+1` |
| 新时代24点 | `/misc 24p`、`/misc 24pans` | `-misc.24p`、`-misc.24pans 125 25` |
| mbf 解释器 | `/mbf run\|time\|sub\|check\|ls` | `-mbf.run 程序`（换行后写 stdin）、`-mbf.sub a '内容' -d 描述` 等 |
| 快艇骰子 AI | `/play yahtzee addai`、`aishow` | `-play.yahtzee.addai`、`-play.yahtzee.aishow 4`（仅管理员） |
| 蛇鸟 | `/play snakebird begin`、`check` | `-play.snakebird.begin 0`、`-play.snakebird.check` |
| 帮助、游戏大厅 | `/help`、`/game` | `-help 指令名`、`-game` |
| 成就 | `/achievement check\|list` | `-achievement.check 名称`、`-achievement.list` |
| 直播监控 | `/live_monitor add\|list\|remove` | `-live_monitor.add 直播间ID` 等 |
| 复读 | `/echo` | `-echo 内容` |
| 管理 | `/python.exec` 等文字指令 | `-python.exec`、`await`、`pull`、`shutdown`（重启），仅 `SUPERUSERS` |

游戏名：`xiangqi` 象棋、`bw` 黑白棋、`cacason` 卡卡颂、`splendor2` 璀璨宝石：对决、`yahtzee` 快艇骰子、`snakebird` 蛇鸟（单人，创建后直接开始）。

chiharu2 里没有启用的 `solver`，这里保持原样。`games/maj` 和 `games/maj_new` 是 chiharu2 的旧麻将代码，新的麻将对局不用它们。

## 麻将

- 规则写在 `plugins/helper/majdsl/rules/*.maj`，默认启用国标、日麻、中庸、随机日麻。川麻（`sichuan.maj`）已经写好，默认不启用。
- 默认设置在 `plugins/helper/majdsl/config.toml`：启用哪些规则、默认规则、每个选项的默认值、电脑玩家的打法、打牌后停几秒。改完重启生效。
- 不想改仓库里的文件时，在 `data/games/maj/config.toml` 里只写要改的几行，那里的优先。自己写的规则文件也放在 `data/games/maj`。
- 对局存档在 `data/games/maj/tables`，机器人重启后自动继续。规则文件改过之后旧的存档不能继续。每局的记录在 `data/games/maj/records.jsonl`，统计从这里算出，有电脑参加的对局不记录。
- 规则的显示和流程分开：`majdsl` 是规则引擎，`games/maj_table.py` 是房间和流程，`games/maj_image.py` 画图，`games/maj_text.py` 是文字版，`games/maj_ai.py` 是电脑玩家（`majdsl/shanten.py` 算向听数），`maj.py` 是两个平台的显示和指令。
- 牌局用图片显示。对局中发「看」重新发图，发「文字」看文字版（QQ 私聊；Discord 在频道里说，或点图下面的「重发」，这时原来的图会删掉）。Discord 上每件事都直接改原来的图：频道里的牌局图和自己的手牌，不发文字记录，每局结束时发结算图和文字。自己的手牌图轮到打牌时有红色边框，能鸣牌、和牌时有蓝色边框。牌局图下面的「开关鸣牌」只管点的人自己，整场有效，关闭后自己的图上名字旁边有打斜线的「鸣」。没有中文字体或图片发不出去时自动改用文字版。
- 牌面在 `plugins/games/maj_tiles`，来源和许可见里面的 `来源.md`。想换牌面时，把同名的 png（如 `5m.png`、`赤5m.png`、`东.png`、`小丑.png`、`背面.png`）放进 `data/games/maj/tiles`，那里的优先。没有图的牌自动写成文字。
- 规则文件里写一行 `介绍 文字`，房间消息的最上面就会显示它，不写就没有。
- 日麻的选项全部用默认值时就是雀魂段位场的规则，规则文件里用一行 `默认 雀魂规则` 表示。房间消息这时只写「雀魂规则」，改过选项再写出改了哪些。
- 随机日麻（`random.maj`）继承日麻，每局每种牌一半概率 1 张、一半概率 9 张：数牌每色从 1 数到 10，满 50 张为止，不满的用 0 补；字牌按东西南北中发白数到 35 张，不满的全是白。宝牌按 1 到 10 循环，0 不参与。4 张以上相同的牌都能杠（`same(4..)`），已有的杠可以再加，次数不限。岭上牌摸完以后接着摸第一张宝牌指示牌、第一张里宝牌指示牌、第二张……（`[设置]` 里的 `接着摸指示牌 = 1`，写 -1 是从最后一张往前），这样被摸走的指示牌翻出来照样算，图上变暗并画红线。这个规则没有振听（选项 `振听限制`），看得见两张以上的牌染成浅粉色。
- 听牌提示默认打开，关掉的人记在 `data/games/maj/no_hint.json`。每种牌的张数里用了随机数时（`pick`、`dice`、`chance`），引擎不会说还剩几张，只说已经出现几张。
- 图里每人面前有一段牌山，起点每局随机，牌从开口处按顺时针摸，杠后的补牌从另一头摸，指示牌在牌山上翻开。有王牌的规则杠过以后，王牌和牌山之间断开。牌太多（每边超过 73 墩）或者五个人以上时不画牌山。
- 规则文件可以加一节 `[画图]`，都不写也能画。以日麻为例：

  ```
  [画图]
  牌 z = 文字 绿                   # 这个花色写成文字；写 图 目录名 则到牌面目录的子目录里找
  标记 赤 = 角标 赤 红              # 带「赤」标记的牌在右上角写字；写 图 前缀 则找 前缀5m.png
  角标 宝牌 = t in [succ(d) for d in indicators] : 黄    # 符合条件的牌左上角加色块
  滤镜 常见 = seen(t) >= 2 : 蓝     # 符合条件的牌整张染色；seen(t)（见到）是看图的人看得见几张
  加牌 = 叠放                      # 加杠的牌叠在横着的牌上，或者 并排；也可以写表达式，b 是这组副露
  每行 = 6                         # 牌河每行几张
  中央 = 余牌 供托 指示牌, 已打出 = turns  # 桌子中间写什么
  合计 = 番 符                     # 结算图的合计写哪些单位
  名牌 = 立直 两立直               # 名字旁边显示哪些状态
  ```

## 从 chiharu1 迁移来的数据

- 蛇鸟需要旧的 `games/snakebird` 文件夹（关卡 txt 和 3.png、90.png、91.png），放到 `chiharu3/data/games/snakebird`。没有时指令会提示缺少数据。
- mbf 的旧子程序在 `mbfSub.json`，放到 `chiharu3/data` 即可沿用，没有则从空的开始。
- 符号转换自带对照表。旧的 `unicode.txt` 放到 `chiharu3/data` 后，其中的内容优先。
- 24点题库 `plugins/assets/24p` 由 chiharu1 的 `plugins/24p/24p.py` 重新生成，快艇骰子 AI 的策略 `plugins/assets/yahtzee_ai.npz` 由 `plugins/helper/yahtzee_ai.py` 算出，都不需要旧文件。

## 支出记账

读取信用卡通知邮件，按商户归入分类，每一笔都在固定的 QQ 群里通知。只有 `SUPERUSERS` 能用，只在 `.env` 的 `EXPENSE_GROUP` 指定的群里响应，不在 `-help` 里显示，用 `-expense` 查看说明。

邮件怎样从 Gmail 到这台电脑，见 `card_tracker/README.md`。自动读取默认关闭，在群里用 `-expense.on` 开启、`-expense.off` 关闭，重启后保持不变。开启后每分钟读取一次，不用另外运行解析脚本。手动计入和回复分类不受开关影响。

- 第一次遇到的商户会先在群里询问，引用那条消息回复分类的编号或名字，以后自动归类。
- 回复 `饮食 セブン`：名字里有“セブン”的都归入饮食。回复 `每次 日用品`：这一笔归入日用品，以后每次都询问。回复 `不计入`：代付等，不算支出。
- 亚马逊默认每次都询问，在 `plugins/helper/ledger.py` 的 `ALWAYS_ASK` 里。没有商户名的通知也每次询问。
- 引用已经记好的消息回复分类或 `不计入`，只修改那一笔。
- `-expense.add 1200 饮食 午饭` 手动计入，`-expense.category.add 交通` 增加分类，`-expense.report 2026-12` 查看一个月的合计。
- 超过 3 天的旧邮件（如第一次导入历史邮件）合并通知，询问每次最多 5 条，回答后再继续。

账本是 `data/expense.db`。新的来源写在 `plugins/expense.py` 的 `SOURCES`。

## 帮助和游戏大厅的文字

都在 `plugins/helper/help_text.py` 里，标着 TODO 的是还没填的占位文本。改完重启机器人生效。

## 写新功能

平台差异都在 `plugins/helper/platform.py`：`qq_command` 注册 QQ 指令（同时进入 `-help`），`mention`、`image`、`send_to`、`send_private` 按平台生成和发送消息。`getUser`、`getGroup` 在两个平台上都可用。游戏用 `GameSameGroup` 写一次，两个平台的开局方式会自动注册。

QQ 的表情回应按钮在 `plugins/helper/buttons.py`。点一下等于这个人在群里发送了按钮对应的文字，所以新按钮不需要另写处理流程，只要用 `send_with_buttons` 发送消息。只有 QQ 群有按钮，其他地方自动只发文字。
