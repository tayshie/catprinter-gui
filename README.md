# MXW01 Cat Printer GUI

A lil desktop GUI for the **MXW01** thermal BLE label printer ("cat printer") on Windows.

It talks to the printer directly over Bluetooth LE - no proprietary phone app, no
account, and no Windows pairing required.

## Features

- Connect / disconnect over BLE (auto-scans for `MXW01`)
- Type a label, live 384 px preview with font-size control
- Print text or any image (PNG / JPG / BMP / GIF / WebP / TGA)
- 1bpp monochrome (fast) or 4bpp grayscale (slower, nicer gradients)
- Dithering: Floyd-Steinberg, Bayer 4x4 / 8x8, or plain threshold
- Print intensity slider, eject / retract paper, battery + status readout

## Requirements

- Windows 10/11 with Bluetooth LE
- Python 3.10+
- `bleak` and `Pillow`: `pip install -r requirements.txt`

## Run

```
python gui.py
```

or double-click `run_gui.bat`.

Power the printer on first; the GUI scans for it when you hit **Connect printer**.

## Files

| File | Purpose |
|------|---------|
| `gui.py` | Tkinter GUI (dark theme, live preview, printer controls) |
| `catprinter.py` | MXW01 BLE protocol: connect, status, battery, print, feed |
| `render.py` | Text/image rendering, dithering, 1bpp/4bpp packing |
| `test_status.py` | CLI check: connect, read status + battery |
| `test_print.py` | CLI check: print a small test label |

## Protocol notes

Reverse-engineered MXW01 protocol (ported from [MaikelChan/CatPrinterBLE](https://github.com/MaikelChan/CatPrinterBLE), MIT):

- Service `AE30`; `AE01` commands (write), `AE02` notifications, `AE03` image data
- Frame: `22 21 <cmd> 00 <len LE16> <data…> <crc8(data)> FF`
- 384 pixels per line; 48 bytes/line in 1bpp, 192 bytes/line in 4bpp
- Commands used: `A1` status, `A2` intensity, `A3` eject, `A4` retract, `A9` print,
  `AA` print complete, `AB` battery, `AD` flush, `B1` version

## Verified

On an MXW01 at `48:0F:57:4B:99:31`:

- Connect over BLE without OS pairing - OK
- Status query: `Standby`, battery 94 %, 23 C - OK
- Test label print: 41 lines, printer ACKed `PRINT: 00` and sent `PRINT_COMPLETE` - OK
