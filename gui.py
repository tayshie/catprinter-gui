"""MXW01 Cat Printer - a cool lil GUI."""

from __future__ import annotations

import asyncio
import concurrent.futures
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

from catprinter import MXW01Printer
from render import (DITHER_METHODS, LINE_PIXELS, dither, load_image, pack_1bpp,
                    pack_4bpp, render_text)

# ---------------------------------------------------------------- palette
BG = "#12131a"
PANEL = "#1b1d27"
PANEL2 = "#242736"
TEXT = "#e8e9f0"
MUTED = "#8a8fa3"
ACCENT = "#7ee8fa"
ACCENT2 = "#ff6ad5"
GREEN = "#5ef29b"
RED = "#ff5f7a"
AMBER = "#ffd166"


class PrinterBridge:
    """Runs the asyncio BLE loop in a background thread."""

    def __init__(self, ui_queue: queue.Queue):
        self.q = ui_queue
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self.printer = MXW01Printer(log=lambda msg: self.q.put(("log", msg)))

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def post(self, kind, payload=None):
        self.q.put((kind, payload))

    def shutdown(self):
        self.loop.call_soon_threadsafe(self.loop.stop)


class CatPrinterApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.bridge = PrinterBridge(self.q)
        self.printer = self.bridge.printer
        self.connected = False
        self.busy = False
        self.source_image: Image.Image | None = None
        self.preview_image: Image.Image | None = None
        self._print_future = None
        self._preview_photo = None
        self._preview_job = None

        self._build_styles()
        self._build_ui()
        self._schedule_preview()
        self.root.after(100, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------- styling
    def _build_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure(".", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=PANEL)
        style.configure("TLabel", background=PANEL, foreground=TEXT)
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED,
                        font=("Segoe UI", 9))
        style.configure("Section.TLabel", background=PANEL, foreground=ACCENT,
                        font=("Segoe UI", 10, "bold"))
        style.configure("Title.TLabel", background=BG, foreground=TEXT,
                        font=("Segoe UI", 18, "bold"))
        style.configure("TButton", background=PANEL2, foreground=TEXT,
                        borderwidth=0, focusthickness=0, padding=(10, 6),
                        font=("Segoe UI", 10))
        style.map("TButton",
                  background=[("active", "#31354a"), ("disabled", "#1a1c26")],
                  foreground=[("disabled", "#555a6e")])
        style.configure("Accent.TButton", background=ACCENT, foreground="#0b0d12",
                        font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton",
                  background=[("active", "#a5f1ff"), ("disabled", "#2c4a50")],
                  foreground=[("disabled", "#6b7a80")])
        style.configure("Danger.TButton", background="#3a2030", foreground=RED)
        style.map("Danger.TButton", background=[("active", "#4d293f")])
        style.configure("TCombobox", fieldbackground=PANEL2, background=PANEL2,
                        foreground=TEXT, arrowcolor=ACCENT, bordercolor=PANEL2)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL2)],
                  foreground=[("readonly", TEXT)])
        style.configure("TScale", background=PANEL, troughcolor="#0d0e13",
                        bordercolor=PANEL)
        style.configure("TSpinbox", fieldbackground=PANEL2, background=PANEL2,
                        foreground=TEXT, arrowcolor=ACCENT, bordercolor=PANEL2)
        self.root.option_add("*TCombobox*Listbox.background", PANEL2)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#0b0d12")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = self.root
        root.title("MXW01 · Cat Printer")
        root.geometry("1000x760")
        root.minsize(900, 680)
        root.configure(bg=BG)

        # header ---------------------------------------------------------
        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=16, pady=(14, 6))

        tk.Label(header, text="MXW01 · Cat Printer", bg=BG, fg=TEXT,
                 font=("Segoe UI", 18, "bold")).pack(side="left")
        tk.Label(header, text="thermal BLE label printer", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0), pady=(6, 0))

        self.status_pill = tk.Label(header, text="●  offline", bg="#3a2030", fg=RED,
                                    padx=12, pady=4, font=("Segoe UI", 9, "bold"))
        self.status_pill.pack(side="right")

        # main -----------------------------------------------------------
        main = ttk.Frame(root, padding=(16, 8, 16, 8))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=0)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)

        left = ttk.Frame(main, style="Card.TFrame", padding=14)
        left.grid(row=0, column=0, sticky="nsw", padx=(0, 10))
        right = ttk.Frame(main, style="Card.TFrame", padding=14)
        right.grid(row=0, column=1, sticky="nsew")

        self._build_left(left)
        self._build_right(right)

        # log ------------------------------------------------------------
        log_card = ttk.Frame(root, style="Card.TFrame", padding=(10, 8))
        log_card.pack(fill="x", padx=16, pady=(0, 14))
        log_head = ttk.Frame(log_card, style="Card.TFrame")
        log_head.pack(fill="x")
        ttk.Label(log_head, text="Log", style="Muted.TLabel").pack(side="left")
        ttk.Button(log_head, text="Clear", command=self._clear_log).pack(side="right")
        log_frame = tk.Frame(log_card, bg=PANEL)
        log_frame.pack(fill="x")
        self.log_text = tk.Text(log_frame, height=8, bg="#0d0e13", fg=MUTED,
                                insertbackground=ACCENT, relief="flat",
                                font=("Consolas", 9), wrap="word", state="disabled")
        scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.log_text.tag_configure("error", foreground=RED)
        self.log_text.tag_configure("ok", foreground=GREEN)
        self.log_text.tag_configure("accent", foreground=ACCENT)

    def _build_left(self, parent: ttk.Frame):
        label_head = ttk.Frame(parent, style="Card.TFrame")
        label_head.pack(fill="x")
        ttk.Label(label_head, text="LABEL", style="Section.TLabel").pack(side="left")
        ttk.Button(label_head, text="Clear", command=self._clear_text).pack(side="right")

        self.text_input = tk.Text(parent, height=7, width=42, bg=PANEL2, fg=TEXT,
                                  insertbackground=ACCENT, relief="flat",
                                  font=("Consolas", 10), wrap="word", padx=8, pady=6)
        self.text_input.pack(fill="x", pady=(6, 10))
        self.text_input.insert("1.0", "hello from the cat printer\nMXW01 says meow")
        self.text_input.bind("<KeyRelease>", lambda _e: self._schedule_preview())

        # font size
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="Font size").pack(side="left")
        self.size_value = ttk.Label(row, text="28", style="Muted.TLabel")
        self.size_value.pack(side="right")
        self.size_scale = ttk.Scale(parent, from_=12, to=72, value=28,
                                   command=lambda _v: self._on_size())
        self.size_scale.pack(fill="x", pady=(0, 8))

        # intensity
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="Intensity").pack(side="left")
        self.intensity_value = ttk.Label(row, text="100", style="Muted.TLabel")
        self.intensity_value.pack(side="right")
        self.intensity_scale = ttk.Scale(parent, from_=0, to=100, value=100,
                                        command=lambda v: self.intensity_value.configure(
                                            text=f"{float(v):.0f}"))
        self.intensity_scale.pack(fill="x", pady=(0, 8))

        # mode + dithering
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 8))
        ttk.Label(row, text="Mode").pack(anchor="w")
        self.mode_var = tk.StringVar(value="1bpp · mono (fast)")
        mode_box = ttk.Combobox(row, textvariable=self.mode_var, state="readonly",
                                values=["1bpp · mono (fast)", "4bpp · grayscale (slow)"])
        mode_box.pack(fill="x")
        mode_box.bind("<<ComboboxSelected>>", lambda _e: self._schedule_preview())

        ttk.Label(parent, text="Dithering").pack(anchor="w")
        self.dither_var = tk.StringVar(value=DITHER_METHODS[0])
        dither_box = ttk.Combobox(parent, textvariable=self.dither_var, state="readonly",
                                  values=DITHER_METHODS)
        dither_box.pack(fill="x", pady=(0, 10))
        dither_box.bind("<<ComboboxSelected>>", lambda _e: self._schedule_preview())

        # buttons
        self.print_btn = ttk.Button(parent, text="Print label", style="Accent.TButton",
                                   command=self._print_label)
        self.print_btn.pack(fill="x", pady=(0, 6))

        self.cancel_btn = ttk.Button(parent, text="Cancel print", style="Danger.TButton",
                                    command=self._cancel_print, state="disabled")
        self.cancel_btn.pack(fill="x", pady=(0, 6))

        self.connect_btn = ttk.Button(parent, text="Connect printer", command=self._toggle_connect)
        self.connect_btn.pack(fill="x", pady=(0, 6))

        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 6))
        ttk.Button(row, text="Load image…", command=self._load_image).pack(
            side="left", fill="x", expand=True, padx=(0, 3))
        ttk.Button(row, text="Status", command=self._status).pack(
            side="left", fill="x", expand=True, padx=(3, 0))

        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Button(row, text="Eject", command=lambda: self._feed(True)).pack(
            side="left", fill="x", expand=True, padx=(0, 3))
        ttk.Button(row, text="Retract", command=lambda: self._feed(False)).pack(
            side="left", fill="x", expand=True, padx=(3, 0))
        self.lines_var = tk.IntVar(value=30)
        ttk.Spinbox(row, from_=1, to=500, textvariable=self.lines_var, width=5).pack(
            side="left", padx=(6, 0))

    def _build_right(self, parent: ttk.Frame):
        ttk.Label(parent, text="PREVIEW", style="Section.TLabel").pack(anchor="w")

        self.preview_canvas = tk.Canvas(parent, bg="#0d0e13", highlightthickness=0,
                                       width=420, height=520)
        self.preview_canvas.pack(fill="both", expand=True, pady=(6, 8))

        self.preview_info = ttk.Label(parent, text="", style="Muted.TLabel")
        self.preview_info.pack(anchor="w")

        self.printer_info = ttk.Label(parent, text="not connected", style="Muted.TLabel")
        self.printer_info.pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------- preview
    def _schedule_preview(self):
        if self._preview_job:
            self.root.after_cancel(self._preview_job)
        self._preview_job = self.root.after(150, self._update_preview)

    def _on_size(self):
        self.size_value.configure(text=f"{float(self.size_scale.get()):.0f}")
        self._schedule_preview()

    def _update_preview(self):
        self._preview_job = None
        try:
            if self.source_image is None:
                text = self.text_input.get("1.0", "end").rstrip("\n") or " "
                size = int(float(self.size_scale.get()))
                source = render_text(text, size)
            else:
                source = self.source_image

            if self.mode_var.get().startswith("4bpp"):
                preview = source
                self.preview_image = source
            else:
                preview = dither(source, self.dither_var.get())
                self.preview_image = preview

            self._draw_preview(preview)
            lines = preview.height
            bpl = 192 if self.mode_var.get().startswith("4bpp") else 48
            extra = " · grayscale" if bpl == 192 else " · 1bpp"
            self.preview_info.configure(
                text=f"{LINE_PIXELS}×{lines} px{extra} · ~{lines} lines of paper")
        except Exception as exc:  # keep the GUI alive on bad input
            self._append_log(f"preview error: {exc}")

    def _draw_preview(self, img: Image.Image):
        canvas = self.preview_canvas
        canvas.delete("all")
        cw = max(canvas.winfo_width(), 200)
        ch = max(canvas.winfo_height(), 200)
        scale = min(1.0, (cw - 24) / img.width, (ch - 24) / img.height)
        w = max(1, int(img.width * scale))
        h = max(1, int(img.height * scale))
        shown = img.resize((w, h), Image.Resampling.NEAREST)
        self._preview_photo = ImageTk.PhotoImage(shown)
        x = (cw - w) // 2
        y = 12
        canvas.create_rectangle(x - 6, y - 6, x + w + 6, y + h + 6,
                                fill="white", outline="")
        canvas.create_image(x, y, image=self._preview_photo, anchor="nw")

    # -------------------------------------------------------------- actions
    def _toggle_connect(self):
        if self.connected:
            self._run(self._do_disconnect())
        else:
            self._run(self._do_connect())

    async def _do_connect(self):
        try:
            await self.printer.connect()
            self.bridge.post("connected", True)
            status = await self.printer.get_status()
            self.bridge.post("status", status)
        except Exception as exc:
            self.bridge.post("error", f"connect failed: {exc}")
            await self.printer.disconnect()

    async def _do_disconnect(self):
        await self.printer.disconnect()
        self.bridge.post("connected", False)

    def _status(self):
        if not self.connected:
            self._append_log("Connect the printer first.", "error")
            return
        self._run(self._do_status())

    async def _do_status(self):
        try:
            status = await self.printer.get_status()
            self.bridge.post("status", status)
        except Exception as exc:
            self.bridge.post("error", f"status failed: {exc}")

    def _feed(self, eject: bool):
        if not self.connected:
            self._append_log("Connect the printer first.", "error")
            return
        lines = max(1, int(self.lines_var.get()))
        coro = self.printer.eject_paper(lines) if eject else self.printer.retract_paper(lines)
        self._run(coro, done_msg=f"{'Ejecting' if eject else 'Retracting'} {lines} lines")

    def _load_image(self):
        path = filedialog.askopenfilename(
            title="Choose an image",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tga"),
                       ("All files", "*.*")])
        if not path:
            return
        try:
            self.source_image = load_image(path)
            self._update_preview()
            self._append_log(f"loaded image: {path}")
        except Exception as exc:
            self._append_log(f"image error: {exc}", "error")

    def _print_label(self):
        if not self.connected:
            self._append_log("Connect the printer first.", "error")
            return
        if self.busy:
            return
        if self.preview_image is None:
            return

        grayscale = self.mode_var.get().startswith("4bpp")
        img = self.preview_image
        packed = pack_4bpp(img) if grayscale else pack_1bpp(img)
        bpl = 192 if grayscale else 48
        mode = 2 if grayscale else 0
        intensity = int(float(self.intensity_scale.get()))

        self._set_busy(True)

        def finished(_result):
            # runs on the BLE loop thread - only post to the UI queue from here
            self.bridge.post("log", "print finished")
            self.bridge.post("done", None)

        self._print_future = self._run(self.printer.print_bitmap(
            packed, bpl, mode=mode, intensity=intensity,
            progress=lambda sent, total: self.bridge.post("progress", (sent, total)),
        ), on_done=finished)

    def _cancel_print(self):
        if self._print_future is not None and not self._print_future.done():
            self._print_future.cancel()
        if self.connected:
            self._run(self.printer.cancel_print())
        self._append_log("print cancelled")
        self._set_busy(False)

    def _clear_text(self):
        self.text_input.delete("1.0", "end")
        self.source_image = None
        self._update_preview()

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _set_busy(self, busy: bool):
        self.busy = busy
        self.print_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    # ------------------------------------------------------------- bridge
    def _run(self, coro, on_done=None, done_msg=None):
        fut = self.bridge.submit(coro)

        def callback(f):
            try:
                result = f.result()
            except concurrent.futures.CancelledError:
                self.bridge.post("log", "operation cancelled")
            except Exception as exc:
                self.bridge.post("error", str(exc))
            else:
                if done_msg:
                    self.bridge.post("log", done_msg)
                if on_done:
                    on_done(result)

        fut.add_done_callback(callback)
        return fut

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _handle(self, kind, payload):
        if kind == "log":
            self._append_log(payload)
        elif kind == "error":
            self._append_log(payload, "error")
            self._set_busy(False)
        elif kind == "connected":
            self.connected = bool(payload)
            if self.connected:
                self.status_pill.configure(text="●  connected", bg="#12321f", fg=GREEN)
                self.connect_btn.configure(text="Disconnect")
            else:
                self.status_pill.configure(text="●  offline", bg="#3a2030", fg=RED)
                self.connect_btn.configure(text="Connect printer")
                self.printer_info.configure(text="not connected")
        elif kind == "status":
            battery = payload.get("battery")
            temp = payload.get("temperature")
            detail = payload.get("detail", "?")
            ok = payload.get("ok", False)
            text = f"{detail} · battery {battery}% · {temp}°C"
            self.printer_info.configure(text=text)
            self._append_log(f"printer: {text}", "ok" if ok else "error")
        elif kind == "progress":
            sent, total = payload
            pct = sent * 100 // max(1, total)
            self.printer_info.configure(text=f"sending data… {pct}%")
            if sent >= total:
                self._append_log("data sent, waiting for print to finish…")
        elif kind == "done":
            self._set_busy(False)

    def _append_log(self, msg: str, tag: str | None = None):
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {msg}\n", tag or ())
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _on_close(self):
        try:
            self.bridge.shutdown()
        finally:
            self.root.destroy()


def main():
    root = tk.Tk()
    CatPrinterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
