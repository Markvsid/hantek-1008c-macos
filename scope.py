import json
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
    .02: [1945.942,1963.092,1935.598,1939.286,1936.044,1946.582,1953.99,1947.59],
    .125: [1986.266,1999.02,1976.738,1975.898,1980.078,1986.08,1993.508,1986.314],
    1.: [2065.862,2068.136,2053.9,2050.166,2053.526,2057.778,2066.336,2055.392],
}


class Instrument:
    device = None

    def release(self):
        if self.device:
            try:
                self.device.close()
            except Exception:
                pass
            finally:
                usb.util.dispose_resources(self.device._dev)
                self.device = None

    def capture(self, us, gains):
        if us not in (100,200,500,1000,2000,5000,10000) or len(gains)!=8 or any(g not in BASE for g in gains):
            raise ValueError("Invalid capture settings")
        if self.device is None:
            d = Hantek1008Raw(int(us*1000), gains)
            d.connect()
            self.device = d
            d.init()
            self.settings = us, gains
        elif self.settings != (us,gains):
            self.device.configure_capture(int(us*1000), gains)
            self.settings = us,gains
        raw = self.device.request_samples_burst_mode()
        volts, clipped = [], []
        for i,g in enumerate(gains):
            row = raw[i]
            if len(row)!=500 or max(row)>4095:
                raise IOError("Invalid ADC frame")
            volts.append([round((v-BASE[g][i])*g*.01, 8) for v in row])
            clipped.append(min(row)<=5 or max(row)>=4090)
        self.last = time.monotonic()
        return dict(v=volts, clip=clipped, us=us, gains=gains, timestamp=time.time())


scope = Instrument()


class ScopeServer(HTTPServer):
    def service_actions(self):
        # Release the interface on pause before the scope watchdog drops USB.
        if scope.device and time.monotonic()-scope.last>1:
            scope.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self, data, mime="application/json"):
        self.send_response(200)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            pass

    def do_GET(self):
        if self.headers.get("Host")!=URL or self.path!="/":
            return self.send_error(404)
        self.reply(Path(__file__).with_name("scope.html").read_bytes(),"text/html; charset=utf-8")

    def do_POST(self):
        if self.headers.get("Origin")!="http://"+URL or self.headers.get("Host")!=URL or self.path!="/capture":
            return self.send_error(403)
        try:
            cfg=json.loads(self.rfile.read(min(1024,int(self.headers["Content-Length"]))))
            result=scope.capture(**cfg)
        except Exception as exc:
            scope.release()
            result=dict(error=str(exc) or "Unexpected USB reply")
        self.reply(json.dumps(result).encode())


if __name__=="__main__":
    if not __debug__:
        sys.exit("USB checks require Python without -O")
    try:
        server=ScopeServer(("127.0.0.1",18008),Handler)
    except OSError as exc:
        sys.exit(str(exc))
    print("http://"+URL+"   •   Control-C to quit",flush=True)
    if "--quiet" not in sys.argv:
        webbrowser.open("http://"+URL)
    try:
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        pass
    finally:
        scope.release()
        server.server_close()
