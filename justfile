#!/usr/bin/env just --justfile
set positional-arguments
set fallback

default:
  just -u --list

test *args:
  uv run --locked pytest "$@"

dev *args:
  uv run --locked postgres-workbench-mcp "$@"

nix-claude-desktop:
  NIXPKGS_ALLOW_UNFREE=1 nix run "github:k3d3/claude-desktop-linux-flake#claude-desktop-with-fhs" --impure
