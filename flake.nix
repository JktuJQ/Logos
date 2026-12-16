{
  description = "Python development environment";

  inputs = {
    flake-utils.url = "github:numtide/flake-utils";

    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
  };

  outputs =
    {
      self,
      flake-utils,
      nixpkgs,
    }:
    flake-utils.lib.eachDefaultSystem (
      system:
      let
        pkgs = nixpkgs.legacyPackages.${system};

        pythonVersion = "3.12";

        python = pkgs."python${builtins.replaceStrings [ "." ] [ "" ] pythonVersion}";
      in
      {
        devShells.default = pkgs.mkShellNoCC {
          venvDir = ".venv";

          packages = with pkgs; [
            python
            python.pkgs.pip
            python.pkgs.venvShellHook
            uv
            poppler-utils
            (tesseract.override { enableLanguages = [ "eng" "rus" ]; })

            basedpyright
            python.pkgs.black
          ];

          postShellHook = ''
            export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [
              pkgs.stdenv.cc.cc.lib
              pkgs.zlib
              pkgs.libGL
              pkgs.glib
            ]}${"$"}{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

            if [ -f "pyproject.toml" ]; then
              echo "Syncing dependencies with uv..."
              uv sync
            fi

            venvVersionWarn() {
              local venvVersion
              venvVersion="$("$venvDir/bin/python" -c 'import platform; print(platform.python_version())')"
              if [[ "$venvVersion" != "${python.version}" ]]; then
                echo "⚠️  Python version mismatch: [$venvVersion (venv)] != [${python.version} (system)]"
                echo "   Delete '$venvDir' and reload to rebuild for version ${python.version}"
              fi
            }
            venvVersionWarn
            echo -e "\e[34m\e[0m Python (${pythonVersion}) environment ready"
          '';
        };
      }
    );
}
