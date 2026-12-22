# chiharu3

同时连接 Discord 和 QQ 的机器人，功能从 chiharu2 迁移而来。QQ 一侧经 [NeroNet](https://github.com/RinkaSK/NeroNet) 的 OneBot v11 接入。

## 启动

`NeroNet` 和 `chiharu` 两个文件夹放在同一个项目根目录下，双击根目录的 `start-all.bat`。第一次会安装依赖，并打开 `.env` 让你填 Discord 令牌。只启动机器人：在本目录运行 `.venv\Scripts\python bot.py`。

机器人令牌同一时间只能给一个进程用。启动 chiharu3 前先停掉用同一令牌的 chiharu2，否则两边会重复回复。

`.env` 里的其他设置见 `.env.example`。存档、成就等数据默认放在 `chiharu3/data`（不进 git）。要沿用旧数据，把旧的 data 文件夹内容复制进来，或用 `CHIHARU_DATA` 指过去。其中成就功能需要 `games/achievement.json`。

## 指令

QQ 指令以 `-` 开头、用 `.` 分割，不需要 at，`-help` 查看全部。普通聊天不会触发机器人，只有对局中的玩家发送的文字会被当成游戏操作。

| 功能 | Discord | QQ |
| --- | --- | --- |
| 开始对局 | `/play xiangqi begin`，按钮参加、立即开始、关闭 | `-play.xiangqi.begin` 创建或加入，`-play.xiangqi.confirm` 开始 |
| 结束对局 | `/play xiangqi end` | `-play.xiangqi.end`，玩家或群管理员可用 |
| 卡卡颂扩展 | 开局消息里的菜单 | `-play.cacason.extension check`、`open ex1`、`close ex1a`、`open random1` |
| 卡卡颂资料 | `/cacason version\|changelog\|help\|rule\|check` | `-cacason.rule ex1` 等 |
| 计算器 | `/tools cal` | `-tools.calculator` 或 `-cal` |
| 函数绘制 | `/tools function` | `-tools.function -b 0 -e 2*pi sin(x)` |
| Unicode | `/tools asc check\|trans` | `-tools.asc.check -h 千春`、`-tools.asc.trans 21315` |
| 麻将 | `/tools maj ten\|train` | `-tools.maj.ten 3番40符 亲家`、`-tools.maj.train 0`、`-tools.maj.train -a` |
| 骰子 | `/tools r` | `-tools.r 3d20+d6+2d` |
| 成就 | `/achievement check\|list` | `-achievement.check 名称`、`-achievement.list` |
| 直播监控 | `/live_monitor add\|list\|remove` | `-live_monitor.add 直播间ID` 等 |
| 复读 | `/echo` | `-echo 内容` |
| 管理 | `/python.exec` 等文字指令 | `-python.exec`、`await`、`pull`、`shutdown`（重启），仅 `SUPERUSERS` |

游戏名：`xiangqi` 象棋、`cacason` 卡卡颂、`splendor2` 璀璨宝石：对决、`yahtzee` 快艇骰子。

chiharu2 里还没有做完、菜单上有名字但不能玩的 `bw` 和 `maj`，以及没有启用的 `solver`，这里保持原样。

## 写新功能

平台差异都在 `plugins/helper/platform.py`：`qq_command` 注册 QQ 指令（同时进入 `-help`），`mention`、`image`、`send_to`、`send_private` 按平台生成和发送消息。`getUser`、`getGroup` 在两个平台上都可用。游戏用 `GameSameGroup` 写一次，两个平台的开局方式会自动注册。
