"""A chat: the Agent (what the window says) and the Backend (what happens
with a message) that Gemini Chat, GPT Chat and Grok Chat start from.

The conversations are kept here, on this computer (store.py), not by the
service: what is in the file is what the assistant is given again when the
conversation is carried on, and what the window shows."""

import datetime
import os
import re
import threading
import time
import urllib.parse

from sonaagent.agent import Agent, Backend
from sonaagent.common import effort_name

from .store import Store

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                      "sona")
DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                    "sona")

# Reasoning effort, in plain words. The assistants' models each have some
# of these.
EFFORTS = {"none": "None: answers at once, without thinking first",
           "minimal": "Minimal: hardly any thinking",
           "low": "Low: quick answers, with little thinking",
           "medium": "Medium: some thinking",
           "high": "High: thinks things through",
           "xhigh": "Extra high: thinks longer, for hard questions",
           "max": "Maximum: thinks as long as it can"}

# What the small request for follow-ups is told (Sona's own words for it
# are about code).
SUGGEST = ("You suggest what a person might say next in a conversation with an AI assistant. "
           "You are given the person's last message and the assistant's reply. Write three "
           "short messages the person could send next. Each must ask for one concrete thing "
           "that follows from this conversation, and the three must differ. If the assistant "
           "asked a question, write three likely answers instead. Write them as the person "
           "would type them: plain text, one per line, twelve words at most. No thanks, no "
           "small talk, no numbering, no quotes, nothing else.")


def files(name):
    """A chat's files: its settings, the messages sent, the numbers of its
    conversations, and the folder where the conversations are."""
    return (os.path.join(CONFIG, name + ".json"), os.path.join(CONFIG, name + "-history.json"),
            os.path.join(CONFIG, name + "-sessions.json"), os.path.join(DATA, name))


def prompt(name, maker, title, more):
    """What the assistant is told before the conversation: the same as
    Claude Chat tells Claude. more: what it can do."""
    today = datetime.date.today().strftime("%A, %B %-d, %Y")
    return (f"You are {name}, an AI assistant made by {maker}. You are talking with a person "
            f"in {title}, a window on Sona, a Linux made for blind people. The person probably "
            "listens through a screen reader, so write plain text: short paragraphs and simple "
            "lists, no tables, no emoji, no decorative symbols, and no headings unless an "
            "answer is long. Keep answers as short as the question allows, and offer more "
            "detail instead of giving it all at once. You can't see or change anything on the "
            f"person's computer. {more} Today is {today}.")


def help_words(name, does, buttons, end):
    """F1's text: the same as Claude Chat's. does: what else the assistant
    can do; buttons: the chat's own; end: what it costs."""
    return (
        f"A conversation with {name}. Type what you want in the message box and press Enter. "
        f"{name}'s reply appears in the conversation and is read aloud when it is finished. "
        f"{does} {name} can't see or change anything on this computer.\n\n"
        "In the message box:\n"
        f"Enter sends the message. While {name} is answering, Enter queues it, and it is sent "
        f"when {name} finishes. Shift+Enter starts a new line. Escape stops {name}.\n"
        "Alt+Up Arrow and Alt+Down Arrow go through the messages you sent before.\n\n"
        "In the conversation:\n"
        "The arrow keys read it like any text. Alt+Up Arrow and Alt+Down Arrow go to the "
        "message before or after, and read it aloud. Enter on a line with a link opens it in "
        "your web browser.\n\n"
        "Anywhere in the window:\n"
        f"F6 goes between the message box and the conversation. F2 says what {name} is doing. "
        "F1 opens this help. Alt+1, Alt+2 and Alt+3 send a suggested follow-up. Alt+M goes to "
        "the message box, Alt+C to the conversation.\n\n"
        "The buttons:\n"
        "Send, and Stop. New conversation starts afresh; the one you leave is kept. Resume "
        "lists your earlier chats, to carry on with one. My messages lists what you sent "
        f"before. Model chooses which {name} answers. Reasoning effort, Control+Shift+E, "
        f"chooses how long {name} thinks before it answers. Copy last reply puts {name}'s last "
        "reply on the clipboard. Save conversation writes the chat to a text file. Read aloud "
        "chooses what is spoken. Suggest follow-ups switches the suggestions on or off. "
        f"{buttons}\n\n"
        f"Linda+Alt+A repeats the last reply (Orca+Alt+A with Orca). {end}")


