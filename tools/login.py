"""Log in a dedicated checker account and save its session (run it yourself; you type the login code).

    python tools/login.py .sessions/checker2

Use a spare account, not your main one: Telegram rate-limits username checks (FLOOD_WAIT) and may restrict
accounts that check a lot. API_ID / API_HASH: my.telegram.org → API development tools.
"""
import asyncio
import os
import sys

from telethon import TelegramClient


async def main(path: str) -> None:
    api_id = int(os.environ.get("CHECKER_API_ID") or input("API_ID: "))
    api_hash = os.environ.get("CHECKER_API_HASH") or input("API_HASH: ")
    client = TelegramClient(path, api_id, api_hash)
    await client.start()                      # asks for the phone number and the code interactively
    me = await client.get_me()
    print(f"OK: session saved to {path}.session for {me.first_name} (id {me.id})")
    print(f"Add it to .env: CHECKER_SESSION=<existing>,{os.path.abspath(path)}")
    await client.disconnect()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else ".sessions/checker"))
