# chiharu3

同时连接 Discord 和 QQ 的机器人，目前只有通信测试。QQ 一侧经 [NeroNet](https://github.com/RinkaSK/NeroNet) 的 OneBot v11 接入。

目录要求：`NeroNet` 和 `chiharu` 两个文件夹放在同一个项目根目录下。

1. 双击项目根目录的 `start-all.bat`。第一次会安装依赖，并打开 `.env` 让你填 Discord 令牌。
2. 在 QQ 客户端里登录机器人账号。
3. 在 Discord 频道和 QQ 群里各发一次 `@机器人 ping`，私聊直接发 `ping`。

两边都收到 `pong` 且显示“Discord 已连接，QQ 已连接”，就说明通信正常。

只启动机器人：在本目录运行 `.venv\Scripts\python bot.py`。
