# AI-CLI Agent

Self-healing, multi-language, terminal-based AI coding agent for Termux/Linux.

## Supported Languages
Python, JavaScript, Go, Rust, C, C++, Bash

## Setup
1. \`pip install\` not required — uses Python stdlib only
2. Set your API key:
   \`\`\`
   export PUTER_AUTH_TOKEN="your_token_here"
   \`\`\`
3. Add alias:
   \`\`\`
   alias ai="python ~/ai-cli-agent/puter_ai.py"
   \`\`\`

## Usage
\`\`\`
ai "write a go program that prints fibonacci"
ai --run "fix bug in main.py"
\`\`\`
