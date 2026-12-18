import asyncio

from catprinter import MXW01Printer
from render import dither, pack_1bpp, render_text


async def main():
    printer = MXW01Printer(log=print)
    await printer.connect()
    try:
        img = dither(render_text("meow! cat printer online", 20), "FloydSteinberg")
        packed = pack_1bpp(img)
        lines = await printer.print_bitmap(packed, 48, mode=0, intensity=80)
        print(f"PRINTED {lines} lines")
    finally:
        await printer.disconnect()


asyncio.run(main())
