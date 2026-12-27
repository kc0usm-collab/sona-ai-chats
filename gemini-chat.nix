# Gemini Chat as a package (chat.nix has the rest).
{ callPackage }:

callPackage ./chat.nix { } {
  name = "gemini-chat";
  title = "Gemini Chat";
  comment = "Talk with Gemini, Google's AI assistant, in a window made for screen readers";
  keywords = [ "AI" "Gemini" "Google" "assistant" "chat" ];
}
