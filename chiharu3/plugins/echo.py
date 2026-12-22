from nonebot.adapters import Message
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.adapters.discord.api import StringOption
from nonebot.params import CommandArg
from .helper.platform import qq_command

matcher = on_slash_command(name="echo",
    description="复读",
    options=[StringOption(
        name="string",
        description="复读内容",
        required=True,
    )])

@matcher.handle()
async def echo(string: CommandOption[str]):
    await matcher.send_response(string)

qq_echo = qq_command("echo", args="内容", des="复读")
@qq_echo.handle()
async def qq_echo_handle(message: Message = CommandArg()):
    if text := message.extract_plain_text():
        await qq_echo.send(text)