def page_name(url):
    """A web page as it is said when its title is not known: the words in
    its address, and the website."""
    parts = urllib.parse.urlsplit(url)
    site = (parts.hostname or url).removeprefix("www.")
    for piece in reversed(parts.path.split("/")):
        words = re.sub(r"\.\w{2,5}$", "", urllib.parse.unquote(piece, errors="replace"))
        words = re.sub(r"[-_+\s]+", " ", words).strip()
        if len(re.findall(r"[^\W\d_]", words)) >= 5 and len(words) <= 100:
            return f"{words}, {site}"
    return site


def source_words(sources):
    """The pages an answer came from, (title, address), as the end of a
    reply. The address is shown, to open with Enter, but not read aloud."""
    lines = []
    for title, url in sources[:10]:
        if not title.strip() or title.strip().isdigit():
            title = page_name(url)
        title = " ".join(title.replace("[", "(").replace("]", ")").split())
        lines.append(f"- [{title}]({url.replace('(', '%28').replace(')', '%29')})")
    return "\n\nSources:\n" + "\n".join(lines) if lines else ""


class ChatAgent(Agent):
    """What is the same in the three chats' words."""

    chat = True
    effort = True

    def changed_words(self, ui, kind):
        words = super().changed_words(ui, kind)
        effort = ui.settings.get("effort", "default")
        if kind == "model" and effort != "default" and \
                effort not in dict(ui.backend.effort_rows()):
            # The new model doesn't have the effort that was chosen.
            ui.settings["effort"] = "default"
            ui.save()
            ui.relabel()
            words += (f". Reasoning effort: Default, because this model has no "
                      f"{effort_name(effort).lower()} effort")
        return words


class Turn:
    """One message and its reply, while it is being worked on."""

    def __init__(self, text):
        self.text = text
        self.parts = []         # the reply's finished parts (it may write, search, write)
        self.part = ""          # the part being written now
        self.request = None     # the service's own: what is running for it
        self.began = False      # ... and whether some of the reply has come there


