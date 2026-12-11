"""Core download logic for the desktop downloader (no GUI code here)."""

from .core import Downloader, DownloadError, filename_from_response

__all__ = ["Downloader", "DownloadError", "filename_from_response"]
