"""One authenticated upload of an encrypted native staging release."""
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import tempfile
import threading

from scripts.stage_capsule import LIMIT, MAGIC, valid_digest


def server(address, sealed, token, pin):
    if not isinstance(token, str) or len(token) < 32 or (pin != "pending" and not valid_digest(pin)):
        raise ValueError("Transfer requires a strong operator token and a valid initial pin.")
    gate = threading.Lock()
    published = None
    if sealed.exists():
        with sealed.open("rb") as stream:
            published = hashlib.file_digest(stream, "sha256").hexdigest()

    class Transfer(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *_):
            pass

        def send(self, code, size=0):
            self.send_response(code)
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def do_PUT(self):
            nonlocal published
            sha = self.path.removeprefix("/stage-capsule/")
            if self.path != "/stage-capsule/" + sha or not valid_digest(sha) or pin not in ("pending", sha):
                return self.send(404)
            auth = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(auth, ("Bearer " + token).encode()):
                return self.send(403)
            length = self.headers.get("Content-Length", "")
            if (self.headers.get("Transfer-Encoding") or not length.isascii() or not length.isdecimal()
                    or len(length) > 10 or not 1 <= int(length) <= LIMIT):
                return self.send(413)
            if not gate.acquire(blocking=False):
                return self.send(409)
            try:
                if published:
                    return self.send(204 if published == sha else 409)
                with tempfile.TemporaryDirectory(dir=sealed.parent) as tmp:
                    target = Path(tmp) / "upload"
                    digest = hashlib.sha256()
                    left = int(length)
                    with target.open("wb") as stream:
                        while left:
                            block = self.rfile.read(min(left, 256 * 1024))
                            if not block:
                                return self.send(400)
                            digest.update(block)
                            stream.write(block)
                            left -= len(block)
                    with target.open("rb") as stream:
                        prefix = stream.read(len(MAGIC))
                    if prefix != MAGIC or digest.hexdigest() != sha:
                        return self.send(400)
                    target.replace(sealed)
                    published = sha
                return self.send(201)
            finally:
                gate.release()

        def do_HEAD(self):
            return self.do_GET()

        def do_GET(self):
            if self.path == "/healthz":
                return self.send(200)
            if published is None or self.path != "/stage-capsule/" + published:
                return self.send(404)
            with sealed.open("rb") as stream:
                self.send(200, os.fstat(stream.fileno()).st_size)
                if self.command == "GET":
                    shutil.copyfileobj(stream, self.wfile, length=256 * 1024)

    return ThreadingHTTPServer(address, Transfer)


if __name__ == "__main__":
    token = os.environ.pop("PPT_STAGE_UPLOAD_TOKEN")
    pin = os.environ.get("PPT_STAGE_CAPSULE_SHA256", "pending")
    for secret in ("OPENAI_API_KEY", "PPT_STAGE_CAPSULE_KEY", "PPT_STUDIO_USER_PASSWORD",
                   "PPT_AGENT_EVALUATION_TOKEN", "PPT_AGENT_PERSONAL_PASSWORD"):
        os.environ.pop(secret, None)
    with server(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Path("/tmp/staging.sealed"), token, pin) as svc:
        svc.serve_forever()
