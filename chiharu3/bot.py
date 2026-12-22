"""一个进程同时连接 Discord 和 QQ（经 NeroNet 的 OneBot v11）。"""
import nonebot
from nonebot.adapters.discord import Adapter as DiscordAdapter
from nonebot.adapters.onebot.v11 import Adapter as OneBotAdapter
from nonebot.log import logger

from neronet import find_ws_server


def main():
    nonebot.init()
    driver = nonebot.get_driver()
    config = driver.config

    # QQ 指令沿用 chiharu1 的规则：- 开头，. 分割。.env 里写了别的也保留
    config.command_start = {*config.command_start, "-"}
    config.command_sep = {*config.command_sep, "."}

    bots = getattr(config, "discord_bots", None) or []
    if any(bot.get("token") and bot["token"] != "YOUR_DISCORD_TOKEN" for bot in bots):
        driver.register_adapter(DiscordAdapter)
        if not any((bot.get("intent") or {}).get("message_content") for bot in bots):
            logger.warning('Discord：DISCORD_BOTS 里没有打开 message_content，收不到对局中的文字走子。'
                           '写法见 .env.example。')
    else:
        logger.warning("Discord：.env 里还没有填令牌，这次不连接 Discord。")

    if not getattr(config, "onebot_ws_urls", None) and (server := find_ws_server()):
        config.onebot_ws_urls = [server.url]
        config.onebot_access_token = server.token
    if getattr(config, "onebot_ws_urls", None):
        driver.register_adapter(OneBotAdapter)
    else:
        logger.warning("QQ：没有找到 NeroNet 的连接配置，这次不连接 QQ。")

    nonebot.load_plugins("plugins")
    nonebot.run()


if __name__ == "__main__":
    main()
