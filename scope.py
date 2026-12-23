import json
import struct
from concurrent.futures import ThreadPoolExecutor
import sys
import time
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

import usb.util
from driver.hantek1008 import Hantek1008Raw

URL = "127.0.0.1:18008"
# Baseline from this particular instrument. Never tare against an unknown live load.
BASE = {
    0.02: [
        1945.942,
        1963.092,
        1935.598,
        1939.286,
        1936.044,
        1946.582,
        1953.99,
        1947.59,
    ],
    0.125: [
        1986.266,
        1999.02,
        1976.738,
        1975.898,
        1980.078,
        1986.08,
        1993.508,
        1986.314,
    ],
    1.0: [2065.862, 2068.136, 2053.9, 2050.166, 2053.526, 2057.778, 2066.336, 2055.392],
}


class Instrument:
    device = None
    fast = "--safe-usb" not in sys.argv
    last = 0

    def release(self):
        if self.device:
            try:
                self.device.fast = False
                self.device.close()
            except Exception:
                pass
            finally:
                usb.util.dispose_resources(self.device._dev)
                self.device = None

    def _read(self, us, gains):
        if (
            us not in (100, 200, 500, 1000, 2000, 5000, 10000)
            or len(gains) != 8
            or any(g not in BASE for g in gains)
        ):
            raise ValueError("Invalid capture settings")
        if self.device is None:
            d = Hantek1008Raw(int(us * 1000), gains)
            d.connect()
            self.device = d
            d.init()
            d.fast = self.fast
            self.settings = us, gains
        elif self.settings != (us, gains):
            self.device.configure_capture(int(us * 1000), gains)
            self.settings = us, gains
        raw = self.device.read_burst_bytes()
        stamp = time.time()
        self.last = time.monotonic()
        if len(raw) != 8000 or max(memoryview(raw).cast("H")) > 4095:
            raise IOError("Invalid ADC frame")
        # Little-endian macOS. Header is capture time, 8 zero offsets and timing flag.
        return (
            struct.pack(
                "<10d", stamp, *(BASE[g][i] for i, g in enumerate(gains)), self.fast
            )
            + raw
        )

    def capture(self, us, gains):
        try:
            return self._read(us, gains)
        except Exception:
            retry = self.device is not None and self.device.fast
            self.release()
            if not retry:
                raise
            self.fast = False
            print("USB transfer failed. Retrying with conservative timing.", flush=True)
            try:
                return self._read(us, gains)
            except Exception:
                self.release()
                raise

    def idle(self):
        if self.device and time.monotonic() - self.last > 0.05:
            if time.monotonic() - self.last > 10:
                self.release()
            else:
                try:
                    self.device.keep_alive()
                except Exception:
                    self.release()


def legacy_frame(packet, us, gains):
    # Keep already-open clients and the JSON capture API working.
    stamp, *header = struct.unpack_from("<10d", packet)
    raw = memoryview(packet)[80:].cast("H")
    volts, clipped = [], []
    for i, g in enumerate(gains):
        row = raw[i::8]
        volts.append([round((v - header[i]) * g * 0.01, 8) for v in row])
        clipped.append(min(row) <= 5 or max(row) >= 4090)
    return dict(v=volts, clip=clipped, us=us, gains=gains, timestamp=stamp)


scope = Instrument()


class ScopeServer(HTTPServer):
    # Exactly one owner of USB. Overlap the next burst with delivery and drawing
    # but never run an unbounded capture loop after the tab is closed.
    pending = None
    idle_task = None
    last_request = 0

    def server_activate(self):
        super().server_activate()
        self.worker = ThreadPoolExecutor(max_workers=1)

    def acquire(self, us, gains, stream=None):
        key = (stream, us, tuple(gains))
        pending, self.pending = self.pending, None
        if (
            stream
            and pending
            and pending[0] == key
            and time.monotonic() - pending[1] < 0.4
        ):
            task = pending[2]
        else:
            task = self.worker.submit(scope.capture, us, gains)
        packet = task.result()
        self.last_request = time.monotonic()
        if stream:
            self.pending = (
                key,
                time.monotonic(),
                self.worker.submit(scope.capture, us, gains),
            )
        return packet

    def service_actions(self):
        if time.monotonic() - self.last_request < 0.06:
            return
        if self.idle_task is None or self.idle_task.done():
            self.idle_task = self.worker.submit(scope.idle)

    def server_close(self):
        if hasattr(self, "worker"):
            self.worker.submit(scope.release)
            self.worker.shutdown(wait=True)
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.headers.get("Host") != URL or self.path != "/":
            return self.send_error(404)
        self.reply(
            Path(__file__).with_name("scope.html").read_bytes(),
            "text/html; charset=utf-8",
        )

    def do_POST(self):
        if (
            self.headers.get("Origin") != "http://" + URL
            or self.headers.get("Host") != URL
            or self.path != "/capture"
        ):
            return self.send_error(403)
        try:
            cfg = json.loads(
                self.rfile.read(min(1024, int(self.headers["Content-Length"])))
            )
            us, gains = cfg["us"], cfg["gains"]
            if cfg.get("binary"):
                packet = self.server.acquire(us, gains, cfg.get("stream"))
                return self.reply(packet, "application/octet-stream")
            result = legacy_frame(self.server.acquire(us, gains), us, gains)
        except Exception as exc:
            result = dict(error=str(exc) or "Unexpected USB reply")
        self.reply(json.dumps(result).encode())


if __name__ == "__main__":
    if not __debug__:
        sys.exit("USB checks require Python without -O")
    try:
        server = ScopeServer(("127.0.0.1", 18008), Handler)
    except OSError as exc:
        sys.exit(str(exc))
    print("http://" + URL + "   •   Control-C to quit", flush=True)
    if "--quiet" not in sys.argv:
        webbrowser.open("http://" + URL)
    try:
        server.serve_forever(poll_interval=0.08)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
