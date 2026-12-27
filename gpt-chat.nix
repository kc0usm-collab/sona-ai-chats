# GPT Chat as a package (chat.nix has the rest).
{ callPackage }:

callPackage ./chat.nix { } {
  name = "gpt-chat";
  title = "GPT Chat";
  comment = "Talk with GPT, OpenAI's AI assistant, in a window made for screen readers";
  keywords = [ "AI" "GPT" "ChatGPT" "OpenAI" "assistant" "chat" ];
}
