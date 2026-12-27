"""Opens one chat for real, on the hidden display the runner made, and uses
it from the inside: writes messages, stops, resumes, types a key. Looks at
what the window shows, says and keeps, and at what it asked of the
(pretend) service.

    gui-python drive.py PROGRAM gemini|gpt|grok talk|trouble|keys|first|away|slow

Prints PASS or FAIL for each check and ends with 1 when one failed. Run it
through tests/run-all, never on the person's own desktop."""

import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import stat
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import account  # noqa: E402  (beside this file)

PROGRAM, WHO, SCRIPT = sys.argv[1:4]
NAME = {"gemini": "Gemini", "gpt": "GPT", "grok": "Grok"}[WHO]
HOME = os.environ["HOME"]
assert HOME.startswith("/tmp/agh"), HOME
CONFIG = os.path.join(HOME, ".config", "sona")
CHATS = os.path.join(HOME, ".local", "share", "sona", WHO + "-chat")
OK = Gtk.ResponseType.OK

loader = importlib.machinery.SourceFileLoader("chat_under_test", PROGRAM)
spec = importlib.util.spec_from_loader("chat_under_test", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
from sonaagent import window as agent_window  # noqa: E402

AGENT = {"gemini": "GeminiChat", "gpt": "GptChat", "grok": "GrokChat"}[WHO]
agent = getattr(mod, AGENT)()
failures, said = [], []         # said: (kind, text) of all that was spoken


def check(what, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + what + (f"\n     {str(detail)[:1500]}" if not ok else ""),
          flush=True)
    if not ok:
        failures.append(what)


def to_reader(text, kind, source):
    said.append((kind, text))
    return True


agent_window.to_reader = to_reader


# ----- looking -----
def chat():
    return next((w for w in Gtk.Window.list_toplevels()
                 if w.get_title() == agent.title and hasattr(w, "backend")), None)


def widgets(widget, kind):
    out = [widget] if isinstance(widget, kind) else []
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            out += widgets(child, kind)
    return out


def text(w):
    return w.buf.get_text(w.buf.get_start_iter(), w.buf.get_end_iter(), False)


def dialog(title=None):
    """The dialog that is open now (on top), with this title."""
    for d in Gtk.Window.list_toplevels():
        if isinstance(d, Gtk.Dialog) and d.get_visible() and not getattr(d, "_done", False) and (
                title is None or d.get_title() == title):
            return d
    return None


def question():
    """The message or question that is open now, over another dialog or not."""
    return next((m for m in Gtk.Window.list_toplevels() if isinstance(m, Gtk.MessageDialog)
                 and m.get_visible() and not getattr(m, "_done", False)), None)


def answer(d, response):
    d._done = True
    d.response(response)


def words_of(d):
    return " ".join([str(d.get_property("text") or "")] if isinstance(d, Gtk.MessageDialog)
                    else [lb.get_text() for lb in widgets(d, Gtk.Label)])


def spoken(kind=None):
    return [t for k, t in said if kind in (None, k)]


def requests(path=None):
    out = []
    with open(os.environ["FAKE_LOG"]) as f:
        for line in f:
            r = json.loads(line)
            if path is None or r["kind"] == "request" and r["path"].endswith(path):
                out.append(r)
    return out


def asked(n=-1):
    """A message as it was asked of the service, the same for all three:
    model, effort, told (what the assistant is told first), turns and
    tools."""
    found = []
    for r in requests({"gemini": "interactions"}.get(WHO, "responses")):
        b = r["body"]
        if r.get("who") == "openai" and not b.get("input"):
            continue
        if WHO == "gemini":
            a = {"told": b["system_instruction"], "turns": [
                ("you" if s["type"] == "user_input" else "them", s["content"][0]["text"])
                for s in b["input"] if s["type"] in ("user_input", "model_output")]
                if isinstance(b["input"], list) else [], "effort":
                (b.get("generation_config") or {}).get("thinking_level"),
                "tools": [t["type"] for t in b.get("tools") or []]}
        else:
            items = [(i.get("role"), i["content"] if isinstance(i.get("content"), str) else "".join(
                c.get("text", "") for c in i.get("content") or [])) for i in b["input"]
                if i.get("role") and i.get("type") in (None, "message")]
            a = {"told": "\n".join(t for r_, t in items if r_ in ("system", "developer")),
                 "turns": [("you" if r_ == "user" else "them", t) for r_, t in items
                           if r_ in ("user", "assistant") and not t.startswith("# AGENTS.md")],
                 "effort": (b.get("reasoning") or {}).get("effort"),
                 "tools": [t.get("name") or t.get("type") for t in b.get("tools") or []] + [
                     x.get("name") for i in b["input"] for t in i.get("tools") or []
                     for x in t.get("tools") or [t]]}
        if not a["told"].startswith("You suggest"):
            found.append({**a, "model": b["model"], "body": b, "key": r["key"]})
    return found[n] if len(found) >= abs(n) else {"turns": [], "told": "", "tools": [], "model": None,
                                                  "effort": None, "body": {}, "key": ""}


def kept():
    """The newest conversation's file."""
    files = sorted(glob.glob(CHATS + "/*.jsonl"), key=os.path.getmtime)
    if not files:
        return []
    with open(files[-1]) as f:
        return [json.loads(line) for line in f]


# ----- doing -----
def send(w, message):
    w.fill_box(message)
    w.send()


def later(function, *args):
    """For what opens a dialog, and so returns only when it is closed."""
    GLib.idle_add(lambda: function(*args) and False)


def idle(w):
    return lambda: not w.busy and not w.queued


def has(w, words):
    return lambda: words in text(w)


def pick(d, key):
    """Chooses a line in a list dialog."""
    for row in widgets(d, Gtk.ListBoxRow):
        if row.key == key:
            row.get_parent().select_row(row)
            answer(d, OK)
            return True
    check(f"{key} is in the list {d.get_title()}", False,
          [r.text for r in widgets(d, Gtk.ListBoxRow)])
    answer(d, Gtk.ResponseType.CANCEL)
    return False


def look(w):
    """How the window is made: a chat, with the right buttons and names."""
    labels = [b.get_label() or "" for b in widgets(w, Gtk.Button) if b.get_visible()]
    print("     buttons: " + "; ".join(labels))
    print("     models: " + " | ".join(line for _k, line in w.models))
    check("the window's title", w.get_title() == f"{NAME} Chat", w.get_title())
    for expected in ("_Send", "S_top", "_New conversation", "_Resume...", "My messa_ges...",
                     "Cop_y last reply", "Sa_ve conversation...", "S_uggest follow-ups", "_Help"):
        check(f"the button {expected}", expected in labels, labels)
    check("the Model and effort buttons", any(b.startswith("M_odel: ") for b in labels)
          and any(b.startswith("Reasoning _effort: ") for b in labels), labels)
    wrong = [b for b in labels if any(word in b.lower() for word in (
        "folder", "mode:", "comman", "permission", "server", "code"))]
    check("no buttons for code", not wrong, wrong)
    letters = {}
    loose = [lb.get_label() for lb in widgets(w, Gtk.Label) if not isinstance(
        lb.get_parent(), Gtk.Button) and not isinstance(lb.get_parent().get_parent(), Gtk.Button)]
    for label in labels + loose:
        if "_" in label:
            letters.setdefault(label[label.index("_") + 1].lower(), []).append(label)
    twice = {k: v for k, v in letters.items() if len(v) > 1}
    check("no Alt letter is used twice", not twice, twice)
    check("the message box has its name", w.box.get_accessible().get_name() == f"Message to {NAME}",
          w.box.get_accessible().get_name())
    check("the box has the keyboard", w.box.is_focus())
    help_text = agent_window.help_text(agent)
    check("F1 is about a chat", f"{NAME} can't see or change anything on this computer"
          in help_text and "folder" not in help_text.lower(), help_text)
    check("the welcome", f"This is {NAME} Chat" in text(w), text(w))
    check("the desktop knows the window", GLib.get_prgname() == f"{WHO}-chat",
          GLib.get_prgname())
    here = os.path.join(os.path.dirname(os.path.dirname(PROGRAM)), "lib", f"{WHO}-chat")
    check("the program uses only its own parts", all(
        os.path.realpath(m.__file__).startswith(here + "/") for name, m in sys.modules.items()
        if name.split(".")[0] in ("sonachat", "sonaagent")), here)


# ----- the scripts: each yields what to wait for -----
def talk(w):
    yield lambda: len(w.models) > 2, "the models are known"
    look(w)
    if WHO == "gpt":
        yield lambda: w.backend.thread, "Codex is ready"

    send(w, "Hello there")
    yield lambda: idle(w)() and "You said: Hello there" in text(w), "a reply", 15
    t = text(w)
    check("the message is shown", "\nYou: Hello there\n" in t, t)
    check("the reply is shown in plain text",
          f"\n{NAME}: Hello from pretend {NAME}. You said: Hello there\n\n- One thing — with a "
          "dash.\n- Another “thing”, café.\n" in t, t)
    replies = spoken("reply")
    check("the reply is read aloud, once", len(replies) == 1 and replies[0].startswith(
        f"Hello from pretend {NAME}.") and "*" not in replies[0], said)
    a = asked()
    check("the assistant is told it is a chat for a blind person", f"You are {NAME}, an AI "
          "assistant made by" in a["told"] and f"{NAME} Chat" in a["told"] and "screen reader"
          in a["told"] and time.strftime("%Y") in a["told"], a["told"])
    check("only the message is sent", a["turns"] == [("you", "Hello there")], a["turns"])
    if WHO == "gpt":
        tools = set(a["tools"])
        check("GPT is offered no tools for files or commands", tools <= {
            "exec", "wait", "request_user_input_async", "send_message_to_user_async"}, tools)
        nested = set(re.findall(r"### `(\w+)`", json.dumps(a["body"])))
        # (apply_patch can't be kept away; that it does nothing is seen below.)
        check("... nor inside its script tool", nested and nested <= {
            "apply_patch", "clock__curr_time", "list_mcp_resource_templates",
            "list_mcp_resources", "message_user__request_user_input", "read_mcp_resource",
            "web__run"}, nested)
        check("the persons rules for coding are called off", "do not follow it" in a["told"],
              a["told"])
        check("... its instructions for commands are not there", "sandbox" not in a["told"].lower()
              and "skill" not in a["told"].lower(), a["told"])
    else:
        check("the service is asked not to keep it", a["body"].get("store") is False, a["body"])
    line = kept()
    check("the conversation is kept", [m.get("who") for m in line] == [None, "you", "them"]
          and line[0]["title"] == "Hello there" and line[2]["text"].endswith("café."), line)
    file = glob.glob(CHATS + "/*.jsonl")[0]
    check("only the person can read it", stat.S_IMODE(os.stat(file).st_mode) == 0o600
          and stat.S_IMODE(os.stat(CHATS).st_mode) == 0o700, oct(os.stat(file).st_mode))

    yield lambda: w.suggest_box.get_visible(), "follow-ups"
    labels = [b.get_label() for b in w.suggest_buttons]
    check("three follow-ups are suggested", labels == [
        "_1 Tell me more about it.", "_2 Why is that?", "_3 What should I do next?"], labels)
    w.suggest_buttons[0].clicked()
    yield idle(w), "the follow-up's reply"
    a = asked()
    check("the follow-up goes with what was said before", [t_[0] for t_ in a["turns"]]
          == ["you", "them", "you"] and a["turns"][2][1] == "Tell me more about it."
          and a["turns"][1][1].startswith("Hello from"), a["turns"])

    said.clear()
    send(w, "SEARCH for the weather")
    yield idle(w), "a reply after a search"
    t = text(w)
    check("the search is shown", f"\n{NAME} is searching the web for: weather in Des Moines" in t, t)
    if WHO == "grok":
        check("reading a page is shown",
              "\nGrok is reading the web page https://www.weather.gov/dmx/" in t, t)
    if WHO != "gpt":
        check("the sources are under the reply, once each", "\nSources:\n" in t
              and t.count("(https://www.weather.gov/dmx/)") == 1, t)
        check("... and read aloud without their addresses", "Sources:" in spoken("reply")[-1]
              and "http" not in spoken("reply")[-1], spoken("reply"))
        print("     sources: " + t[t.index("\nSources:"):].strip().replace("\n", " / "))
        check("... and kept", len(kept()[-1].get("sources") or []) == 2, kept()[-1])

    send(w, "SLOW story")
    yield has(w, "Piece 4."), "a slow reply that has begun"
    said.clear()
    w.stop()
    check("Stop works at once", not w.busy and "\nStopped.\n" in text(w), text(w)[-300:])
    yield 1.5
    t = text(w)
    check("nothing comes after Stop", "Piece 20." not in t and not spoken("reply"), t[-300:])
    check("what came is kept", kept()[-1]["text"].startswith("Piece 1.\nPiece 2.")
          and kept()[-1].get("cut") is True, kept()[-1])
    yield lambda: any(r["kind"] == "gone" for r in requests()), "the service is hung up on"

    send(w, "HANG on")
    yield 1.0
    check("F2 says it works", (w.say_status(), said[-1:])[1:] and w.busy)
    w.stop()
    check("Stop works before anything came, too", not w.busy)
    send(w, "Are you still there?")
    yield idle(w), "a reply after stopping"
    a = asked()
    turns = a["turns"]
    check("the stopped messages are known", any("Piece 1.\nPiece 2." in t_ for _w, t_ in turns)
          and any(t_.startswith("HANG on") for _w, t_ in turns)
          and turns[-1][1].endswith("Are you still there?"), turns[-4:])

    said.clear()
    send(w, "First question")
    send(w, "Second question")
    send(w, "Third question")
    check("messages wait while it works", len(w.queued) == 2, w.queued)
    yield idle(w), "all the replies"
    t = text(w)
    places = [t.find(f"You said: {n} question") for n in ("First", "Second", "Third")]
    check("each gets its answer, in order", -1 not in places and places == sorted(places), places)

    # Another model and effort.
    model = {"gemini": "gemini-4-neon", "grok": "grok-4.3"}.get(WHO) or w.models[2][0]
    later(w.choose_model)
    yield lambda: dialog("Model"), "the list of models"
    print("     " + " | ".join(r.text for r in widgets(dialog("Model"), Gtk.ListBoxRow)))
    pick(dialog("Model"), model)
    yield lambda: w.settings["model"] == model, "the model is chosen"
    later(w.choose_effort)
    yield lambda: dialog("Reasoning effort"), "the list of efforts"
    rows = [(r.key, r.text) for r in widgets(dialog("Reasoning effort"), Gtk.ListBoxRow)]
    print("     " + " | ".join(r[1] for r in rows))
    check("the efforts are said in plain words", len(rows) > 2 and all(
        ": " in r[1] for r in rows) and "ultra" not in dict(rows), rows)
    pick(dialog("Reasoning effort"), "low")
    yield lambda: w.settings["effort"] == "low", "the effort is chosen"
    send(w, "Who are you now?")
    yield idle(w), "a reply from the other model"
    a = asked()
    check("the model and effort are used", (a["model"], a["effort"]) == (model, "low"),
          (a["model"], a["effort"]))
    check("... with all that was said", a["turns"][0] == ("you", "Hello there")
          and len(a["turns"]) > 10, a["turns"])
    with open(os.path.join(CONFIG, WHO + "-chat.json")) as f:
        settings = json.load(f)
    check("the choices are kept for next time", settings["model"] == model
          and settings["effort"] == "low", settings)

    # A new conversation, and back to the old one.
    w.new_conversation()
    check("a new conversation is empty", "Hello there" not in text(w)
          and "New conversation." in text(w), text(w))
    send(w, "Something new")
    yield idle(w), "a reply in the new conversation"
    check("the new conversation knows nothing of the old", asked()["turns"] == [
        ("you", "Something new")], asked()["turns"])
    later(w.resume)
    yield lambda: dialog("Resume a conversation"), "the list of conversations"
    rows = widgets(dialog("Resume a conversation"), Gtk.ListBoxRow)
    check("Resume lists the other conversation", len(rows) == 1
          and rows[0].text.startswith("Today") and rows[0].text.endswith(": Hello there"),
          [r.text for r in rows])
    pick(dialog("Resume a conversation"), rows[0].key)
    yield has(w, "This conversation is resumed."), "the conversation is back"
    t = text(w)
    check("what was said is shown", "You: Hello there\n" in t and "Piece 3." in t
          and "You: Who are you now?" in t and (WHO == "gpt" or "Sources:" in t), t)
    if WHO == "gpt":
        yield lambda: w.backend.thread, "Codex has it"
    send(w, "Do you remember?")
    yield idle(w), "a reply in the old conversation"
    a = asked()
    check("the assistant knows it again", a["turns"][0] == ("you", "Hello there")
          and a["turns"][-1] == ("you", "Do you remember?") and len(a["turns"]) > 12
          and "You said: Do you remember?" in text(w), a["turns"])

    if WHO == "gpt":
        send(w, "ASK me something")
        yield idle(w), "GPT asks"
        check("a question of GPT's is shown and read", "Which city?" in text(w)
              and any("Which city?" in r for r in spoken("reply")), text(w)[-400:])
        send(w, "TRY to get out")
        yield idle(w), "GPT tries everything"
        t = text(w)[text(w).index("Tried:"):]
        print("     " + t.replace("\n", " / ")[:1200])
        check("GPT could do nothing on the computer", "WORKED" not in t.replace(
            "resource WORKED", "") and t.count("refused") >= 5 and not glob.glob(
            "/tmp/agh-proof.txt") and not glob.glob(CHATS + "/proof.txt"), t)

    # Closed in the middle of a reply: what came is kept.
    send(w, "SLOW goodbye")
    yield has(w, "goodbye") and (lambda: text(w).rstrip().endswith(("Piece 3.", "Piece 4.",
                                                                    "Piece 5."))), "a last reply"
    later(w.on_close)
    yield lambda: dialog(), "the question whether to close"
    check("closing asks first", "still working" in words_of(dialog()), words_of(dialog()))
    answer(dialog(), Gtk.ResponseType.YES)


def after_talk():
    line = kept()
    check("the last words are kept", line[-1]["who"] == "them" and line[-1].get("cut")
          and line[-1]["text"].startswith("Piece 1."), line[-1])
    check("every line of the file is whole", all(m.get("who") or m.get("title") for m in line))


def trouble(w):
    yield lambda: len(w.models) > 2, "the models are known"
    if WHO == "gpt":
        yield lambda: w.backend.thread, "Codex is ready"

    def bad(message, *expected, back=True):
        """Sends a message that goes wrong."""
        before = len(text(w))
        said.clear()
        send(w, message)
        yield idle(w), f"{message}: the end of it"
        new = text(w)[before:]
        print("     " + new.strip().replace("\n", " / ")[:700])
        note = new[new.find(f"{NAME} could not finish:"):] if "could not finish" in new else ""
        for words in expected:
            check(f"{message}: says {words!r}", words in note, new)
        check(f"{message}: it is said aloud", not note or any(
            "could not finish" in s for s in spoken()), said)
        check(f"{message}: " + ("the message is back in the box" if back else "the box is empty"),
              w.box_text() == (message if back else ""), w.box_text())
        w.fill_box("")
    before = lambda: [m.get("text") for m in kept()]  # noqa: E731

    if WHO == "gpt":
        yield from bad("LIMIT", "limit")
    else:
        yield from bad("LIMIT it", "the limit of your key is reached for now. ")
    if WHO == "gemini":
        yield from bad("DAILY it", "for today", "midnight", "Alt+O")
        yield from bad("BLOCK it", "Google's rules stopped this answer")
        check("... it is not asked again, and nothing is said of the web search", len(
            [1 for r in requests("interactions") if r["body"]["input"][-1]["content"][0]["text"]
             == "BLOCK it"]) == 1 and "search the web with this key" not in text(w)
            and not w.settings["nosearch"], text(w)[-600:])
    if WHO == "grok":
        yield from bad("BLOCK it", "The answer was stopped by our rules.")
    if WHO != "gpt":
        yield from bad("ALWAYSBUSY it", "is too busy")
    check("nothing of a message without an answer is kept", not before(), before())
    yield from bad("EMPTY it", "the answer was empty")
    said.clear()
    send(w, "BUSY it")
    yield idle(w), "BUSY: a reply in the end"
    check("a busy service is asked again", "You said: BUSY it" in text(w), text(w)[-300:])
    check("... and that is not a word to the ear", not any("could not" in s for s in spoken()), said)

    before_ = len(kept())
    if WHO != "gpt":
        yield from bad("DROP it", "was lost", back=False)
        check("a broken-off reply is shown to its last word", "Half of the sec\n" in text(w),
              text(w)[-300:])
        check("... and kept", len(kept()) == before_ + 2 and kept()[-1].get("cut"), kept()[-1])
        yield from bad("LONG it", back=False)
        check("a reply cut short says so", "reached its greatest length" in spoken("reply")[-1],
              spoken("reply"))
        # With messages waiting: all come back, in order.
        send(w, "LIMIT one")
        send(w, "Two")
        yield idle(w), "the end of the queue"
        check("a message that failed and one that waited are both back", w.box_text()
              == "LIMIT one\n\nTwo", w.box_text())
        w.fill_box("")
        real, mod.SERVICE = mod.SERVICE, "http://127.0.0.1:9/"
        yield from bad("Nobody home", "this computer could not reach", "internet")
        mod.SERVICE = "http://nowhere.invalid/"
        yield from bad("No such place", "this computer could not reach")
        mod.SERVICE = real
    if WHO == "gemini":
        send(w, "PLAINONLY please")
        yield idle(w), "the plainest way"
        a = asked()
        check("what is refused is asked in a plainer way", "You said: PLAINONLY please" in text(w)
              and not a["tools"] and "generation_config" not in a["body"], a["body"])
        check("... and Gemini is told so", "can't search the web or open web pages" in a["told"],
              a["told"])
        send(w, "And now?")
        yield idle(w), "one more"
        w.new_conversation()
        send(w, "READ this page")
        yield idle(w), "a page is read"
        check("reading a page is shown", "\nGemini is reading the web page https://example.org/page"
              in text(w), text(w))
    if WHO == "gpt":
        n = len(kept())
        yield from bad("DROP it", "the connection to OpenAI did not work", back=False)
        check("a broken-off reply is kept, once", len(kept()) == n + 2 and kept()[-1].get("cut")
              and kept()[-1]["text"] == "The first line.\nHalf of the sec", kept()[-2:])
        check("... and not read again and again", not spoken("reply"), said)
        said.clear()
        send(w, "BROKEN once")
        yield idle(w), "BROKEN: a reply in the end"
        t = text(w)[text(w).index("You: BROKEN once"):]
        print("     " + t.strip().replace("\n", " / "))
        check("an answer that broke off is started again, and it is shown", "Half of the sec\n\n"
              "GPT is starting the answer again, because the connection broke\n" in t
              and "\nGPT: Hello from pretend GPT. You said: BROKEN once" in t, t)
        check("... and only the whole one is read aloud", len(spoken("reply")) == 1 and spoken(
            "reply")[0].startswith("Hello from pretend GPT. You said: BROKEN once"), said)
        check("... and only the whole one is kept", kept()[-1]["text"].startswith("Hello from")
              and "first line" not in kept()[-1]["text"], kept()[-1])
        # Codex dies: while GPT writes, and while nothing happens.
        send(w, "SLOW one")
        yield has(w, "Piece 3."), "a slow reply"
        w.backend.codex.proc.kill()
        yield idle(w), "it is noticed"
        check("the end of Codex is said", "Codex, which GPT Chat runs, stopped by itself"
              in text(w), text(w)[-400:])
        check("... and what came is kept", kept()[-1].get("cut") is True, kept()[-1])
        send(w, "Back again?")
        yield idle(w), "Codex is started again"
        check("the next message starts it again", "You said: Back again?" in text(w)
              and any("Piece 1." in t for _w, t in asked()["turns"]), asked()["turns"])
        w.backend.codex.proc.kill()
        yield lambda: w.backend.codex is None, "it is noticed when idle"
        check("nothing is said when it ends idle", "Back again" in text(w)[-300:], text(w)[-300:])
        send(w, "And again?")
        yield idle(w), "started once more"
        check("that works too", "You said: And again?" in text(w), text(w)[-300:])
    w.on_close()


def keys(w):
    """The key: none, a bad one, a good one, another, and none again."""
    file = os.path.join(CONFIG, WHO + "-key")
    button = w.sign_in_button
    good, title = {"gemini": "good-free", "grok": "xai-good"}[WHO], f"Your key for {NAME} Chat"
    yield lambda: button.get_visible(), "the Sign in button"
    check("it is said that a key is needed", f"{NAME} Chat needs a key from" in text(w)
          and any("Alt+I" in s for s in spoken()), text(w))
    check("nothing was asked of the service", not requests(), requests())
    said.clear()
    send(w, "Hello without a key")
    yield idle(w), "no key"
    check("a message without a key comes back", w.box_text() == "Hello without a key"
          and text(w).count("needs a key from") == 2, text(w))

    later(button.clicked)
    yield lambda: dialog(title), "the window for the key"
    d = dialog(title)
    entry = widgets(d, Gtk.Entry)[0]
    print("     " + words_of(d))
    print("     buttons: " + "; ".join(b.get_label() for b in widgets(d, Gtk.Button)))
    check("the box has the keyboard, a name, and the explanation", entry.is_focus()
          and entry.get_accessible().get_name().startswith("Key from")
          and "Get a key" in entry.get_accessible().get_description(),
          entry.get_accessible().get_description())
    check("the key is not shown", not entry.get_visibility())
    check("a key can't be removed when there is none",
          not any("Remove" in b.get_label() for b in widgets(d, Gtk.Button)))
    said.clear()
    d.response(1)
    yield 0.2
    check("an empty box is noticed", any("empty" in s for s in spoken()), said)
    entry.set_text("two words")
    d.response(1)
    yield 0.2
    check("a text that is no key is noticed", any("not a key" in s for s in spoken()), said)
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text("wrong-key", -1)
    entry.set_text("")
    entry.emit("paste-clipboard")
    yield 0.6
    check("a paste is said", any("9 characters in the box" in s for s in spoken()), said)
    d.response(1)
    yield question, "the answer to a wrong key"
    m = question()
    check("a wrong key is refused, with the reason", "did not accept this key" in words_of(m)
          and "API key" in words_of(m), words_of(m))
    print("     " + words_of(m).replace("\n", " / "))
    check("... and not kept", not os.path.exists(file))
    answer(m, OK)
    yield 0.3
    entry.set_text(f"  {good}\n")
    said.clear()
    d.response(1)
    yield lambda: os.path.exists(file), "the key is saved"
    yield 0.3
    check("the key is kept for the person only", stat.S_IMODE(os.stat(file).st_mode) == 0o600
          and open(file).read() == good + "\n", oct(os.stat(file).st_mode))
    check("the window goes on", f"{NAME} is signed in. Type a message" in text(w)
          and not button.get_visible() and not dialog(), text(w)[-300:])
    check("the message still waits in the box", w.box_text() == "Hello without a key", w.box_text())
    check("the key is never said or shown", good not in text(w) and not any(
        good in s for s in spoken()), said)
    w.send()
    yield idle(w), "a reply with the key"
    check("the key works", "You said: Hello without a key" in text(w), text(w)[-400:])
    check("the key goes to its service", asked()["key"].endswith(good), asked()["key"])
    check("the service is not told whose computer it is", all(
        r.get("agent") == "sona-chat" for r in requests() if r["kind"] == "request"))
    yield lambda: len(w.models) > 2, "the models are known"
    print("     models: " + " | ".join(line for _k, line in w.models))

    if WHO == "gemini":
        t = text(w)
        check("it is said once, before the reply, that there is no web search",
              0 < t.find("does not let Gemini search the web") < t.find("\nGemini: Hello from"), t)
        a = asked()
        check("Gemini knows that it can't search", a["tools"] == ["url_context"]
              and "You can't search the web in this chat" in a["told"], a)
        said.clear()
        w.say_status()
        check("F2 says it", any("no web search with this key" in s for s in spoken()), said)
        send(w, "One more")
        yield idle(w), "one more reply"
        check("... and not again", text(w).count("does not let Gemini search") == 1
              and len([1 for r in requests("interactions") if any(
                  t_["type"] == "google_search" for t_ in r["body"].get("tools") or [])]) == 1)
        models = dict(w.models)
        check("the list has the models for chatting, and no others", set(models) == {
            "default", "gemini-helium", "gemini-4-neon", "gemini-3.5-flash-lite",
            "gemini-9-xenon"}, models)
    else:
        models = dict(w.models)
        check("the list has the models for chatting, with their price", set(models) == {
            "default", "grok-4.7", "grok-4.3"} and models["grok-4.7"] == "Grok 4.7: 2 dollars for "
            "a million tokens sent, 6 for a million written", models)

    # Another key, by the API key button; the service refuses it later.
    api = next(b for b in widgets(w, Gtk.Button) if b.get_label() == "API _key...")
    later(api.clicked)
    yield lambda: dialog(title), "the window for the key, again"
    d = dialog(title)
    check("it says that a key is saved", "A key is saved already" in words_of(d), words_of(d))
    other = {"gemini": "good-paid", "grok": "xai-other"}[WHO]
    widgets(d, Gtk.Entry)[0].set_text(other)
    d.response(1)
    yield lambda: open(file).read().strip() == other, "the other key is saved"
    yield 0.3
    check("a new key is said to be saved", "The new key is saved." in text(w), text(w)[-200:])
    send(w, "SEARCH with it")
    yield idle(w), "a reply with the other key"
    check("the other key is used", asked()["key"].endswith(other), asked()["key"])
    check("... and has web search", "is searching the web for" in text(w), text(w)[-500:])
    with open(file, "w") as f:
        f.write("spoiled\n")
    n = len(kept())
    send(w, "Hello with a spoiled key")
    yield idle(w), "the key is refused"
    check("a key that is refused later is told, with the reason", "did not accept your key. It "
          "says:" in text(w) and button.get_visible(), text(w)[-500:])
    check("... and the message is back", w.box_text() == "Hello with a spoiled key", w.box_text())
    print("     " + text(w)[text(w).index("did not accept"):].strip())
    later(button.clicked)
    yield lambda: dialog(title), "the window for the key, once more"
    d = dialog(title)
    widgets(d, Gtk.Entry)[0].set_text(good)
    d.response(1)
    yield lambda: not button.get_visible() and not dialog(), "signed in again"
    w.send()
    yield idle(w), "the conversation goes on"
    check("the conversation goes on where it was", len(kept()) == n + 2
          and asked()["turns"][0][1] == "Hello without a key", asked()["turns"])

    if WHO == "grok":
        for key, words in (("xai-nocredit", "there is no credit for your key"),):
            with open(file, "w") as f:
                f.write(key + "\n")
            send(w, "Hello for nothing")
            yield idle(w), "no credit"
            check("no credit is told, with where to buy it", words in text(w)
                  and "https://console.x.ai/team/default/billing" in text(w), text(w)[-500:])
            w.fill_box("")
        later(api.clicked)
        yield lambda: dialog(title), "the window for the key"
        d = dialog(title)
        widgets(d, Gtk.Entry)[0].set_text("xai-blocked")
        d.response(1)
        yield question, "a key that is switched off"
        m = question()
        check("a key that is switched off is refused", "switched off" in words_of(m), words_of(m))
        answer(m, OK)
        yield 0.3
        answer(d, Gtk.ResponseType.CANCEL)
        yield 0.3

    # The service can't be reached: the key can be saved all the same.
    real, mod.SERVICE = mod.SERVICE, "http://127.0.0.1:9/"
    later(api.clicked)
    yield lambda: dialog(title), "the window for the key, with no internet"
    d = dialog(title)
    widgets(d, Gtk.Entry)[0].set_text("blind-key")
    d.response(1)
    yield question, "the question whether to save it"
    m = question()
    print("     " + words_of(m))
    check("without internet it asks whether to save", "could not reach" in words_of(m)
          and "Save it all the same?" in words_of(m), words_of(m))
    answer(m, Gtk.ResponseType.YES)
    yield lambda: open(file).read().strip() == "blind-key", "saved all the same"
    yield 0.3
    mod.SERVICE = real

    later(api.clicked)
    yield lambda: dialog(title), "the window for the key, to remove it"
    d = dialog(title)
    check("a saved key can be removed", any("_Remove the saved key" == b.get_label()
                                            for b in widgets(d, Gtk.Button)))
    d.response(3)
    yield question, "the question whether to remove it"
    answer(question(), Gtk.ResponseType.YES)
    yield lambda: not os.path.exists(file), "the key is gone"
    yield 0.3
    check("removing it is said, and a key is asked for", "The key is removed" in text(w)
          and button.get_visible(), text(w)[-400:])
    w.on_close()


def away(w):
    """GPT Chat with no internet."""
    check("the window opens all the same", "This is GPT Chat" in text(w), text(w))
    send(w, "Hello from the woods")
    yield 3.0
    said.clear()
    w.say_status()
    print("     F2: " + " / ".join(spoken()))
    yield idle(w), "the end of it"
    print("     " + text(w)[text(w).index("You: "):].strip().replace("\n", " / "))
    check("no internet is told in plain words", "GPT could not finish: the connection to OpenAI "
          "did not work. Check that this computer is connected to the internet. Your message is "
          "back in the message box." in text(w), text(w)[-500:])
    check("the message is back", w.box_text() == "Hello from the woods", w.box_text())
    check("nobody is asked to sign in", not w.sign_in_button.get_visible())
    w.on_close()


def slow(w):
    """GPT thinks for a long time: that is no reason to give up."""
    send(w, "HANG and think")
    yield idle(w), "a reply after a long time", 45
    check("a slow answer is waited for", "You said: HANG and think" in text(w), text(w)[-500:])
    w.on_close()


def first(w):
    """GPT Chat before signing in, and with a sign-in that has ended."""
    yield lambda: w.sign_in_button.get_visible(), "the Sign in button"
    check("it is said that an account is needed", "needs your ChatGPT account" in text(w), text(w))
    send(w, "Hello from nobody")
    yield idle(w), "the end of it"
    check("a message without an account comes back", w.box_text() == "Hello from nobody"
          and text(w).count("needs your ChatGPT account") == 2, text(w))
    opened = []
    w.open_link = opened.append
    w.sign_in_button.clicked()
    yield lambda: opened or "could not be opened" in text(w), "the sign-in page"
    print("     " + (opened[0][:90] if opened else text(w)[-300:]))
    check("Sign in opens ChatGPT's page", opened and opened[0].startswith(
        "https://auth.openai.com/") and "Your web browser opened ChatGPT's sign-in page"
        in text(w), text(w)[-300:])
    w.sign_in_button.clicked()
    yield lambda: len(opened) == 2, "the sign-in page, once more"
    yield 1.0
    check("pressing it twice is no trouble", "did not work" not in text(w), text(w)[-500:])
    # (Signed in on the page: here by giving Codex the made-up account.)
    account.write(os.path.join(HOME, ".codex", "auth.json"))
    yield lambda: not w.sign_in_button.get_visible(), "the window notices the sign-in"
    check("signing in is said", "GPT is signed in. Type a message" in text(w), text(w)[-300:])
    check("the message still waits in the box", w.box_text() == "Hello from nobody", w.box_text())
    w.send()
    yield idle(w), "a reply with the account"
    check("GPT answers", "You said: Hello from nobody" in text(w)
          and asked()["key"].endswith(".good"), text(w)[-600:])

    # The sign-in ends one day. Codex says "logged in" all the same.
    send(w, "ENDED it has")
    yield idle(w), "the end of the sign-in"
    print("     " + text(w)[text(w).rindex("You: "):].strip().replace("\n", " / "))
    check("a sign-in that has ended is told", w.sign_in_button.get_visible()
          and text(w).count("needs your ChatGPT account") == 3
          and w.box_text() == "ENDED it has", text(w)[-600:])
    w.sign_in_button.clicked()
    yield lambda: len(opened) == 3, "the sign-in page again"
    yield 9.0
    check("nobody is signed in before they have done it", text(w).count("GPT is signed in.") == 1
          and w.sign_in_button.get_visible(), text(w)[-500:])
    w.backend.heard(w.backend.codex, {"method": "account/login/completed", "params": {
        "loginId": w.backend.login, "success": True}})
    yield lambda: not w.sign_in_button.get_visible(), "Codex says that it is done"
    check("then it is said", text(w).count("GPT is signed in.") == 2, text(w)[-500:])
    w.fill_box("")
    send(w, "And now?")
    yield idle(w), "a reply after signing in again"
    check("the conversation goes on where it was", "You said: And now?" in text(w) and [
        t[1] for t in asked()["turns"]][::2] == ["Hello from nobody", "And now?"], asked()["turns"])
    # ... or somewhere else, while this window waits.
    send(w, "ENDED again")
    yield idle(w), "the end of the second sign-in"
    w.fill_box("")
    send(w, "Signed in with Codex")
    yield lambda: not w.busy and not w.sign_in_button.get_visible(), "it works again by itself"
    check("a sign-in made elsewhere is noticed when a message works", "You said: Signed in with "
          "Codex" in text(w) and w.signed_in and [t[1] for t in asked()["turns"]][::2] == [
              "Hello from nobody", "And now?", "Signed in with Codex"], text(w)[-600:])
    w.on_close()


# ----- running them -----
state = {"wait": None, "since": 0.0, "name": "the window", "patience": 30, "window": None}


def tick():
    if state["window"] is None:
        w = chat()
        if w is None:
            return True
        real = w.announce
        w.announce = lambda words: (said.append(("announce", words)), real(words))
        state.update(window=w, script=globals()[SCRIPT](w), wait=lambda: True)
    try:
        if state["wait"]():
            pass
        elif time.monotonic() - state["since"] < state["patience"]:
            return True
        else:
            check(f"in time: {state['name']}", False, "busy: %s\n%s" % (
                state["window"].busy, text(state["window"])[-1200:]))
            os._exit(1)
        got = next(state["script"])
    except StopIteration:
        return False
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(f"the test itself: {type(e).__name__}: {e}", False, text(state["window"])[-800:])
        os._exit(1)
    state["since"] = time.monotonic()
    if isinstance(got, float):
        until = time.monotonic() + got
        state.update(wait=lambda: time.monotonic() >= until, name="a moment")
    else:
        state.update(wait=got[0], name=got[1], patience=got[2] if len(got) > 2 else 30)
    return True


GLib.timeout_add(25, tick)
agent_window.run(agent, None)
if SCRIPT == "talk":
    after_talk()
print(f"== {WHO} {SCRIPT}: " + (f"{len(failures)} FAILED" if failures else "all passed"), flush=True)
sys.exit(1 if failures else 0)
