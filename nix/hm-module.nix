# Home Manager module: programs.linstruct
#
# Installs Linstruct and, optionally, sets its folders and theme declaratively.
# Every setting below is optional and null by default. A null setting, or a folder that doesn't exist
# on this machine, is simply ignored: Linstruct then behaves exactly as without Nix (it uses what was
# chosen in File > Preferences, or finds things by itself). So one configuration can be shared by
# several machines even if only some of them have Construct 2.
#
# Usage, in a flake-based Home Manager configuration:
#
#   inputs.linstruct = { url = "github:Gibekkk/linstruct"; inputs.nixpkgs.follows = "nixpkgs"; };
#
#   { inputs, ... }: {
#     imports = [ inputs.linstruct.homeManagerModules.default ];
#     programs.linstruct = {
#       enable = true;
#       c2ImportFrom = "/path/to/Construct 2";   # or a .zip of that folder; copied once, see below
#       projectsDir = "/path/to/my/games";       # where "Open project" starts
#       exportDir = "/path/to/exports";          # where "Export project" puts <project>-html5
#       theme = "catppuccin-frappe";
#     };
#   }
#
# How it works: the settings are passed to Linstruct as environment variables by a small wrapper
# around the `linstruct` command (LINSTRUCT_C2_IMPORT, LINSTRUCT_C2_INSTALL, LINSTRUCT_PROJECTS_DIR,
# LINSTRUCT_EXPORT_DIR, LINSTRUCT_THEME). Without Home Manager you can set the same variables yourself.
self:
{ config, lib, pkgs, ... }:
let
  cfg = config.programs.linstruct;

  # The theme ids Linstruct knows (linstruct/ui/theme.py).
  themes = [ "catppuccin-frappe" "catppuccin-macchiato" "catppuccin-mocha" "catppuccin-latte" "classic-dark" ];

  # Only the settings that are not null become environment variables.
  env = lib.filterAttrs (_: v: v != null) {
    LINSTRUCT_C2_IMPORT = cfg.c2ImportFrom;
    LINSTRUCT_C2_INSTALL = cfg.c2Install;
    LINSTRUCT_PROJECTS_DIR = cfg.projectsDir;
    LINSTRUCT_EXPORT_DIR = cfg.exportDir;
    LINSTRUCT_THEME = cfg.theme;
  };
  setArgs = lib.concatStringsSep " " (lib.mapAttrsToList (k: v: "--set ${k} ${lib.escapeShellArg v}") env);

  # With nothing set, the package is installed as is; otherwise its command gets a wrapper that sets
  # the variables (the menu entry runs the same command, so it gets them too).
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

    c2ImportFrom = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/me/Backups/Construct 2.zip";
      description = ''
        A Construct 2 folder (the one containing exporters/), or a .zip of it, to import from.
        Linstruct can't include Construct 2's runtime, plugins and templates (they belong to Scirra),
        so it copies the parts it uses (about 15 MB) once into ~/.local/share/linstruct/construct2
        and then no longer needs this folder, Wine or Bottles. The copy is made when Linstruct
        starts, and made again when the source changes. If the source is missing (for example on
        another machine, or after you deleted it), the existing copy is kept.

        null: nothing is imported declaratively; you can still use File > Import Construct 2 files.
        Recommended over c2Install, because it keeps working after the original folder is gone.
      '';
    };

    c2Install = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/me/.wine/drive_c/Program Files/Construct 2";
      description = ''
        Use this Construct 2 folder directly, without importing it. It must stay where it is, and
        it takes priority over everything else (Preferences, the imported copy).

        null, or a folder that doesn't exist: the folder chosen in Preferences, then the imported
        copy, then the usual places (Wine and Bottles prefixes, ~/Construct 2, /opt).
      '';
    };

    projectsDir = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/me/Games";
      description = ''
        Folder the "Open project" dialog starts in.
        null, or a folder that doesn't exist: the folder chosen in Preferences, then the last folder a
        project was opened from, then your home folder.
      '';
    };

    exportDir = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/home/me/Games/exports";
      description = ''
        Folder "Export project" exports into: each project goes to its own <project name>-html5
        subfolder. A project that was exported before keeps its last export folder.
        null, or a folder that doesn't exist: the folder chosen in Preferences, then the folder the
        project file is in.
      '';
    };

    theme = lib.mkOption {
      type = lib.types.nullOr (lib.types.enum themes);
      default = null;
      example = "catppuccin-macchiato";
      description = ''
        Colour theme. null: the one chosen in Preferences (Catppuccin Frappé if never chosen).
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ wrapped ];
  };
}
