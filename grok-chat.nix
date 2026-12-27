# Grok Chat as a package (chat.nix has the rest).
{ callPackage }:

callPackage ./chat.nix { } {
  name = "grok-chat";
  title = "Grok Chat";
  comment = "Talk with Grok, xAI's AI assistant, in a window made for screen readers";
  keywords = [ "AI" "Grok" "xAI" "assistant" "chat" ];
}
