"""sonachat: what Gemini Chat, GPT Chat and Grok Chat have in common.

Each of the three is a plain conversation with one AI assistant, in the
same window as Sona's Claude Chat: the conversation, a box to type a
message in, and each reply read aloud when it is finished. They are chats
and nothing more: none of them opens files, changes anything or runs
commands on this computer.

The window itself is Sona's own, in the folder sonaagent beside this one.
It is a copy, so that a change in Sona can't stop a chat that somebody has
installed (sonaagent/FROM-SONA.txt says which one it is). In this folder:

    store.py   the conversations, kept in files on this computer
    web.py     requests to a service on the internet, and what went wrong
    chat.py    a chat: sending, showing, stopping and keeping messages
    keyed.py   a chat with a service that wants a key (Gemini and Grok)
"""
