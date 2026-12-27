"""Requests to a service on the internet. Each can be stopped from another
thread at any moment (Escape), and what goes wrong comes as one of three
errors: Stopped, Unreachable or Refused."""

import http.client
import json
import re
import socket
import ssl
import threading
import urllib.parse

CONNECT = 20        # seconds to reach the service
PATIENCE = 600      # seconds without a word: a model may think for minutes


class Stopped(Exception):
    """The person stopped it."""


class Unreachable(Exception):
    """The service could not be reached, or the connection was lost. The
    text says which, to follow "Gemini could not finish: "."""


class Refused(Exception):
    """The service answered with an error. status: the web's number for
    it; code: the service's own word; message: what it says; wait: after
    how many seconds to try again, when it says so."""

    def __init__(self, status, code="", message="", wait=None):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message, self.wait = status, code, message, wait


# An error in the middle of a stream has no number, only a word.
NUMBERS = {"authentication": 401, "payment_required": 402, "permission_denied": 403,
           "not_found": 404, "model_not_found": 404, "rate_limit_exceeded": 429,
           "quota_exceeded": 429, "too_many_requests": 429, "api_error": 500,
           "server_error": 500, "service_unavailable": 503, "deadline_exceeded": 504,
           "gateway_timeout": 504}


def refusal(status, data, headers=None):
    """The Refused in an error answer. The shapes there are: Google's
    {"error": {code, message, status, details}}, at times in a list, and
    xAI's {"code": ..., "error": "the words"}."""
    if isinstance(data, list):
        data = data[0] if data else {}
    if not isinstance(data, dict):
        data = {}
    error = data.get("error") or data
    if isinstance(error, str):
        error = {"code": data.get("code"), "message": error}
    if not isinstance(error, dict):
        error = {}
    code = [str(error[k]) for k in ("status", "code", "type") if isinstance(error.get(k), str)]
    wait = (headers.get("Retry-After") if headers is not None else None) or ""
    for detail in error.get("details") or []:
        if isinstance(detail, dict):
            code += [str(detail["reason"])] if detail.get("reason") else []
            code += [str(v.get("quotaId")) for v in detail.get("violations") or []
                     if isinstance(v, dict)]
            wait = str(detail.get("retryDelay") or wait)
    seconds = re.fullmatch(r"(\d+)(\.\d+)?s?", str(wait).strip())
    message = error.get("message")
    if isinstance(error.get("code"), int):
        status = error["code"]
    elif status == 200:
        status = next((NUMBERS[c] for c in code if c in NUMBERS), 400)
    return Refused(status, " ".join(code), message if isinstance(message, str) else "",
                   int(seconds.group(1)) + 1 if seconds else None)


class Request:
    """What is asked of a service for one message: usually one request,
    or a few after each other. stop() ends it, from any thread."""

    def __init__(self, service):
        self.service = service      # its name, for the words of an error
        self.stopped = threading.Event()
        self.sock = self.connection = None

    def stop(self):
        self.stopped.set()
        sock = self.sock
        if sock is not None:
            try:
                # The plain socket's own: what reads from it now is woken
                # up, and finds the connection closed.
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            except OSError:
                pass

    def wait(self, seconds):
        if self.stopped.wait(seconds):
            raise Stopped

    def guarded(self, function, *args):
        """Runs something that uses the connection."""
        try:
            got = function(*args)
        except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:
            if self.stopped.is_set():
                raise Stopped from None
            raise Unreachable(self.words(e)) from e
        if self.stopped.is_set():
            raise Stopped
        return got

    def words(self, e):
        if isinstance(e, ssl.SSLCertVerificationError):
            return (f"the connection to {self.service} is not safe, so it was not used. Check "
                    "that this computer's date and time are right.")
        if isinstance(e, socket.gaierror) or self.sock is None:
            return (f"this computer could not reach {self.service}. Check that it is connected "
                    "to the internet.")
        if isinstance(e, TimeoutError):
            return f"{self.service} did not answer for a long time."
        return f"the connection to {self.service} was lost."

    def open(self, url, headers, body=None):
        """Sends a request (with a body: as JSON) and returns the answer,
        not read yet. Raises Refused when it is an error."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme == "https":
            connection = http.client.HTTPSConnection(
                parts.hostname, parts.port, timeout=CONNECT,
                context=ssl.create_default_context())
        else:
            connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=CONNECT)
        self.sock, self.connection = None, connection
        self.guarded(connection.connect)
        self.sock = sock = connection.sock
        self.guarded(sock.settimeout, PATIENCE)
        # A connection that died without a word (the Wi-Fi went) is noticed
        # after about a minute, not after PATIENCE.
        for option, value in ((socket.TCP_KEEPIDLE, 30), (socket.TCP_KEEPINTVL, 10),
                              (socket.TCP_KEEPCNT, 3)):
            self.guarded(sock.setsockopt, socket.IPPROTO_TCP, option, value)
        self.guarded(sock.setsockopt, socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        path = parts.path + ("?" + parts.query if parts.query else "")
        headers = {"User-Agent": "sona-chat", "Accept": "*/*", **headers}
        if body is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body).encode()
        self.guarded(lambda: connection.request("GET" if body is None else "POST", path,
                                                body=body, headers=headers))
        answer = self.guarded(connection.getresponse)
        if answer.status != 200:
            raw = self.guarded(answer.read, 100000)
            try:
                data = json.loads(raw)
            except ValueError:
                data = {}
            raise refusal(answer.status, data, answer.headers)
        return answer

    def json(self, url, headers, body=None):
        """A request whose answer is one piece of JSON."""
        answer = self.open(url, headers, body)
        raw = self.guarded(answer.read)
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return data if isinstance(data, dict) else {}

    def events(self, url, headers, body):
        """A request answered with a stream of events: their JSON, one
        after the other as they come."""
        answer = self.open(url, headers, body)
        data = []
        while True:
            line = self.guarded(answer.readline)
            if line.startswith(b"data:"):
                data.append(line[5:].strip())
            elif not line.strip():      # the end of an event, or of everything
                whole, data = b"\n".join(data), []
                if whole == b"[DONE]":
                    return
                try:
                    event = json.loads(whole) if whole else None
                except ValueError:
                    event = None
                if isinstance(event, dict):
                    yield event
                if not line:
                    return