class ChatBackend(Backend):
    """What happens with a message. A service gives it work(), halt() and
    opened(); it tells what comes with piece(), tool(), finish() and
    fail(), in the window's thread, or through later() from another."""

    def __init__(self, ui, agent):
        super().__init__(ui)
        self.agent = agent
        self.store = Store(agent.fixed_folder)
        self.ident = None       # the conversation's number, from its first message on
        self.messages = []      # what was said in it: dicts, as store.py keeps them
        self.turn = None        # the message being worked on
        self.open = False

    # ----- a service's own -----
    def opened(self):
        """A conversation was opened: self.messages is what was said in it
        before. Returns None, or what is wrong, in words."""
        return None

    def work(self, turn):
        """Send turn.text to the assistant, after self.messages. Must
        return at once."""
        raise NotImplementedError

    def halt(self, turn):
        """Stop working on it, if that is still going on."""

    # ----- what the window asks -----
    def start(self, folder, resume=None):
        self.ident = resume
        self.messages = self.store.messages(resume) if resume else []
        self.turn = None
        self.open = True
        return self.opened()

    def running(self):
        return self.open

    def send(self, text):
        if self.turn is not None:
            return False
        if self.ident is None:
            self.ident = self.store.new_name()
            self.ui.session_started(self.ident)
        self.turn = Turn(text)
        self.work(self.turn)
        return True

    def interrupt(self):
        self.drop_turn()
        self.ui.turn_done()

    def end(self):
        self.drop_turn()
        self.open = False

    def drop_turn(self):
        """The message being worked on is let go. It stays in the
        conversation with what came of the reply, so that "go on" or
        "shorter" can be said next."""
        turn, self.turn = self.turn, None
        if turn is not None:
            self.halt(turn)
            self.keep(turn, cut=True)

    def change(self, kind, value):
        return "done"       # it goes with the next message

    def list_conversations(self, done):
        threading.Thread(target=lambda: self.ui.post(done, self.store.conversations()),
                         daemon=True).start()

    def conversation_text(self, conversation, done):
        self.ui.post(done, [
            (m["who"], m["text"] + source_words(m.get("sources") or []))
            for m in self.store.messages(conversation["id"])])

    # ----- what the service tells -----
    def later(self, turn, function, *args):
        """From another thread: function(turn, ...) in the window's own,
        unless the message was stopped meanwhile."""
        self.ui.post(lambda: function(turn, *args) if turn is self.turn else None)

    def piece(self, turn, text):
        """A piece of the reply, as it is written."""
        text = text.encode("utf-8", "replace").decode()     # (no half characters)
        if not turn.part:
            text = text.lstrip()
        if text:
            turn.part += text
            self.ui.reply_piece(text)

    def part_done(self, turn, more=""):
        """The part being written is finished: it is read aloud."""
        part, turn.part = turn.part, ""
        if part:
            turn.parts.append(part.rstrip())
            # (All of it, to the last space: the window looks for what it
            # shows already at the start of this.)
            self.ui.finish_reply(part + more, False)

    def tool(self, turn, words):
        """The assistant does something: words follow "Gemini is "."""
        self.part_done(turn)
        self.ui.tool_line(words)

    def finish(self, turn, sources=(), extra=None, note=""):
        """The whole reply has come. extra: what the service wants back
        with it when the conversation is carried on. note: a word on the
        reply (that it was cut short, say), read after it."""
        self.part_done(turn, source_words(sources) + ("\n\n" + note if note else ""))
        if not turn.parts:
            self.fail(turn, "the answer was empty.")
            return
        self.keep(turn, sources=[list(s) for s in sources], **(extra or {}))
        self.turn = None
        self.ui.turn_done()

    def fail(self, turn, problem, signed_out=False):
        """No answer, or only the beginning of one. problem: what went
        wrong, to follow "Gemini could not finish: "."""
        self.turn = None
        ui = self.ui
        if problem and problem[-1] not in ".!?":
            problem += "."
        if turn.parts or turn.part:
            self.keep(turn, cut=True)
        elif ui.queued:
            # The window puts queued messages back in the message box:
            # this one goes before them.
            ui.queued.insert(0, turn.text)
        else:
            now = ui.box_text().strip()
            ui.fill_box(turn.text + ("\n\n" + now if now else ""))
            problem += " Your message is back in the message box."
        if signed_out:
            # (The window forgets the conversation then, as a service that
            # keeps them has none yet. Ours is here.)
            session = ui.session
            ui.turn_done("", signed_out=True)
            ui.session = session
        else:
            ui.turn_done(problem)

    def keep(self, turn, cut=False, **more):
        """Puts the message, and what there is of its reply, in the
        conversation's file."""
        now = int(time.time())
        new = [{"who": "you", "text": turn.text, "time": now}]
        said = "\n\n".join(turn.parts + ([turn.part.rstrip()] if turn.part else []))
        if said:
            new.append({"who": "them", "text": said, "time": now,
                        **({"cut": True} if cut else {}),
                        **{k: v for k, v in more.items() if v}})
        self.messages += new
        try:
            self.store.add(self.ident, new)
        except OSError as e:
            self.ui.note("This conversation could not be kept on this computer: "
                         f"{e.strerror or e}.")


def in_turns(messages):
    """[(who, text)] with never two after each other from the same one: a
    message that was stopped before any reply came goes with the next."""
    out = []
    for m in messages:
        if out and out[-1][0] == m["who"]:
            out[-1] = (m["who"], out[-1][1] + "\n\n" + m["text"])
        else:
            out.append((m["who"], m["text"]))
    return out
