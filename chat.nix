# One of the three chats as a package: the program, the two parts that all
# three share (sonachat and sonaagent), and its entry in the menu.
# gemini-chat.nix, gpt-chat.nix and grok-chat.nix call this, each with its
# own name and words. Each package has everything it needs in a folder of
# its own, so any of them can be installed beside the others.
{ lib, stdenv, python3, gobject-introspection, wrapGAppsHook3, gtk3, atk
, makeDesktopItem, copyDesktopItems }:

{ name, title, comment, keywords }:

let
  python = python3.withPackages (ps: [ ps.pygobject3 ]);
in
stdenv.mkDerivation {
  pname = name;
  version = "2.0";
  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [
      (./. + "/${name}")
      (lib.fileset.fileFilter (file: !(file.hasExt "pyc")) ./sonachat)
      (lib.fileset.fileFilter (file: !(file.hasExt "pyc")) ./sonaagent)
      ./LICENSE
    ];
  };
  dontBuild = true;
  nativeBuildInputs = [ copyDesktopItems gobject-introspection wrapGAppsHook3 ];
  buildInputs = [ gtk3 atk python ];

  # In the menu under Accessories, beside Claude Chat.
  desktopItems = [
    (makeDesktopItem {
      inherit name comment keywords;
      desktopName = title;
      exec = name;
      icon = "internet-chat";
      categories = [ "Utility" ];
      startupWMClass = name;
    })
  ];

  installPhase = ''
    runHook preInstall
    install -Dm755 ${name} $out/bin/${name}
    mkdir -p $out/lib/${name}
    cp -r sonachat sonaagent LICENSE $out/lib/${name}/
    runHook postInstall
  '';

  postFixup = ''
    sed -i '1s|.*|#!${python}/bin/python3|' $out/bin/.${name}-wrapped
  '';

  meta = {
    description = comment;
    homepage = "https://github.com/kc0usm-collab/sona-ai-chats";
    license = lib.licenses.gpl3Plus;
    platforms = lib.platforms.linux;
    mainProgram = name;
  };
}
