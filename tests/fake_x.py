"""A stand-in for X on this PC, for checking real saves without an account or the internet.

`FakeX` is an HTTPS proxy on 127.0.0.1 that answers as x.com and its picture and
video hosts with generated likes. The program under test is not changed in any
way: it is only started with `HTTPS_PROXY` and `REQUESTS_CA_BUNDLE` pointing
here, so its real requests, TLS checks, pacing and file handling run.
`go_offline` breaks every open connection and refuses new ones, which is what
a save sees when the internet drops.

Nothing is forwarded: a host this file does not know is refused and noted in
`unexpected`. Needs `cryptography` and the app's own requirements; used by
`tests/check_save_cycle.py`, not by the unit tests.
"""

import base64
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import socket
import ssl
import struct
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


HOSTS = ("x.com", "api.x.com", "abs.twimg.com", "pbs.twimg.com", "video.twimg.com")
MEDIA_HOSTS = {"pbs.twimg.com", "video.twimg.com"}
ACCOUNT = "luvbox_check"
ACCOUNT_ID = "900000000000000001"
TOKEN = "synthetic" * 4
CSRF = "0123456789abcdef" * 2
PAGE = 4


def make_certificates(folder: Path) -> tuple[Path, Path]:
    """A throwaway authority and one certificate for every host: (authority, server)."""
    now = datetime.now(timezone.utc)
    authority_key, key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LuvBox check authority")])

    def builder(subject, public_key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(name).public_key(public_key)
                .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=7)))

    authority = (builder(name, authority_key.public_key())
                 .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                 .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
                 .add_extension(x509.SubjectKeyIdentifier.from_public_key(authority_key.public_key()), critical=False)
                 .sign(authority_key, hashes.SHA256()))
    server = (builder(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "x.com")]), key.public_key())
              .add_extension(x509.SubjectAlternativeName([x509.DNSName(host) for host in HOSTS]), critical=False)
              .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(authority_key.public_key()), critical=False)
              .sign(authority_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    authority_file, server_file = folder / "authority.pem", folder / "server.pem"
    authority_file.write_bytes(authority.public_bytes(pem))
    server_file.write_bytes(server.public_bytes(pem) + key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return authority_file, server_file


def photo(seed: int, size=(640, 480)) -> bytes:
    """A JPEG whose picture differs for every seed."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", size, ((seed * 53) % 200, (seed * 97) % 200, (seed * 31) % 200))
    draw = ImageDraw.Draw(image)
    for step in range(12):
        left, top = (seed * 41 + step * 89) % size[0], (seed * 67 + step * 61) % size[1]
        draw.ellipse((left, top, left + 90, top + 70), fill=((seed * 7 + step * 40) % 255, step * 20, 200))
    output = io.BytesIO()
    image.save(output, "JPEG", quality=92)
    return output.getvalue()


def video(ffmpeg, folder: Path, name: str, *, seconds: float, size="320x240", bitrate="400k") -> bytes:
    target = folder / f"{name}.mp4"
    subprocess.run([str(ffmpeg), "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size={size}:rate=12", "-t", str(seconds), "-an", "-c:v", "mpeg4",
                    "-b:v", bitrate, "-movflags", "+faststart", str(target)],
                   check=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return target.read_bytes()


def _user(name: str, ident: str) -> dict:
    created = "Mon Jan 01 00:00:00 +0000 2018"
    return {"__typename": "User", "rest_id": ident, "core": {"screen_name": name, "name": name.title(), "created_at": created},
            "avatar": {"image_url": "https://pbs.twimg.com/profile_images/1/a_normal.jpg"},
            "privacy": {"protected": False}, "verification": {"verified": False}, "location": {"location": ""},
            "legacy": {"screen_name": name, "name": name.title(), "description": "", "entities": {}, "created_at": created,
                       "favourites_count": 1, "followers_count": 1, "friends_count": 1, "listed_count": 0,
                       "media_count": 1, "statuses_count": 1}}


def _home_page() -> bytes:
    rows = "C".join(" ".join(str((row * 17 + column * 29) % 256) for column in range(11)) for row in range(16))
    frames = "".join(f'<svg id="loading-x-anim-{index}"><g><path d="M 0"></path><path d="M 10,30 C{rows}"></path></g></svg>'
                     for index in range(4))
    key = base64.b64encode(bytes(range(7, 55))).decode("ascii")
    return (f'<!doctype html><html><head><meta name="twitter-site-verification" content="{key}"/></head><body>{frames}'
            '<script>x={1:"a",20113:"ondemand.s"}[e]+"."+{1:"b",20113:"0f1e2d3c"}[e]</script></body></html>').encode()


_HOME = _home_page()
_ONDEMAND = b"(a[2], 16),(a[12], 16),(a[14], 16),(a[7], 16)"


class FakeX:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.authority, certificate = make_certificates(self.folder)
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._tls.load_cert_chain(certificate)
        self._lock = threading.RLock()
        self._open = set()
        self._listener = None
        self.port = 0
        # Newest like first, as X lists them.
        self.likes = []
        self.media = {}
        # (monotonic time, host, path, Range header) for every request that arrived.
        self.requests = []
        self.unexpected = []
        # path -> bytes sent before `on_cut(path)`; each fires once.
        self.cuts = {}
        self.on_cut = lambda path: None
        self.authorized = True

    # What X holds

    def like(self, tweet_id: int, author: str, items, text="") -> None:
        """Put one liked post on top. `items` are (kind, bytes) with kind photo, video or animated_gif."""
        entities = []
        for number, (kind, content) in enumerate(items, 1):
            name = f"M{tweet_id}x{number}"
            poster = f"/media/{name}.jpg"
            entity = {"type": kind, "media_url_https": "https://pbs.twimg.com" + poster,
                      "original_info": {"width": 640, "height": 480}, "id_str": f"{tweet_id}{number}"}
            if kind == "photo":
                self.media[f"/media/{name}"] = ("image/jpeg", content)
            else:
                path = f"/{'tweet_video' if kind == 'animated_gif' else 'ext_tw_video'}/{name}.mp4"
                self.media[path] = ("video/mp4", content)
                self.media[f"/media/{name}"] = ("image/jpeg", photo(tweet_id % 997))
                entity["video_info"] = {"duration_millis": 2000, "variants": [
                    {"content_type": "application/x-mpegURL", "url": f"https://video.twimg.com/{name}.m3u8"},
                    {"content_type": "video/mp4", "bitrate": 832000, "url": "https://video.twimg.com" + path}]}
            entities.append(entity)
        user = _user(author, str(700000000000000000 + sum(map(ord, author))))
        legacy = {"id_str": str(tweet_id), "user_id_str": user["rest_id"], "full_text": text, "lang": "ko",
                  "conversation_id_str": str(tweet_id), "created_at": "Thu Dec 31 01:02:03 +0000 2026",
                  "favorite_count": 1, "quote_count": 0, "reply_count": 0, "retweet_count": 0, "bookmark_count": 0,
                  "entities": {"hashtags": [], "user_mentions": [], "urls": []},
                  "extended_entities": {"media": entities}}
        with self._lock:
            self.likes.insert(0, {"__typename": "Tweet", "rest_id": str(tweet_id), "core": {"user_results": {"result": user}},
                                  "legacy": legacy, "source": '<a href="">Web</a>', "views": {"count": "1"}})

    def media_path(self, tweet_id: int, number: int) -> str:
        name = f"/M{tweet_id}x{number}"
        return next((path for path in self.media if path.endswith(name + ".mp4")), "/media" + name)

    def media_requests(self, since=0.0) -> list:
        return [row for row in self.requests if row[1] in MEDIA_HOSTS and row[0] >= since]

    # The connection

    def go_online(self) -> None:
        with self._lock:
            if self._listener is not None:
                return
            listener = socket.socket()
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", self.port))
            listener.listen(32)
            self.port = listener.getsockname()[1]
            self._listener = listener
        threading.Thread(target=self._accept, args=(listener,), daemon=True).start()

    def go_offline(self) -> None:
        with self._lock:
            listener, self._listener = self._listener, None
            connections, self._open = self._open, set()
        if listener is not None:
            try:
                listener.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            listener.close()
        for connection in connections:
            try:
                # Reset, not a tidy end: the line is gone.
                connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                      struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                connection.close()
            except OSError:
                pass

    def outage(self, seconds: float) -> None:
        """Offline now, back after `seconds`."""
        self.go_offline()
        timer = threading.Timer(seconds, self.go_online)
        timer.daemon = True
        timer.start()

    def environment(self) -> dict:
        proxy = f"http://127.0.0.1:{self.port}"
        return {"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "NO_PROXY": "", "REQUESTS_CA_BUNDLE": str(self.authority)}

    def _accept(self, listener) -> None:
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            with self._lock:
                if self._listener is not listener:
                    connection.close()
                    return
                self._open.add(connection)
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    @staticmethod
    def _head(stream):
        line = stream.readline(65536).decode("latin-1").strip()
        headers = {}
        while row := stream.readline(65536).decode("latin-1").strip():
            name, _, value = row.partition(":")
            headers[name.strip().lower()] = value.strip()
        return line, headers

    def _serve(self, connection) -> None:
        secure = None
        try:
            connection.settimeout(120)
            with connection.makefile("rb", buffering=0) as plain:
                line, _ = self._head(plain)
            method, _, rest = line.partition(" ")
            host, _, port = rest.split(" ")[0].partition(":")
            if method != "CONNECT" or port != "443" or host not in HOSTS:
                self.unexpected.append(line)
                connection.sendall(b"HTTP/1.1 502 Refused\r\nContent-Length: 0\r\n\r\n")
                return
            connection.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            secure = self._tls.wrap_socket(connection, server_side=True)
            with self._lock:
                # wrap_socket takes the handle over; go_offline must close this one.
                self._open.discard(connection)
                if self._listener is None:
                    return
                self._open.add(secure)
            with secure.makefile("rb") as stream:
                while True:
                    line, headers = self._head(stream)
                    if not line:
                        return
                    path = line.split(" ")[1]
                    self.requests.append((time.monotonic(), host, path, headers.get("range", "")))
                    self._answer(secure, host, path, headers)
        except (OSError, ValueError, IndexError):
            pass
        finally:
            for item in (secure, connection):
                if item is not None:
                    with self._lock:
                        self._open.discard(item)
                    try:
                        item.close()
                    except OSError:
                        pass

    @staticmethod
    def _send(connection, status, kind, body, extra=()):
        rows = [f"HTTP/1.1 {status}", f"Content-Type: {kind}", f"Content-Length: {len(body)}", *extra, "", ""]
        connection.sendall("\r\n".join(rows).encode("latin-1"))
        return body

    def _answer(self, connection, host, path, headers) -> None:
        parts = urlsplit(path)
        if host in MEDIA_HOSTS:
            return self._answer_media(connection, parts.path, headers)
        if host == "abs.twimg.com":
            connection.sendall(self._send(connection, "200 OK", "text/javascript", _ONDEMAND))
            return
        cookies = dict(item.strip().split("=", 1) for item in headers.get("cookie", "").split(";") if "=" in item)
        if not self.authorized or cookies.get("auth_token") != TOKEN:
            body = json.dumps({"errors": [{"code": 32, "message": "Could not authenticate you"}]}).encode()
            connection.sendall(self._send(connection, "401 Unauthorized", "application/json", body))
            return
        if parts.path == "/i/jf/":
            connection.sendall(self._send(connection, "200 OK", "text/html; charset=utf-8", _HOME))
            return
        variables = json.loads(parse_qs(parts.query).get("variables", ["{}"])[0])
        if parts.path.endswith("/UserByScreenName"):
            user = _user(variables["screen_name"], ACCOUNT_ID)
            payload = {"data": {"user": {"result": user}}}
        elif parts.path.endswith("/Likes"):
            start = int(variables.get("cursor") or 0)
            with self._lock:
                page = self.likes[start:start + PAGE]
            entries = [{"entryId": f"tweet-{tweet['rest_id']}", "sortIndex": str(10**9 - start - index), "content": {
                "itemContent": {"tweet_results": {"result": json.loads(json.dumps(tweet))}}}} for index, tweet in enumerate(page)]
            entries.append({"entryId": f"cursor-bottom-{start + len(page)}", "content": {"value": str(start + len(page))}})
            payload = {"data": {"user": {"result": {"timeline": {"timeline": {"instructions": [
                {"type": "TimelineAddEntries", "entries": entries}]}}}}}}
        else:
            self.unexpected.append(path)
            connection.sendall(self._send(connection, "404 Not Found", "application/json", b"{}"))
            return
        reset = str(int(time.time()) + 900)
        connection.sendall(self._send(connection, "200 OK", "application/json; charset=utf-8", json.dumps(payload).encode(),
                                      ("x-rate-limit-remaining: 400", "x-rate-limit-reset: " + reset)))

    def _answer_media(self, connection, path, headers) -> None:
        kind, content = self.media.get(path) or self.media.get(path.rpartition(".")[0]) or (None, None)
        if content is None:
            connection.sendall(self._send(connection, "404 Not Found", "text/plain", b""))
            return
        start, status, extra = 0, "200 OK", ["Accept-Ranges: bytes", "Last-Modified: Thu, 31 Dec 2026 01:02:03 GMT"]
        if match := re.fullmatch(r"bytes=(\d+)-", headers.get("range", "")):
            start = int(match[1])
            if start >= len(content):
                connection.sendall(self._send(connection, "416 Range Not Satisfiable", "text/plain", b"",
                                              (f"Content-Range: bytes */{len(content)}",)))
                return
            status = "206 Partial Content"
            extra.append(f"Content-Range: bytes {start}-{len(content) - 1}/{len(content)}")
        body = self._send(connection, status, kind, content[start:], extra)
        cut = self.cuts.get(path)
        if cut is not None:
            connection.sendall(body[:cut])
            # Let what was sent arrive: a reset discards what is still on the way.
            time.sleep(1)
            del self.cuts[path]
            self.on_cut(path)
            return
        connection.sendall(body)
