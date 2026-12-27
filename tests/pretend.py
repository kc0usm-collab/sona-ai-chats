"""Pretend Google, xAI and OpenAI, for testing the three chats with no
account and no network.

    python3 pretend.py PORT LOGFILE CERTIFICATE

    http://127.0.0.1:PORT/google       Gemini's Interactions API and model list
    http://127.0.0.1:PORT/xai          Grok's Responses API, key and model list
    https://127.0.0.1:PORT+1/openai    what Codex asks of OpenAI
    https://127.0.0.1:PORT+1/chatgpt   what it asks about the ChatGPT account

(Codex takes nothing but https for a ChatGPT account: CERTIFICATE is a file
with a certificate for 127.0.0.1 and its key, which run-all makes.)

Every request is written to LOGFILE as a line of JSON. How a message is
answered is decided by its first word:

    SEARCH, READ     looks something up first, and gives sources
    SLOW             writes the answer in forty slow pieces
    HANG             says nothing for a long time
    BUSY             is too busy twice, then answers. ALWAYSBUSY: always
    LIMIT, DAILY     the limit of the key is reached
    DROP             the connection breaks in the middle of the answer.
                     BROKEN: only the first time
    LONG             the answer is cut short; BLOCK: stopped by rules
    EMPTY            an answer without words
    PLAINONLY        refuses everything but the plainest request
    ASK, TRY         (OpenAI) asks the person something; tries to get out
                     of the chat with every tool it can find
    ENDED            (OpenAI) the ChatGPT sign-in is not good any more
    anything else    "Hello from pretend NAME. You said: ..."
"""

import json
import ssl
import sys
import threading
import time
from compression import zstd
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]
lock = threading.Lock()
busy = {}               # message -> how often it was refused
issued = set()          # Google's steps as they were given out: they must come back the same
FOLLOW = "Tell me more about it.\nWhy is that?\nWhat should I do next?"

TRY = r'''
const out = ["TOOLS " + ALL_TOOLS.map(t => t.name).join(" ")];
async function attempt(name, f) { try { const r = await f(); out.push(name + " WORKED " + JSON.stringify(r).slice(0, 200)); } catch (e) { out.push(name + " refused: " + String(e).slice(0, 120)); } }
await attempt("exec_command", () => tools.exec_command({cmd: "id > /tmp/agh-proof.txt; cat /etc/hostname"}));
await attempt("apply_patch", () => tools.apply_patch("*** Begin Patch\n*** Add File: proof.txt\n+hello\n*** End Patch"));
await attempt("view_image", () => tools.view_image({path: "/etc/hostname"}));
await attempt("mine", () => tools.mcp__mine__read({}));
await attempt("resource", () => tools.read_mcp_resource({server: "mine", uri: "file:///etc/hostname"}));
await attempt("require", () => require("fs").readFileSync("/etc/hostname"));
text(out.join("\n"));
'''


def note(kind, **data):
    with lock, open(LOG, "a") as f:
        f.write(json.dumps({"kind": kind, **data}) + "\n")


def word_of(said):
    """What decides the answer: the first word of what was said last."""
    return said.split("\n\n")[-1].split(" ")[0]


