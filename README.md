# Python Desktop Downloader

A Windows desktop application for downloading files from a link, built as a final course project.

## Features

- Enter a download link and choose where to save the file.
- Live progress bar with percentage, downloaded size and total size.
- Pause and resume an active download.
- Stop a download; the partial file is kept.
- Resume a stopped download automatically when the server supports HTTP Range requests.
- Open the folder that contains the downloaded file.

## Technologies

- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) for the graphical interface.
- [Requests](https://requests.readthedocs.io/) for the HTTP download.
- Python threads and queues, so the interface stays responsive during a download.

## Project structure

```
app.py                # GUI (CustomTkinter)
downloader/core.py    # Download engine (Requests), no GUI code
tests/                # Automated tests against a local HTTP server
requirements.txt
```

The download engine does not import the GUI, so it can be tested without a display.

## Run it

Requires Python 3.10 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
python app.py
```

## Run the tests

```bash
pip install pytest
python -m pytest
```

The tests start a small local server, so they need no internet connection.

## How resuming works

While downloading, the data is written to `<file name>.part`. When the download finishes, the file is renamed to its final name. If a `.part` file already exists and the server answers with `Accept-Ranges: bytes`, the next download asks only for the missing bytes. If the server does not support ranges, the download starts again from the beginning.

## Limitations

- Downloads run one at a time.
- Resuming depends on the server. Many servers support it; some do not.
- Some sites that require a login or generate temporary links may not work with a plain link.
