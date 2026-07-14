#!/usr/bin/env bash
set -e
APP_DIR="$HOME/heavy-ai-app"
BIN_PATH="$PREFIX/bin/ai"
mkdir -p "$APP_DIR"
cp puter_ai.py "$APP_DIR/puter_ai.py"
cat << 'WRAPPER' > "$BIN_PATH"
#!/usr/bin/env bash
python "$HOME/heavy-ai-app/puter_ai.py" "$@"
WRAPPER
chmod +x "$BIN_PATH"
echo "Installed. Set PUTER_AUTH_TOKEN before use."
