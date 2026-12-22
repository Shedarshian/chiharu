from nonebot.adapters import Message
from nonebot.adapters.discord import on_slash_command, CommandOption
from nonebot.adapters.discord.api import SubCommandOption, StringOption
from nonebot.params import CommandArg, Depends
from ..helper.helper import getUser, User
from ..helper.platform import qq_command
from .achievement import _all

# @on_command('game', only_to_me=False, short_des="\U0001F6AA七海千春游戏大厅\U0001F6AA")
# @config.ErrorHandle
# async def game_center(session: CommandSession):
#     """欢迎使用-game 指令访问七海千春游戏大厅~"""
#     if session.current_arg_text == '':
#         await session.send(config.game_center_help)
#     elif session.current_arg_text == 'card':
#         await session.send(config.center_card)
#     else:
#         await session.send('game not found')

matcher = on_slash_command(name="achievement",
    description="成就相关",
    options=[
        SubCommandOption(
            name='check',
            description='查看成就信息。',
            options=[
                StringOption(
                    name='name',
                    description='成就名称',
                    required=True
                )
            ]
        ),
        SubCommandOption(
            name='list',
            description='列出已获得成就。'
        )
    ])

def check(user: User, name: str) -> str:
    for val in _all.values():
        if name == val.val['name'] and ('hide' not in val.val or val.check(user.user_id)):
            return val.get_des(user.user_id)
    return '未发现此成就。'
def list_all(user: User) -> str:
    return '成就列表：' + ''.join('\n- ' + val.get_brief(user.user_id) for val in sorted(_all.values(), key=lambda x: x.val['id']))

@matcher.handle_sub_command('check')
async def achievement_check(name: CommandOption[str], user: User=Depends(getUser)):
    """查看成就信息。"""
    await matcher.send(check(user, name))
@matcher.handle_sub_command('list')
async def achievement_list(user: User=Depends(getUser)):
    """列出已获得成就。"""
    await matcher.send(list_all(user))

qq_check = qq_command("achievement.check", args="成就名称", des="查看成就信息")
qq_list = qq_command("achievement.list", des="列出已获得成就")
@qq_check.handle()
async def qq_achievement_check(message: Message=CommandArg(), user: User=Depends(getUser)):
    await qq_check.send(check(user, message.extract_plain_text().strip()))
@qq_list.handle()
async def qq_achievement_list(user: User=Depends(getUser)):
    await qq_list.send(list_all(user))
