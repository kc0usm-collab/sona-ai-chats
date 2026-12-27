"""A chat with a service that wants a key: Gemini Chat (Google) and Grok
Chat (xAI). The key is kept in a file only the person can read, and goes
nowhere but to its service. Messages go straight there over HTTPS."""

import os
import threading

from sonaagent.common import clip, one_line, plain, suggest_request, suggestions_in

from .chat import CONFIG, SUGGEST, ChatAgent, ChatBackend
from .web import Refused, Request, Stopped, Unreachable

# Seconds to wait before trying again when the service is too busy.
AGAIN = (2, 6)


class KeyedAgent(ChatAgent):
    """What the window says about the key, and the window to type it in."""

    service = ""            # whose key it is: "Google"
    key_file = None         # its file in ~/.config/sona
    key_variables = ()      # else: these of the environment
    key_page = ""           # the web page where a key is made
    key_needed = ""         # said when there is no key yet
    key_note = ""           # how to get one, in the window to type it in
    sign_in_label = "S_ign in with a key..."

    def __init__(self):
        self.refused = None     # the key the service did not accept, and
        self.why = ""           # ... why, in its words

    # ----- a service's own -----
    def fetch_models(self, request, key):
        """The models this key can use, from the service: for
        KeyedBackend.take_models. Also the way to check a key."""
        raise NotImplementedError

    def short_answer(self, request, key, ui, told, asked):
        """The answer to one small question apart from the conversation."""
        raise NotImplementedError

    def bad_key(self, e):
        """Whether a Refused means that the key is no good."""
        return e.status == 401

    # ----- the key -----
    def key(self):
        """The key saved in this window, or else the environment's."""
        try:
            with open(os.path.join(CONFIG, self.key_file)) as f:
                key = f.read().strip()
        except (OSError, ValueError):
            key = ""
        return key or next((k for k in (os.environ.get(name, "").strip()
                                        for name in self.key_variables) if k), "")

    def key_saved(self):
        return os.path.exists(os.path.join(CONFIG, self.key_file))

    def keep_key(self, key):
        os.makedirs(CONFIG, exist_ok=True)
        path = os.path.join(CONFIG, self.key_file)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
        os.replace(path + ".tmp", path)

    def refuse(self, key, e):
        self.refused, self.why = key, plain(e.message).strip()

    @property
    def not_signed_in_words(self):
        if self.refused and self.refused == self.key():
            return (f"{self.service} did not accept your key"
                    + (f". It says: {self.why.rstrip('.')}" if self.why else "")
                    + ". Press Alt+I, the Sign in button, to give another one, or the same one "
                    "once more: a key that was just made can take a minute to work.")
        return self.key_needed

    def sign_in_state(self):
        # Whether a key works shows when it is used: None.
        key = self.key()
        return False if not key or key == self.refused else None

    def sign_in(self, ui):
        self.key_dialog(ui)
        return False

    def more_rows(self, ui):
        return [[ui.button("API _key...", lambda: self.key_dialog(ui))]]

    def key_dialog(self, ui):
        """The window to type the key in. It is tried out before it is
        kept, so a slip is noticed here and not at the next message."""
        Gtk = ui.Gtk
        saved, SAVE, PAGE, FORGET, CHECKED = self.key_saved(), 1, 2, 3, 4
        d = Gtk.Dialog(title=f"Your key for {ui.agent.title}", transient_for=ui, modal=True)
        d.add_button("_Cancel", Gtk.ResponseType.CANCEL)
        if saved:
            d.add_button("_Remove the saved key", FORGET)
        d.add_button("_Get a key", PAGE)
        d.add_button("_Save the key", SAVE)
        d.set_default_response(SAVE)
        area = d.get_content_area()
        area.set_border_width(8)
        words = ("A key is saved already. Type another one to use that instead. "
                 if saved else "") + self.key_note
        label = Gtk.Label(label=words, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(60)
        area.pack_start(label, False, False, 4)
        entry = Gtk.Entry()
        entry.set_visibility(False)
        entry.set_activates_default(True)
        entry.set_width_chars(50)
        entry.get_accessible().set_name(f"Key from {self.service}")
        entry.get_accessible().set_description(words)
        # What is pasted here is not read out: say that it arrived. (The
        # text comes a moment after the key press.)
        entry.connect("paste-clipboard", lambda e: ui.GLib.timeout_add(300, lambda: ui.announce(
            f"{len(e.get_text())} characters in the box.") and False))
        area.pack_start(ui.labelled(f"_Key from {self.service}:", entry), False, False, 0)
        area.pack_start(entry, False, False, 4)
        d.show_all()
        entry.grab_focus()
        checking = {}       # the key being tried out, and what came of it

        def check(key):
            try:
                outcome = self.fetch_models(Request(self.service), key)
            except (Refused, Unreachable, Stopped) as e:
                outcome = e
            ui.post(checked, key, outcome)

        def checked(key, outcome):
            if checking.get("key") == key:
                checking["outcome"] = outcome
                d.response(CHECKED)

        while True:
            answer = d.run()
            if answer == PAGE:
                ui.open_link(self.key_page)
            elif answer == SAVE:
                key = entry.get_text().strip().strip("'\"")
                if checking:
                    ui.announce("One moment. The key is being tried out.")
                elif not key:
                    ui.announce("The box is empty. Paste your key first.")
                elif not key.isascii() or not key.isprintable() or " " in key:
                    ui.announce("That is not a key: a key has no spaces and only plain letters, "
                                "digits and signs. Copy it again, and paste it here.")
                else:
                    checking["key"] = key
                    ui.announce(f"Trying the key out with {self.service}.")
                    threading.Thread(target=check, args=(key,), daemon=True).start()
            elif answer == CHECKED:
                key, outcome = checking["key"], checking["outcome"]
                checking.clear()
                if isinstance(outcome, Refused) and self.bad_key(outcome):
                    ui.tell(f"{self.service} did not accept this key. It says: "
                            f"{plain(outcome.message).strip() or 'nothing more'}\n\nCheck that "
                            "all of the key was copied. A key that was just made can take a "
                            "minute to work: then wait a little, and press Save the key again.")
                    continue
                if isinstance(outcome, Exception) and not ui.confirm(
                        f"The key could not be tried out: "
                        f"{outcome if isinstance(outcome, Unreachable) else outcome.message} "
                        "Save it all the same?"):
                    continue
                try:
                    self.keep_key(key)
                except OSError as e:
                    ui.tell(f"The key could not be saved: {e.strerror or e}.")
                    continue
                d.destroy()
                self.refused = None
                self.new_key(ui, None if isinstance(outcome, Exception) else outcome)
                return
            elif answer == FORGET:
                if ui.confirm("Remove the key from this computer? "
                              f"{ui.agent.title} can't answer without one."):
                    try:
                        os.unlink(os.path.join(CONFIG, self.key_file))
                    except OSError as e:
                        ui.tell(f"The key could not be removed: {e.strerror or e}.")
                        continue
                    checking.clear()
                    d.destroy()
                    ui.note("The key is removed from this computer.")
                    if not self.key():
                        ui.sign_in_known(False)
                    return
            else:
                checking.clear()
                d.destroy()
                return

    def new_key(self, ui, models):
        """A key was saved: the window goes on with it."""
        if models is not None:
            ui.backend.known = self.key()
            ui.backend.take_models(models)
        if ui.signed_in is False:
            ui.sign_in_known(True)      # says so, and opens the conversation again
        else:
            ui.note("The new key is saved.")

    # ----- suggested follow-ups -----
    def suggest(self, prompt, reply, holder):
        key = self.key()
        if not key:
            return []
        request = Request(self.service)
        holder[0] = request.stop
        try:
            return suggestions_in(self.short_answer(request, key, self.ui, SUGGEST,
                                                    suggest_request(prompt, reply)))
        except (Refused, Unreachable, Stopped):
            return []


class KeyedBackend(ChatBackend):
    """Sends each message with all that was said before: the service keeps
    nothing of the conversation. Every message has a thread of its own."""

    def __init__(self, ui, agent):
        super().__init__(ui, agent)
        agent.ui = ui
        self.known = None       # the key whose models were asked for

    # ----- a service's own -----
    def ask(self, turn, key, settings, messages):
        """Asks for the reply, in the message's own thread; tells it with
        self.later(turn, self.piece, ...), and self.finish in the end.
        turn.request is the Request to use. Raises web.py's errors."""
        raise NotImplementedError

    def take_models(self, models):
        """What Agent.fetch_models found, in the window's thread."""

    def trouble(self, e):
        """A Refused in plain words, to follow "Gemini could not finish: "."""
        service = self.agent.service
        if e.status == 429:
            # (What the services say here is long, and full of addresses.)
            return ("the limit of your key is reached for now. "
                    + (f"Send it again in {e.wait} seconds." if e.wait and e.wait < 600
                       else "Wait a little, and send it again."))
        said = clip(one_line(plain(e.message), 1000), 400)
        said = f" {service} says: {said}" if said else ""
        if e.status >= 500:
            return f"{service} is too busy, or has a problem. Send it again in a moment.{said}"
        return f"{service} did not take it (error {e.status}).{said}"

    # ----- the work -----
    def opened(self):
        key = self.agent.key()
        if key and key not in (self.known, self.agent.refused):
            self.known = key
            threading.Thread(target=self.learn, args=(key,), daemon=True).start()
        return None

    def learn(self, key):
        """Asks which models there are, once, when the window opens. It
        shows a key that is no good before a message is written, too."""
        try:
            self.ui.post(self.take_models,
                         self.agent.fetch_models(Request(self.agent.service), key))
        except Refused as e:
            if self.agent.bad_key(e):
                self.ui.post(self.no_good, key, e)
        except (Unreachable, Stopped):
            self.known = None       # at the next conversation, then

    def no_good(self, key, e):
        if key == self.agent.key() and self.turn is None:
            self.agent.refuse(key, e)
            self.ui.sign_in_known(False)

    def work(self, turn):
        turn.request = Request(self.agent.service)
        key = self.agent.key()
        if not key:
            self.later(turn, self.fail, "", True)
            return
        threading.Thread(target=self.run, daemon=True, args=(
            turn, key, dict(self.ui.settings), list(self.messages))).start()

    def halt(self, turn):
        turn.request.stop()

    def run(self, turn, key, settings, messages):
        tries = 0
        while True:
            try:
                self.ask(turn, key, settings, messages)
                return
            except Stopped:
                return
            except Unreachable as e:
                self.later(turn, self.fail, str(e))
                return
            except Refused as e:
                if self.agent.bad_key(e):
                    self.later(turn, self.key_refused, key, e)
                    return
                if e.status < 500 or turn.began or tries >= len(AGAIN):
                    self.later(turn, self.fail, self.trouble(e))
                    return
            except Exception as e:  # noqa: BLE001
                # An answer nobody foresaw must not leave the window
                # waiting for ever.
                self.later(turn, self.fail, "something went wrong in this window "
                           f"({type(e).__name__}: {e}).")
                raise
            self.later(turn, lambda _: self.ui.set_status(
                f"{self.agent.service} is busy. Trying again. Escape stops it."))
            try:
                turn.request.wait(AGAIN[tries])
            except Stopped:
                return
            tries += 1

    def key_refused(self, turn, key, e):
        self.agent.refuse(key, e)
        self.fail(turn, "", signed_out=True)

    def say(self, turn, text):
        """A piece of the reply, from the message's thread."""
        if text:
            turn.began = True
            self.later(turn, self.piece, text)
