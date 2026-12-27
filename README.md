# Gemini Chat, GPT Chat and Grok Chat

Three programs for Sona Linux. Each lets you talk with one AI assistant, in a window made for screen readers. They work like Sona's own Claude Chat: you type a message and press Enter, and the reply is read aloud when it is finished.

They are for talking only. None of them opens your files, changes anything or runs commands on your computer.

- **Gemini Chat** talks with Google's Gemini. It needs a key from Google. You can get one for free, but with a free key Gemini can't search the web, and Google may use what you write to improve its products.
- **GPT Chat** talks with OpenAI's GPT. It needs no key. It uses the ChatGPT account that Codex is signed in with, and it needs Codex, which comes with Sona.
- **Grok Chat** talks with xAI's Grok. It needs a key from xAI. The key works on credit that you buy there: there is no free one.

## How to install them

They are three separate programs, so you can take only the ones you want. They are for Sona on NixOS.

In Sona Manager, go to Software, then Community Programs, and choose gemini-chat, gpt-chat or grok-chat.

Or type one of these in a terminal:

    sona community install gemini-chat
    sona community install gpt-chat
    sona community install grok-chat

They are in the menu under Accessories. If you don't find them there at once, log out and in again.

## How to use them

Type a message and press Enter. F1 reads all the keys. F2 says what the assistant is doing. Escape stops it.

If a key or an account is missing, the window says so. Press Alt+I, the Sign in button, and it tells you what to do.

You can choose the model and how long it thinks, go back to earlier conversations, copy the last reply, and save a conversation as a text file. Each chat can suggest three things to say next.

## What is kept, and where your messages go

- Your messages go straight to Google, OpenAI or xAI, and nowhere else.
- Your conversations are kept on your computer, in the folder .local/share/sona in your home folder. Only you can read them.
- A key is kept in the folder .config/sona in your home folder. Only you can read it.
- Gemini Chat and Grok Chat ask the service not to store the conversation.

These programs are not made by Google, OpenAI or xAI, and have no connection with them.

## If something does not work

The chats are new (December 2026). If something goes wrong, please open an issue on this page, and say what you did and what you heard. Leave out your key.

## For people who work on the code

The chats are written in Python, with GTK 3.

- `gemini-chat`, `gpt-chat` and `grok-chat` are the programs.
- `sonachat` is what the three share.
- `sonaagent` is Sona's own window, copied unchanged from Sona. `sonaagent/FROM-SONA.txt` says from which version.
- `gemini-chat.nix`, `gpt-chat.nix` and `grok-chat.nix` make the packages, with `chat.nix`.
- `tests/run-all` tests everything in about a minute. It uses pretend services and hidden displays. It needs no account, sends nothing to the internet, and makes no sound.

## License

GNU General Public License, version 3 or (at your option) any later version. The text is in the file LICENSE. The folder `sonaagent` is part of [Sona](https://github.com/sona-linux/Sona), under the same license.
