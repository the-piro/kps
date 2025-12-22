from mega import MegaApi
from pyrogram import filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from pyrogram.handlers import CallbackQueryHandler
from .... import LOGGER
from ...listeners.mega_listener import AsyncMega, MegaAppListener
from ...telegram_helper.message_utils import send_message
from ...ext_utils.bot_utils import sync_to_async
from ....helper.ext_utils.db_handler import database
from ....helper.telegram_helper.button_build import ButtonMaker
from ....core.tg_client import TgClient
import os, re, gc, time as t


async def prefix_command(_, message):
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        return await send_message(message, "<b>Usage:</b> /prefix <text>")
    await database.set_user_prefix(message.from_user.id, args[1].strip())
    await send_message(message, f"<b>Prefix set:</b> <code>{args[1]}</code>")


async def rename_mega_command(client, message):
    try:
        args = message.text.split(maxsplit=3)
        if len(args) < 3:
            return await send_message(message, "<b>Usage:</b> /rename <email> <password>")

        email, password = args[1], args[2]
        user_id = message.from_user.id

        prefix = await database.get_user_prefix(user_id)
        rename_folders = await database.get_user_folder_state(user_id)
        swap_mode = await database.get_user_swap_state(user_id)

        msg = await send_message(message, "<b>Logging into MEGA...</b>")
        start = t.time()

        async_api = AsyncMega()
        async_api.api = api = MegaApi(None, None, None, "MEGA_RENAMER")
        listener = MegaAppListener(async_api.continue_event, None)
        api.addListener(listener)

        await async_api.login(email, password)
        await msg.edit_text("<b>Fetching files...</b>")

        root = api.getRootNode()
        failed = 0

        async def walk(node, counter=[0]):
            nonlocal failed
            children = api.getChildren(node)
            if not children or children.size() == 0:
                return 0

            total = 0
            for i in range(children.size()):
                item = children.get(i)
                try:
                    name = item.getName()
                    is_folder = item.isFolder()
                except Exception:
                    continue

                if prefix and (not is_folder or rename_folders):
                    counter[0] += 1
                    if swap_mode:
                        try:
                            new_name = re.sub(r"@\w+", prefix, name)
                        except Exception:
                            new_name = f"{prefix}_{counter[0]}"
                    else:
                        base, ext = os.path.splitext(name)
                        new_name = f"{prefix}_{counter[0]}{ext}" if ext else f"{prefix}_{counter[0]}"
                    try:
                        await sync_to_async(api.renameNode, item, new_name)
                        total += 1
                    except Exception:
                        failed += 1

                if is_folder:
                    total += await walk(item, counter)

            return total

        renamed = await walk(root)
        elapsed = round(t.time() - start, 2)

        await msg.edit_text(
            f"<b>Rename Completed</b>\n\n"
            f"Renamed: <code>{renamed}</code>\n"
            f"Failed: <code>{failed}</code>\n"
            f"Prefix: <code>{prefix or 'None'}</code>\n"
            f"Folder Rename: {'ON' if rename_folders else 'OFF'}\n"
            f"Swap Mode: {'ON' if swap_mode else 'OFF'}\n"
            f"Time: <code>{elapsed}s</code>"
        )

        try:
            await database.increment_user_rename_count(user_id, renamed)
        except Exception:
            pass

        try:
            await async_api.logout()
        except Exception:
            pass

        try:
            api.removeListener(listener)
        except Exception:
            pass

        del async_api, api
        gc.collect()

    except Exception as e:
        await send_message(message, f"<b>Error:</b>\n<code>{e}</code>")


async def settings_command(client, message):
    await send_settings_view(client, message, message.from_user.id)


async def send_settings_view(client, message, user_id, edit=False):
    prefix = await database.get_user_prefix(user_id)
    folders = await database.get_user_folder_state(user_id)
    swap = await database.get_user_swap_state(user_id)

    text = (
        f"<b>Settings</b>\n\n"
        f"Prefix: <code>{prefix or 'None'}</code>\n"
        f"Folder Rename: {'ON' if folders else 'OFF'}\n"
        f"Swap Mode: {'ON' if swap else 'OFF'}"
    )

    buttons = ButtonMaker()
    buttons.data_button("Toggle Folder", f"toggle_folder_{int(not folders)}")
    buttons.data_button("Toggle Swap", f"toggle_swap_{int(not swap)}")
    markup = buttons.build_menu(1)

    if edit:
        await message.edit_text(text, reply_markup=markup)
    else:
        await message.reply_text(text, reply_markup=markup)


async def cb_toggle_folder(_, q):
    state = bool(int(q.data.split("_")[-1]))
    await database.set_user_folder_state(q.from_user.id, state)
    await q.answer("Updated")
    await send_settings_view(_, q.message, q.from_user.id, edit=True)


async def cb_toggle_swap(_, q):
    state = bool(int(q.data.split("_")[-1]))
    await database.set_user_swap_state(q.from_user.id, state)
    await q.answer("Updated")
    await send_settings_view(_, q.message, q.from_user.id, edit=True)


TgClient.bot.add_handler(CallbackQueryHandler(cb_toggle_folder, filters.regex(r"^toggle_folder_")))
TgClient.bot.add_handler(CallbackQueryHandler(cb_toggle_swap, filters.regex(r"^toggle_swap_")))
