# A Python with GTK, wrapped as the chats are, to run tests/drive.py.
{ pkgs ? import <nixpkgs> { } }:

let
  python = pkgs.python3.withPackages (ps: [ ps.pygobject3 ]);
in
pkgs.stdenv.mkDerivation {
  name = "sona-ai-chats-test-python";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.gobject-introspection pkgs.wrapGAppsHook3 ];
  buildInputs = [ pkgs.gtk3 pkgs.atk python ];
  installPhase = ''
    mkdir -p $out/bin
    printf '%s\n' '#!${python}/bin/python3' 'import runpy, sys' 'sys.argv = sys.argv[1:]' \
      'runpy.run_path(sys.argv[0], run_name="__main__")' > $out/bin/gui-python
    chmod +x $out/bin/gui-python
  '';
}
