# Home Manager module: programs.linstruct
#
#   imports = [ linstruct.homeManagerModules.default ];
#   programs.linstruct = {
#     enable = true;
#     c2Install = "/home/me/Construct 2";     # null (default): Preferences / auto-detect
#     projectsDir = "/home/me/Games";         # null (default): the last folder used
#     theme = "catppuccin-frappe";            # null (default): chosen in Preferences
#   };
#
# A folder that is set but doesn't exist (or a Construct 2 folder without exporters/) is ignored
# and Linstruct behaves as if it were null.  Values set here can't be changed in Preferences.
self:
{ config, lib, pkgs, ... }:
let
  cfg = config.programs.linstruct;
  themes = [ "catppuccin-frappe" "catppuccin-macchiato" "catppuccin-mocha" "catppuccin-latte" "classic-dark" ];
  env = lib.filterAttrs (_: v: v != null) {
    LINSTRUCT_C2_INSTALL = cfg.c2Install;
    LINSTRUCT_PROJECTS_DIR = cfg.projectsDir;
    LINSTRUCT_THEME = cfg.theme;
  };
  setArgs = lib.concatStringsSep " " (lib.mapAttrsToList (k: v: "--set ${k} ${lib.escapeShellArg v}") env);
  wrapped =
    if env == { } then cfg.package
    else pkgs.symlinkJoin {
      name = "linstruct-${cfg.package.version or "wrapped"}";
      paths = [ cfg.package ];
      nativeBuildInputs = [ pkgs.makeWrapper ];
      postBuild = ''
        wrapProgram $out/bin/linstruct ${setArgs}
      '';
      meta = cfg.package.meta or { };
    };
in
{
  options.programs.linstruct = {
    enable = lib.mkEnableOption "Linstruct, a native Linux editor for Construct 2 projects";

    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${pkgs.stdenv.hostPlatform.system}.linstruct;
      defaultText = lib.literalExpression "linstruct.packages.\${pkgs.stdenv.hostPlatform.system}.linstruct";
      description = "The Linstruct package to use.";
    };

    c2Install = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/me/Construct 2";
      description = ''
        Folder of the Construct 2 install (the one containing exporters/). null, or a folder that
        doesn't exist: the folder chosen in Preferences, else Linstruct looks in the usual places.
      '';
    };

    projectsDir = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/me/Games";
      description = ''
        Folder the Open project dialog starts in. null, or a folder that doesn't exist: the folder
        chosen in Preferences, else the last folder a project was opened from.
      '';
    };

    theme = lib.mkOption {
      type = lib.types.nullOr (lib.types.enum themes);
      default = null;
      example = "catppuccin-macchiato";
      description = "Colour theme. null: the one chosen in Preferences (Catppuccin Frappé by default).";
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ wrapped ];
  };
}
