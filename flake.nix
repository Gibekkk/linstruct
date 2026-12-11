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
          version = "0.1.0";
          src = ./.;
          pyproject = true;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = [ pkgs.python3Packages.pyside6 ];
          nativeBuildInputs = [ pkgs.qt6.wrapQtAppsHook pkgs.copyDesktopItems ];
          buildInputs = [ pkgs.qt6.qtbase pkgs.qt6.qtwayland ];
          # pyproject names the PyPI wheel; nixpkgs ships the full pyside6
          pythonRemoveDeps = [ "PySide6-Essentials" ];
          dontWrapQtApps = true;
          preFixup = ''makeWrapperArgs+=("''${qtWrapperArgs[@]}")'';
          desktopItems = [
            (pkgs.makeDesktopItem {
              name = "linstruct";
              desktopName = "Linstruct";
              genericName = "Construct 2 project editor";
              exec = "linstruct %f";
              icon = "applications-development";
              categories = [ "Development" "Game" ];
              mimeTypes = [ "application/x-construct2-capx" ];
            })
          ];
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

      apps = forAll (pkgs: {
        default = { type = "app"; program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.linstruct}/bin/linstruct"; };
      });
    };
}
