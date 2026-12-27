"""The conversations, kept on this computer, each in a file of its own.

A file is lines of JSON: first the conversation's title, then a line for
each message. Lines are only ever added at the end, so a file that was
cut short (the power went, say) loses its last line at most."""

import json
import os
import re
import secrets
import time

from sonaagent.common import one_line


class Store:
    """The conversations in one folder. Only the person can read them."""

    def __init__(self, folder):
        self.folder = folder

    def new_name(self):
        """A number for a new conversation. Its file is made with the
        first message."""
        return time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)

    def path(self, ident):
        if not re.fullmatch(r"[\w-]+", ident):
            raise ValueError(f"not a conversation: {ident!r}")
        return os.path.join(self.folder, ident + ".jsonl")

    def add(self, ident, messages):
        """Adds messages: dicts with who ("you" or "them") and text, and
        whatever else the chat wants back with them."""
        os.makedirs(self.folder, mode=0o700, exist_ok=True)
        lines = list(messages)
        fd = os.open(self.path(ident), os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "r+b") as f:
            size = f.seek(0, os.SEEK_END)
            start = b""
            if not size:
                lines.insert(0, {"title": one_line(messages[0]["text"], 100)})
            else:
                f.seek(size - 1)
                if f.read(1) != b"\n":
                    start = b"\n"       # the last line was cut short
            f.write(start + b"".join(json.dumps(line).encode() + b"\n" for line in lines))

    def messages(self, ident):
        """A conversation's messages, oldest first."""
        found = []
        try:
            with open(self.path(ident), "rb") as f:
                for raw in f:
                    message = decoded(raw)
                    if message.get("who") in ("you", "them") and \
                            isinstance(message.get("text"), str):
                        found.append(message)
        except (OSError, ValueError):
            pass
        return found

    def conversations(self):
        """Every conversation, the newest first, as the window's Resume
        list wants them."""
        found = []
        try:
            files = [e for e in os.scandir(self.folder) if e.name.endswith(".jsonl")]
        except OSError:
            return found
        for entry in files:
            try:
                with open(entry.path, "rb") as f:
                    title = decoded(f.readline()).get("title")
                found.append({"id": entry.name[:-len(".jsonl")], "folder": None,
                              "time": entry.stat().st_mtime,
                              "title": title if isinstance(title, str) else "No title"})
            except OSError:
                continue
        return sorted(found, key=lambda c: c["time"], reverse=True)


def decoded(line):
    try:
        data = json.loads(line)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
