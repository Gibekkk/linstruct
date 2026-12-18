{
  description = "Linstruct: native Linux editor for Construct 2 projects";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (s: f nixpkgs.legacyPackages.${s});
    in
    {
      packages = forAll (pkgs: rec {
        linstruct = pkgs.python3Packages.buildPythonApplication {
          pname = "linstruct";
          version = "0.6.0";
          src = ./.;
          pyproject = true;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = [ pkgs.python3Packages.pyside6 ];
          nativeBuildInputs = [ pkgs.qt6.wrapQtAppsHook ];
          buildInputs = [ pkgs.qt6.qtbase pkgs.qt6.qtwayland ];
          # pyproject names the PyPI wheel; nixpkgs ships the full pyside6
          pythonRemoveDeps = [ "PySide6-Essentials" ];
          dontWrapQtApps = true;
          # Java runs the Closure Compiler from the Construct 2 install (export: minify / obfuscate)
          preFixup = ''
            makeWrapperArgs+=("''${qtWrapperArgs[@]}" --suffix PATH : ${pkgs.lib.makeBinPath [ pkgs.jre_headless ]})
          '';
          # menu entry, icon and .capx/.caproj file types (see data/)
          postInstall = ''
            install -Dm644 data/linstruct.desktop $out/share/applications/linstruct.desktop
            install -Dm644 linstruct/resources/linstruct.svg $out/share/icons/hicolor/scalable/apps/linstruct.svg
            install -Dm644 data/linstruct-mime.xml $out/share/mime/packages/linstruct.xml
          '';
          nativeCheckInputs = [ pkgs.python3Packages.pyside6 ];
          checkPhase = ''
            runHook preCheck
            export HOME=$(mktemp -d) QT_QPA_PLATFORM=offscreen
            python -m unittest discover -s tests
            runHook postCheck
          '';
          pythonImportsCheck = [ "linstruct.model.project" ];
          meta = {
            description = "Native Linux editor for Construct 2 projects (.capx / .caproj)";
            homepage = "https://github.com/Gibekkk/linstruct";
            license = pkgs.lib.licenses.mit;
            mainProgram = "linstruct";
            platforms = pkgs.lib.platforms.linux;
          };
        };
        default = linstruct;
      });

      # programs.linstruct for Home Manager (folders and theme, all optional): see nix/hm-module.nix
      homeManagerModules.default = import ./nix/hm-module.nix self;
      homeManagerModules.linstruct = self.homeManagerModules.default;

      apps = forAll (pkgs: {
        default = { type = "app"; program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.linstruct}/bin/linstruct"; };
      });
    };
}
