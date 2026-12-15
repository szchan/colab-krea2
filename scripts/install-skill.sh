#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SRC_DIR="$REPO_ROOT/skills/krea2-anime"

if [ ! -d "$SRC_DIR" ] || [ ! -f "$SRC_DIR/SKILL.md" ]; then
  echo "Error: skill source directory not found at $SRC_DIR" >&2
  exit 1
fi

TARGETS=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --target)
      if [ "$#" -lt 2 ]; then
        echo "Error: --target requires a directory path" >&2
        exit 1
      fi
      TARGETS+=("$2")
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Usage: install-skill.sh [--target <dir>]...

Install real standalone copies (no symlinks) of skills/krea2-anime into agent
skill directories so sandboxed environments do not block symlink traversal.

Defaults when no --target is given:
  ~/.agents/skills
  ~/.gemini/config/skills
  ~/.claude/skills
EOF
      exit 0
      ;;
    *)
      echo "Error: unknown argument '$1'" >&2
      exit 1
      ;;
  esac
done

if [ "${#TARGETS[@]}" -eq 0 ]; then
  TARGETS=(
    "$HOME/.agents/skills"
    "$HOME/.gemini/config/skills"
    "$HOME/.claude/skills"
  )
fi

for target_root in "${TARGETS[@]}"; do
  mkdir -p "$target_root"
  dest="$target_root/krea2-anime"
  rm -rf "$dest"
  cp -R "$SRC_DIR" "$dest"
  find "$dest" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
  find "$dest" -type f -name "*.pyc" -delete 2>/dev/null || true
  chmod +x "$dest/scripts/krea2.py"

  if [ -L "$dest" ] || [ ! -d "$dest" ] || [ ! -f "$dest/SKILL.md" ] || [ ! -x "$dest/scripts/krea2.py" ]; then
    echo "Error: installation verification failed for $dest" >&2
    exit 1
  fi
  echo "[install-skill] Installed real copy -> $dest"
done