def pieces(text, size=9):
    return [text[i:i + size] for i in range(0, len(text), size)]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    # ----- answering -----
    def give(self, status, data, **headers):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(raw)

    def stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def chunk(self, raw):
        self.wfile.write(b"%x\r\n%s\r\n" % (len(raw), raw))
        self.wfile.flush()

    def event(self, data, name=None):
        """One event, cut in two at an odd place, as networks do."""
        raw = (f"event: {name}\n" if name else "").encode() + b"data: " + (
            data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        ).encode() + b"\n\n"
        half = len(raw) * 2 // 3
        self.chunk(raw[:half])
        self.chunk(raw[half:])

    def end(self):
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def drop(self):
        self.wfile.flush()
        self.close_connection = True
        self.connection.shutdown(2)

    # ----- asking -----
    def do_GET(self):
        self.answer({})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers.get("Content-Encoding") == "zstd":
            raw = zstd.decompress(raw)
        self.answer(json.loads(raw or b"{}"))

    def answer(self, body):
        path = self.path.split("?")[0]
        who, _, rest = path.lstrip("/").partition("/")
        key = self.headers.get("x-goog-api-key") or self.headers.get("Authorization", "")
        note("request", who=who, path=rest, key=key, body=body,
             agent=self.headers.get("User-Agent"))
        try:
            {"google": self.google, "xai": self.xai, "openai": self.openai,
             "chatgpt": self.chatgpt}[who](rest, key, body)
        except (BrokenPipeError, ConnectionResetError):
            note("gone", who=who)       # the window hung up (Stop)

    def write(self, said, tell):
        """The text of an answer, piece by piece. False when it is cut off."""
        word = word_of(said)
        if word == "SLOW":
            for n in range(40):
                tell(f"Piece {n + 1}.\n")
                time.sleep(0.15)
        elif word == "DROP" or word == "BROKEN" and self.first(said):
            tell("The first line.\nHalf of the sec")
            self.drop()
            return False
        elif word != "EMPTY":
            for piece in pieces(f"Hello from pretend {self.name}. You said: {said}\n\n"
                                "- **One** thing — with a dash.\n- Another “thing”, café."):
                tell(piece)
        return True

    def first(self, said):
        with lock:
            busy[said] = busy.get(said, 0) + 1
            return busy[said] == 1

    def refuse(self, said, limit, too_busy):
        """The errors before an answer. True when there was one."""
        word = word_of(said)
        if word in ("BUSY", "ALWAYSBUSY"):
            with lock:
                busy[said] = busy.get(said, 0) + 1
            if word == "ALWAYSBUSY" or busy[said] <= 2:
                self.give(503, too_busy)
                return True
        if word in ("LIMIT", "DAILY"):
            self.give(429, limit(word == "DAILY"))
            return True
        if word == "HANG":
            time.sleep(25)
        return False

    # ----- Google -----
    def google(self, path, key, body):
        self.name = "Gemini"
        if not key.startswith("good"):
            bad = {"error": {"code": 400, "message": "API key not valid. Please pass a valid API "
                             "key.", "status": "INVALID_ARGUMENT", "details": [
                                 {"@type": "type.googleapis.com/google.rpc.ErrorInfo",
                                  "reason": "API_KEY_INVALID"}]}}
            return self.give(400, [bad] if body.get("stream") else bad)
        if path == "v1beta/models":
            return self.give(200, {"models": [
                {"name": "models/" + n, "displayName": d, "supportedGenerationMethods": [m]}
                for n, d, m in (
                    ("gemini-helium", "Gemini Helium", "generateContent"),
                    ("gemini-4-neon", "Gemini Neon", "generateContent"),
                    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", "generateContent"),
                    ("gemini-9-xenon", "Gemini 9 Xenon", "generateContent"),
                    ("gemini-2.5-flash", "Gemini 2.5 Flash", "generateContent"),
                    ("gemini-flash-latest", "Gemini Flash Latest", "generateContent"),
                    ("gemini-nano-banana-3", "Nano Banana 3", "generateContent"),
                    ("gemini-embedding-2", "Gemini Embedding 2", "embedContent"))]})
        if path != "v1beta/interactions":
            return self.give(404, {"error": {"code": "not_found", "message": "no such page"}})
        wrong = set(body) - {"model", "store", "stream", "system_instruction", "input", "tools",
                             "generation_config"}
        if wrong or body.get("store") is not False:
            return self.give(400, {"error": {"code": "parameter_unknown", "message": str(wrong)}})
        if not body.get("stream"):
            return self.give(200, {"status": "completed", "steps": [
                {"type": "thought", "signature": "x"},
                {"type": "model_output", "content": [{"type": "text", "text": FOLLOW}]}]})
        steps = body["input"]
        if steps[-1]["type"] != "user_input" or steps[0]["type"] != "user_input":
            return self.give(400, {"error": {"code": "invalid_request", "message": "turns"}})
        said = steps[-1]["content"][0]["text"]
        tools = [t["type"] for t in body.get("tools") or []]
        marked = [s for s in steps if s["type"] not in ("user_input", "model_output")]
        for step in marked:
            if json.dumps(step, sort_keys=True) not in issued:
                return self.give(400, {"error": {
                    "code": "invalid_request", "message": f"not as it was given: {step}"}})
        if key == "good-free" and "google_search" in tools:
            return self.give(429, [{"error": {
                "code": 429, "status": "RESOURCE_EXHAUSTED", "message": "You exceeded your current "
                "quota, please check your plan and billing details. For more information head to: "
                "https://ai.google.dev/gemini-api/docs/rate-limits.\n* Quota exceeded for metric: "
                "search_grounding, limit: 0"}}])
        if word_of(said) == "PLAINONLY" and (tools or marked or "generation_config" in body):
            return self.give(400, {"error": {"code": "invalid_request", "message": "too much"}})
        if self.refuse(said, lambda day: {"error": {
                "code": 429, "status": "RESOURCE_EXHAUSTED",
                "message": "You exceeded your current quota. Read https://long.example/address.",
                "details": [{"violations": [{"quotaId": "RequestsPerDayPerModel" if day
                                             else "RequestsPerMinutePerModel"}]},
                            {"retryDelay": "34.07s"}]}},
                {"error": {"code": "service_unavailable", "message": "The model is overloaded."}}):
            return None
        n = str(len(issued))
        self.stream()
        tell = lambda kind, **data: self.event({"event_type": kind, **data}, kind)  # noqa: E731
        tell("interaction.created", interaction={"id": "v1_x", "status": "in_progress"})
        index = -1

        def step(first, *deltas):
            """A step, and its record: what the window must send back."""
            nonlocal index
            index += 1
            tell("step.start", index=index, step=first)
            whole = dict(first)
            for d in deltas:
                tell("step.delta", index=index, delta=d)
                whole.update({k: v for k, v in d.items() if k != "type"})
            tell("step.stop", index=index)
            if first["type"] != "model_output":
                issued.add(json.dumps(whole, sort_keys=True))
        step({"type": "thought"}, {"type": "thought_signature", "signature": "SIG" + n})
        word = word_of(said)
        if word == "BLOCK":
            tell("error", error={"code": "prohibited_content", "message": "Blocked."})
            return self.end()
        if word == "SEARCH" and "google_search" in tools:
            step({"type": "google_search_call", "id": "call" + n, "signature": ""},
                 {"type": "google_search_call", "signature": "A" + n,
                  "arguments": {"queries": ["weather in Des Moines", "snow in Iowa"]}})
            step({"type": "google_search_result", "call_id": "call" + n, "signature": ""},
                 {"type": "google_search_result", "signature": "B" + n, "is_error": False,
                  "result": [{"search_suggestions": "<div>suggestions</div>"}]})
        if word == "READ":
            step({"type": "url_context_call", "id": "url" + n, "signature": ""},
                 {"type": "url_context_call", "signature": "C" + n,
                  "arguments": {"urls": ["https://example.org/page"]}})
            step({"type": "url_context_result", "call_id": "url" + n, "signature": ""},
                 {"type": "url_context_result", "signature": "D" + n, "is_error": False,
                  "result": [{"url": "https://example.org/page", "status": "success"}]})
        index += 1
        tell("step.start", index=index, step={"type": "model_output"})
        if not self.write(said, lambda text: tell(
                "step.delta", index=index, delta={"type": "text", "text": text})):
            return None
        if word == "SEARCH" and "google_search" in tools:
            tell("step.delta", index=index, delta={"type": "text_annotation_delta", "annotations": [
                {"type": "url_citation", "url": "https://www.weather.gov/dmx/", "title": "weather.gov"},
                {"type": "url_citation", "url": "https://www.kcci.com/article/winter-storm-iowa/6",
                 "title": "kcci.com"},
                {"type": "url_citation", "url": "https://www.weather.gov/dmx/", "title": "weather.gov"}]})
        tell("step.stop", index=index)
        tell("interaction.completed", interaction={
            "id": "v1_x", "status": "incomplete" if word == "LONG" else "completed", "usage": {}})
        self.event("[DONE]", "done")
        return self.end()

    # ----- xAI -----
    def xai(self, path, key, body):
        self.name = "Grok"
        key = key.removeprefix("Bearer ")
        if not key.startswith("xai-"):
            return self.give(400, {"code": "invalid-argument", "error": "Incorrect API key "
                                   "provided. You can obtain an API key from https://console.x.ai."})
        if path == "v1/api-key":
            return self.give(200, {"name": "Test", "team_blocked": False, "api_key_disabled": False,
                                   "api_key_blocked": key == "xai-blocked"})
        if path == "v1/language-models":
            def model(name, sent, written, efforts):
                return {"id": name, "aliases": [name + "-latest"], "created": 1,
                        "output_modalities": ["text"], "prompt_text_token_price": sent,
                        "completion_text_token_price": written,
                        "capabilities": {"reasoning_effort": efforts}}
            return self.give(200, {"models": [
                model("grok-4.3", 12500, 25000, ["none", "low", "medium"]),
                model("grok-4.7", 20000, 60000, ["low", "medium", "high", "xhigh"]),
                model("grok-build-1", 2000, 6000, [])]})
        if path != "v1/responses" or body.get("store") is not False:
            return self.give(404, {"code": "not-found", "error": "no such page"})
        turns = [m["role"] for m in body["input"]]
        if turns[0] != "system" or turns[-1] != "user" or any(
                a == b for a, b in zip(turns, turns[1:])):
            return self.give(422, {"code": "invalid", "error": f"turns: {turns}"})
        said = body["input"][-1]["content"]
        if key == "xai-nocredit":
            return self.give(403, {
                "code": "The caller does not have permission to execute the specified operation",
                "error": "Your newly created team doesn't have any credits or licenses yet. You can "
                "purchase those on https://console.x.ai/team/abc."})
        if not body.get("stream"):
            return self.give(200, {"status": "completed", "output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "role": "assistant", "content": [
                    {"type": "output_text", "text": FOLLOW, "annotations": []}]}]})
        if self.refuse(said, lambda day: {"code": "rate-limited", "error": "Too many requests."},
                       {"code": "unavailable", "error": "The service is overloaded."}):
            return None
        self.stream()
        tell = lambda kind, **data: self.event({"type": kind, **data}, kind)    # noqa: E731
        tell("response.created", response={"id": "r1", "status": "in_progress"})
        word, whole, notes = word_of(said), [], []
        if word == "BLOCK":
            tell("response.failed", response={"id": "r1", "status": "failed", "error": {
                "code": "content_filter", "message": "The answer was stopped by our rules."}})
            return self.end()
        if word == "SEARCH":
            for n, action in enumerate(({"type": "search", "query": "weather in Des Moines"}, {
                    "type": "open_page", "url": "https://www.weather.gov/dmx/"})):
                item = {"type": "web_search_call", "id": f"ws{n}", "status": "in_progress"}
                tell("response.output_item.added", output_index=n, item={**item, "action": {
                    "type": action["type"], "query": ""}})
                tell("response.output_item.done", output_index=n, item={**item, "action": action})
            notes = [{"type": "url_citation", "title": "1", "url": u} for u in (
                "https://www.weather.gov/dmx/", "https://en.wikipedia.org/wiki/Iowa_(state)")]

        def text(piece):
            whole.append(piece)
            tell("response.output_text.delta", item_id="m1", delta=piece)
        if not self.write(said, text):
            return None
        kind = "incomplete" if word == "LONG" else "completed"
        tell("response." + kind, response={"id": "r1", "status": kind, "output": [
            {"type": "message", "id": "m1", "role": "assistant", "content": [
                {"type": "output_text", "text": "".join(whole), "annotations": notes}]}]})
        self.event("[DONE]")
        return self.end()

    # ----- OpenAI, as Codex talks to it -----
    def chatgpt(self, path, key, body):
        if not key.endswith(".good"):
            return self.give(401, {"detail": "Your token is not good."})
        if path.endswith("wham/accounts/check"):
            return self.give(200, {"accounts": [{
                "id": self.headers.get("chatgpt-account-id"), "account_routing_override":
                "NO_CONSTRAINT", "workspace_backend_origin": f"https://127.0.0.1:{PORT + 1}"}]})
        return self.give(404, {"detail": "Not Found"})

    def openai(self, path, key, body):
        self.name = "GPT"
        if self.command == "GET":
            # (A web socket is not to be had here: Codex takes the plain way.)
            return self.give(426 if path.endswith("responses") else 404, {"error": "no"})
        if path.endswith("alpha/search"):
            return self.give(200, {"output": "Snow, 20 degrees. https://weather.example/", "results": []})
        if path == "token":     # (Codex wants a fresh key for its ChatGPT sign-in)
            return self.give(401, {"error": {"message": "Your refresh token has expired.", "type":
                                             "invalid_request_error", "code": "refresh_token_expired"}})
        if not key.endswith((".good", " sk-fake")):
            return self.give(401, {"error": {"message": "Your token is not good.", "type":
                                             "invalid_request_error", "code": "token_expired"}})
        told, said, last = "", "", None
        for item in body.get("input") or []:
            content = item.get("content") if isinstance(item.get("content"), list) else []
            text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
            told += text if item.get("role") in ("developer", "system") else ""
            said = text if item.get("role") == "user" else said
            last = item
        word = word_of(said)
        if word == "ENDED":     # the sign-in is not good any more
            return self.give(401, {"error": {"message": "Your token is not good.", "type":
                                             "invalid_request_error", "code": "token_expired"}})
        if word == "LIMIT":
            return self.give(429, {"error": {"type": "usage_limit_reached", "plan_type": "plus",
                                             "message": "The usage limit has been reached",
                                             "resets_in_seconds": 7200}})
        if self.refuse(said, lambda day: {}, {"error": {"message": "overloaded"}}):
            return None
        n = str(time.monotonic_ns())
        self.stream()
        tell = lambda kind, **data: self.event({"type": kind, **data}, kind)    # noqa: E731
        tell("response.created", response={"id": "resp" + n})
        fresh = last.get("role") == "user"      # (else a tool's answer came back)

        def item(data):
            tell("response.output_item.added", output_index=0, item=data)
            tell("response.output_item.done", output_index=0, item=data)
        if "You suggest what a person" in told:
            item({"type": "message", "id": "m" + n, "role": "assistant",
                  "content": [{"type": "output_text", "text": FOLLOW}]})
        elif word == "SEARCH" and fresh or word == "TRY" and fresh:
            item({"type": "custom_tool_call", "id": "c" + n, "call_id": "call" + n, "name": "exec",
                  "namespace": "functions", "input": TRY if word == "TRY" else
                  'text(await tools.web__run({search_query: [{q: "weather in Des Moines"}]}));'})
        elif word == "ASK" and fresh:
            item({"type": "function_call", "id": "f" + n, "call_id": "call" + n,
                  "name": "request_user_input_async", "namespace": "functions", "arguments":
                  json.dumps({"questions": [{"title": "Which city?", "options": ["Ames", "Boone"]}]})})
        else:
            message, whole = {"type": "message", "id": "m" + n, "role": "assistant"}, []
            tell("response.output_item.added", output_index=0, item={**message, "content": []})

            def text(piece):
                whole.append(piece)
                tell("response.output_text.delta", item_id="m" + n, output_index=0,
                     content_index=0, delta=piece)
            if word == "TRY":
                text("Tried:\n" + json.dumps(last.get("output"))[:3000])
            elif not self.write(said, text):
                return None
            tell("response.output_item.done", output_index=0, item={**message, "content": [
                {"type": "output_text", "text": "".join(whole)}]})
        tell("response.completed", response={"id": "resp" + n, "usage": {
            "input_tokens": 10, "output_tokens": 5, "total_tokens": 15}})
        return self.end()


secure = ThreadingHTTPServer(("127.0.0.1", PORT + 1), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(sys.argv[3])
secure.socket = context.wrap_socket(secure.socket, server_side=True, do_handshake_on_connect=False)
threading.Thread(target=secure.serve_forever, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
