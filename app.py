"""Desktop downloader GUI built with CustomTkinter."""

from __future__ import annotations

import os
import platform
import queue
import subprocess
from tkinter import filedialog

import customtkinter as ctk

from downloader import DownloadError, Downloader, Progress

POLL_MS = 100


def human_size(num_bytes: float | None) -> str:
    if num_bytes is None:
        return "Unknown size"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


class DownloaderApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("File Downloader")
        self.geometry("620x420")
        self.minsize(560, 400)
        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("blue")

        # Worker threads post events here; the Tk thread reads them in _poll().
        self._events: queue.Queue = queue.Queue()
        self._downloader = Downloader(
            on_progress=lambda p: self._events.put(("progress", p)),
            on_status=lambda s: self._events.put(("status", s)),
            on_finished=lambda path: self._events.put(("finished", path)),
            on_error=lambda msg: self._events.put(("error", msg)),
        )
        self._last_folder = os.path.join(os.path.expanduser("~"), "Downloads")
        if not os.path.isdir(self._last_folder):
            self._last_folder = os.path.expanduser("~")
        self._saved_path: str | None = None
        self._paused = False

        self._build_widgets()
        self.after(POLL_MS, self._poll)

    # ----- layout -----------------------------------------------------------

    def _build_widgets(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self, text="Download a file", font=ctk.CTkFont(size=20, weight="bold")
        ).grid(row=0, column=0, padx=24, pady=(20, 10), sticky="w")

        url_frame = ctk.CTkFrame(self, fg_color="transparent")
        url_frame.grid(row=1, column=0, padx=24, sticky="ew")
        url_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(url_frame, text="Download link").grid(row=0, column=0, sticky="w")
        self.url_entry = ctk.CTkEntry(url_frame, placeholder_text="https://example.com/file.zip")
        self.url_entry.grid(row=1, column=0, sticky="ew", pady=(4, 12))

        folder_frame = ctk.CTkFrame(self, fg_color="transparent")
        folder_frame.grid(row=2, column=0, padx=24, sticky="ew")
        folder_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(folder_frame, text="Save to").grid(row=0, column=0, sticky="w")
        self.folder_entry = ctk.CTkEntry(folder_frame)
        self.folder_entry.insert(0, self._last_folder)
        self.folder_entry.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ctk.CTkButton(folder_frame, text="Browse...", width=100, command=self._choose_folder).grid(
            row=1, column=1, padx=(8, 0), pady=(4, 0)
        )

        self.status_label = ctk.CTkLabel(self, text="Ready", anchor="w")
        self.status_label.grid(row=3, column=0, padx=24, pady=(18, 4), sticky="ew")

        self.progress = ctk.CTkProgressBar(self)
        self.progress.set(0)
        self.progress.grid(row=4, column=0, padx=24, sticky="ew")

        self.details_label = ctk.CTkLabel(self, text="", anchor="w")
        self.details_label.grid(row=5, column=0, padx=24, pady=(6, 12), sticky="ew")

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=6, column=0, padx=24, pady=(0, 20), sticky="ew")
        self.start_button = ctk.CTkButton(buttons, text="Start", command=self._start)
        self.start_button.grid(row=0, column=0, padx=(0, 8))
        self.pause_button = ctk.CTkButton(
            buttons, text="Pause", state="disabled", command=self._toggle_pause
        )
        self.pause_button.grid(row=0, column=1, padx=8)
        self.stop_button = ctk.CTkButton(
            buttons, text="Stop", state="disabled", fg_color="gray40", command=self._stop
        )
        self.stop_button.grid(row=0, column=2, padx=8)
        self.open_button = ctk.CTkButton(
            buttons, text="Open folder", fg_color="gray40", command=self._open_folder
        )
        self.open_button.grid(row=0, column=3, padx=8)

    # ----- actions ----------------------------------------------------------

    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.folder_entry.get() or self._last_folder)
        if folder:
            self.folder_entry.delete(0, "end")
            self.folder_entry.insert(0, folder)

    def _start(self) -> None:
        url = self.url_entry.get().strip()
        folder = self.folder_entry.get().strip()
        try:
            self._downloader.start(url, folder)
        except DownloadError as exc:
            self._show_error(str(exc))
            return
        self._paused = False
        self.progress.set(0)
        self.details_label.configure(text="")
        self.start_button.configure(state="disabled")
        self.pause_button.configure(state="normal", text="Pause")
        self.stop_button.configure(state="normal")

    def _toggle_pause(self) -> None:
        if self._paused:
            self._downloader.resume()
            self.pause_button.configure(text="Pause")
        else:
            self._downloader.pause()
            self.pause_button.configure(text="Resume")
        self._paused = not self._paused

    def _stop(self) -> None:
        self._downloader.stop()

    def _open_folder(self) -> None:
        folder = os.path.dirname(self._saved_path) if self._saved_path else self.folder_entry.get()
        if not os.path.isdir(folder):
            self._show_error("That folder does not exist.")
            return
        if platform.system() == "Windows":
            os.startfile(folder)  # type: ignore[attr-defined]
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])

    # ----- events from the worker thread -------------------------------------

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self._events.get_nowait()
                getattr(self, f"_on_{kind}")(payload)
        except queue.Empty:
            pass
        self.after(POLL_MS, self._poll)

    def _on_progress(self, progress: Progress) -> None:
        if progress.percent is None:
            self.progress.configure(mode="indeterminate")
            self.progress.start()
            self.details_label.configure(text=f"Downloaded {human_size(progress.downloaded)}")
            return
        self.progress.configure(mode="determinate")
        self.progress.stop()
        self.progress.set(progress.percent / 100)
        self.details_label.configure(
            text=(
                f"{progress.percent:.1f}%  |  {human_size(progress.downloaded)}"
                f" of {human_size(progress.total)}"
            )
        )

    def _on_status(self, text: str) -> None:
        self.status_label.configure(text=f"Status: {text}")
        if text.startswith("Stopped"):
            self._reset_buttons()

    def _on_finished(self, path: str) -> None:
        self._saved_path = path
        self._reset_buttons()
        self.progress.configure(mode="determinate")
        self.progress.stop()
        self.progress.set(1)
        self.status_label.configure(text=f"Status: Completed - saved as {os.path.basename(path)}")

    def _on_error(self, message: str) -> None:
        self._reset_buttons()
        self._show_error(message)

    def _reset_buttons(self) -> None:
        self._paused = False
        self.start_button.configure(state="normal")
        self.pause_button.configure(state="disabled", text="Pause")
        self.stop_button.configure(state="disabled")

    def _show_error(self, message: str) -> None:
        self.status_label.configure(text=f"Status: Error - {message}")


def main() -> None:
    app = DownloaderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
