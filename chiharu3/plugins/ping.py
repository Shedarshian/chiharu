"""通信测试：在 Discord 或 QQ 里 @机器人 ping（私聊直接发 ping），机器人回复 pong。"""
from nonebot import get_bots, get_driver, on_fullmatch
from nonebot.adapters import Bot
from nonebot.log import logger
from nonebot.rule import to_me

PLATFORMS = {"Discord": "Discord", "OneBot V11": "QQ"}

driver = get_driver()
ping = on_fullmatch("ping", rule=to_me(), ignorecase=True)


def platform(bot: Bot) -> str:
    return PLATFORMS.get(bot.adapter.get_name(), bot.adapter.get_name())


def status() -> str:
    online = {platform(bot) for bot in get_bots().values()}
    return "，".join(f"{name} {'已连接' if name in online else '未连接'}"
                    for name in PLATFORMS.values())


@driver.on_bot_connect
async def connected(bot: Bot):
    logger.success(f"{platform(bot)} 已连接，机器人账号 {bot.self_id}（{status()}）")


@driver.on_bot_disconnect
async def disconnected(bot: Bot):
    logger.warning(f"{platform(bot)} 已断开（{status()}）")


@ping.handle()
async def pong(bot: Bot):
    await ping.finish(f"pong，来自 {platform(bot)}\n{status()}")
