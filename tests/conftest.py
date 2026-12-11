import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PAYLOAD = os.urandom(300_000)


class _Handler(BaseHTTPRequestHandler):
    # Set per test server: whether Range requests are honoured.
    supports_ranges = True
    slow = False

    def log_message(self, *args):  # keep test output quiet
        pass

    def do_GET(self):
        if self.path == "/missing":
            self.send_error(404)
            return
        data = PAYLOAD
        range_header = self.headers.get("Range")
        if self.supports_ranges and range_header and range_header.startswith("bytes="):
            start = int(range_header[len("bytes="):].split("-")[0])
            body = data[start:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
        else:
            body = data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", 'attachment; filename="sample app.zip"')
        if self.supports_ranges:
            self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        if self.slow:
            for i in range(0, len(body), 4096):
                self.wfile.write(body[i:i + 4096])
                self.wfile.flush()
                time.sleep(0.005)
        else:
            self.wfile.write(body)


@pytest.fixture
def server():
    """Yields a base URL for a local server with Range support."""
    handler = type("H", (_Handler,), {"supports_ranges": True})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture
def server_no_ranges():
    handler = type("H", (_Handler,), {"supports_ranges": False})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture
def payload():
    return PAYLOAD


@pytest.fixture
def slow_server():
    """Streams the file slowly so tests can pause or stop mid-download."""
    handler = type("H", (_Handler,), {"supports_ranges": True, "slow": True})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
