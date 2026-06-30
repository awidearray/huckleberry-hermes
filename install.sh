#!/usr/bin/env bash
# Install the Huckleberry CLI into its own venv and register the Hermes Agent skill.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HB_HOME="${HB_HOME:-$HOME/.huckleberry-hermes}"
SKILLS_DIR="${HERMES_SKILLS_DIR:-$HOME/.hermes/skills}"

say() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }

# 1. Ensure uv is available (used to fetch Python 3.14 and build the isolated venv).
if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (Python toolchain manager)…"
  curl -fsSL https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
command -v uv >/dev/null 2>&1 || { echo "uv install failed; see https://docs.astral.sh/uv/"; exit 1; }

# 2. Create the dedicated venv (Python 3.14) and install the CLI + pinned library.
say "Creating venv at $HB_HOME/venv (Python 3.14)…"
mkdir -p "$HB_HOME"
uv venv --python 3.14 "$HB_HOME/venv"
say "Installing the hb CLI and py-huckleberry-api…"
uv pip install --python "$HB_HOME/venv/bin/python" "$REPO_DIR"

# 3. Install the Hermes skill, baking the resolved HB_HOME into the installed launcher
#    so it finds the venv even when Hermes runs it with HB_HOME unset.
say "Installing the Hermes skill into $SKILLS_DIR/huckleberry…"
mkdir -p "$SKILLS_DIR"
rm -rf "$SKILLS_DIR/huckleberry"
cp -R "$REPO_DIR/hermes-skill/huckleberry" "$SKILLS_DIR/huckleberry"
sed -i.bak "s#\${HB_HOME:-\$HOME/.huckleberry-hermes}#\${HB_HOME:-$HB_HOME}#" \
  "$SKILLS_DIR/huckleberry/scripts/hb"
rm -f "$SKILLS_DIR/huckleberry/scripts/hb.bak"
chmod +x "$SKILLS_DIR/huckleberry/scripts/hb"

# 4. Smoke check: the CLI runs and emits its help.
"$HB_HOME/venv/bin/hb" --help >/dev/null && say "CLI installed OK."

cat <<EOF

$(say "Done.")
Next steps:
  1. Set your Huckleberry credentials (for direct testing):
       export HUCKLEBERRY_EMAIL=you@example.com
       export HUCKLEBERRY_PASSWORD='your-password'
       export HUCKLEBERRY_TIMEZONE=America/Los_Angeles   # optional; auto-detected otherwise
  2. Test the CLI:
       $HB_HOME/venv/bin/hb children
       $HB_HOME/venv/bin/hb summary --range today --pretty
  3. Wire up Hermes Agent:
       hermes setup            # choose your LLM provider/model (e.g. OpenRouter)
       hermes gateway setup    # connect Telegram (paste your BotFather token)
       hermes gateway start    # run on an always-on machine
     Hermes will prompt for the skill's credentials the first time it loads.
  4. Message your Telegram bot, e.g. "How did the baby sleep today?"
EOF
