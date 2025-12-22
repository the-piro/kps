#!/usr/bin/env python3
from asyncio import Event
from mega import MegaApi, MegaListener, MegaRequest
from pyrogram.handlers import MessageHandler
from pyrogram.filters import command

from bot import LOGGER, bot
from bot.helper.telegram_helper.filters import CustomFilters
from bot.helper.telegram_helper.bot_commands import BotCommands
from bot.helper.telegram_helper.message_utils import sendMessage
from bot.helper.ext_utils.bot_utils import sync_to_async
from bot.helper.ext_utils.db_handler import database

import os, re, gc, time as t


class MegaRenameListener(MegaListener):
    def __init__(self, event: Event):
        self.event = event
        self.node = None
        self.error = None
        super().__init__()

    def onRequestFinish(self, api, request, error):
        if str(error).lower() != "no error":
            self.error = error.toString()
        if request.getType() == MegaRequest.TYPE_FETCH_NODES:
            self.node = api.getRootNode()
        self.event.set()

    def onRequestTemporaryError(self, api, request, error):
        self.error = error.toString()
        self.event.set()


class AsyncExecutor:
    def __init__(self):
        self.event = Event()

    async def do(self, func, args):
        self.event.clear()
        await sync_to_async(func, *args)
        await self.event.wait()


async def mega_rename(_, message):
    args = message.text.split(maxsplit=2)
    if len(args) < 3:
        return await sendMessage(message, f"Usage: /{BotCommands.RenameCommand} <email> <password>")

    email, password = args[1], args[2]
    user_id = message.from_user.id

    prefix = await database.get_user_prefix(user_id)
    rename_folders = await database.get_user_folder_state(user_id)
    swap_mode = await database.get_user_swap_state(user_id)

    if not prefix:
        return await sendMessage(message, "❌ Prefix not set. Use /prefix first.")

    msg = await sendMessage(message, "🔐 Logging into MEGA...")
    start = t.time()

    executor = AsyncExecutor()
    api = MegaApi(None, None, None, "MEGA_RENAME")
    listener = MegaRenameListener(executor.event)
    api.addListener(listener)

    await executor.do(api.login, (email, password))
    await executor.do(api.fetchNodes, ())

    if listener.error:
        await sendMessage(message, f"❌ Login failed:\n{listener.error}")
        return

    root = listener.node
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

            if not is_folder or rename_folders:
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

    await sendMessage(
        message,
        f"✅ Rename Completed\n\n"
        f"Renamed: {renamed}\n"
        f"Failed: {failed}\n"
        f"Prefix: {prefix}\n"
        f"Folder Rename: {'ON' if rename_folders else 'OFF'}\n"
        f"Swap Mode: {'ON' if swap_mode else 'OFF'}\n"
        f"Time: {elapsed}s"
    )

    try:
        await database.increment_user_rename_count(user_id, renamed)
    except Exception:
        pass

    try:
        await executor.do(api.logout, ())
    except Exception:
        pass

    del api
    gc.collect()


bot.add_handler(
    MessageHandler(
        mega_rename,
        filters=command("rename") & CustomFilters.authorized & ~CustomFilters.blacklisted
    )
    )
