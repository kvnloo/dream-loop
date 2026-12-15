#!/usr/bin/env bash
# Install or link kvnloo/dream-loop into an agent skill directory.
set -euo pipefail

SKILL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TARGET="hermes"
CUSTOM_DIR=""
MODE="symlink"
FORCE=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: scripts/install.sh [OPTIONS]

Install or link the complete dream-loop skill repository into a target harness.

Options:
  --target <name>   Target harness: hermes (default), claude, codex, agents, antigravity, gemini, cursor, dir
  --dir <path>      Explicit destination path (required with --target dir, or overrides default)
  --mode <kind>     symlink (default; updates automatically on git pull) or copy
  --force           Replace an existing directory or symlink at the destination
  --dry-run         Print planned actions without modifying the filesystem
  -h, --help        Show this help text
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --target)
      [ "$#" -ge 2 ] || { echo "install.sh: --target requires a value" >&2; exit 2; }
      TARGET="$2"
      shift 2
      ;;
    --dir)
      [ "$#" -ge 2 ] || { echo "install.sh: --dir requires a value" >&2; exit 2; }
      CUSTOM_DIR="$2"
      shift 2
      ;;
    --mode)
      [ "$#" -ge 2 ] || { echo "install.sh: --mode requires a value" >&2; exit 2; }
      MODE="$2"
      shift 2
      ;;
    --force)
      FORCE=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "install.sh: unknown option '$1' (see --help)" >&2
      exit 2
      ;;
  esac
done

case "$MODE" in
  symlink|copy) ;;
  *) echo "install.sh: --mode must be 'symlink' or 'copy', got '$MODE'" >&2; exit 2 ;;
esac

if [ -n "$CUSTOM_DIR" ]; then
  DEST="$CUSTOM_DIR"
else
  case "$TARGET" in
    hermes)
      BASE_HERMES="${HERMES_HOME:-$HOME/.hermes}"
      DEST="$BASE_HERMES/skills/creative/dream-loop"
      ;;
    claude)
      DEST="$HOME/.claude/skills/dream-loop"
      ;;
    codex)
      DEST="$HOME/.codex/skills/dream-loop"
      ;;
    agents)
      DEST="$HOME/.agents/skills/dream-loop"
      ;;
    antigravity|gemini)
      DEST="$HOME/.gemini/config/skills/dream-loop"
      ;;
    cursor)
      DEST="$HOME/.cursor/skills/dream-loop"
      ;;
    dir)
      echo "install.sh: --target dir requires --dir <path>" >&2
      exit 2
      ;;
    *)
      echo "install.sh: unknown target '$TARGET' (expected hermes|claude|codex|agents|antigravity|gemini|cursor|dir)" >&2
      exit 2
      ;;
  esac
fi

if [ ! -f "$SKILL_ROOT/SKILL.md" ]; then
  echo "install.sh: SKILL.md not found under $SKILL_ROOT" >&2
  exit 1
fi

if [ "$DEST" = "$SKILL_ROOT" ]; then
  echo "install.sh: destination matches source checkout ($DEST); nothing to do"
  exit 0
fi

# Already resolves elsewhere under the harness skills tree (e.g. a profile or category move)? Do not mint a second copy.
if [ -z "$CUSTOM_DIR" ] && [ "$TARGET" = "hermes" ] && [ ! -e "$DEST" ] && [ ! -L "$DEST" ] && [ "$FORCE" -ne 1 ]; then
  EXISTING="$(find -L "${HERMES_HOME:-$HOME/.hermes}/skills" -maxdepth 3 -path '*/dream-loop/SKILL.md' 2>/dev/null | head -1 || true)"
  if [ -n "$EXISTING" ]; then
    echo "install.sh: dream-loop already resolves at $(dirname "$EXISTING"); not recreating $DEST (use --force to override)"
    exit 0
  fi
fi

if [ -e "$DEST" ] || [ -L "$DEST" ]; then
  if [ "$FORCE" -ne 1 ]; then
    echo "install.sh: destination already exists: $DEST (re-run with --force to replace)" >&2
    exit 1
  fi
fi

if [ "$DRY_RUN" -eq 1 ]; then
  echo "[dry-run] source: $SKILL_ROOT"
  echo "[dry-run] mode:   $MODE"
  echo "[dry-run] dest:   $DEST"
  if [ -e "$DEST" ] || [ -L "$DEST" ]; then
    echo "[dry-run] would remove existing destination (--force)"
  fi
  exit 0
fi

mkdir -p "$(dirname "$DEST")"

if [ -e "$DEST" ] || [ -L "$DEST" ]; then
  rm -rf "$DEST"
fi

if [ "$MODE" = "symlink" ]; then
  ln -s "$SKILL_ROOT" "$DEST"
  echo "Linked $DEST -> $SKILL_ROOT"
  echo "To update later: git -C \"$SKILL_ROOT\" pull --ff-only origin main"
else
  mkdir -p "$DEST"
  tar -C "$SKILL_ROOT" \
    --exclude='.git' \
    --exclude='.venv' \
    --exclude='__pycache__' \
    --exclude='.dream-loop' \
    --exclude='*.pyc' \
    -cf - . | tar -C "$DEST" -xf -
  echo "Copied $SKILL_ROOT -> $DEST"
  echo "To re-sync after pulling updates, re-run scripts/install.sh --target $TARGET --mode copy --force"
fi
