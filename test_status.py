import asyncio
from catprinter import MXW01Printer


async def main():
    printer = MXW01Printer(log=print)
    await printer.connect()
    try:
        print("STATUS:", await printer.get_status())
        print("BATTERY:", await printer.get_battery())
    finally:
        await printer.disconnect()


asyncio.run(main())
