#!/usr/bin/env bash
# Run on the NEW Mac while logged in as glennsorrentino, without sudo.
set -euo pipefail
# System tools must be readable/executable by the standard runner account.
umask 022

if [[ "$(id -un)" != "glennsorrentino" ]]; then
  echo 'Log in as glennsorrentino for administrator setup.' >&2
  exit 1
fi
if [[ "$(uname -m)" != arm64 ]]; then
  echo 'This bootstrap targets the Apple Silicon Mac mini.' >&2
  exit 1
fi
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install
  echo 'Finish Command Line Tools installation, then run this script again.'
  exit 1
fi
if [[ ! -x /opt/homebrew/bin/brew ]]; then
  echo 'Install Homebrew from https://brew.sh, then rerun this script.' >&2
  exit 1
fi
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
brew install bash coreutils jq ripgrep git git-lfs gh glab node python python@3.13 shellcheck tmux rsync tor colima docker docker-compose
# Casks are verified by Homebrew's normal integrity checks.
for entry in 'docker-desktop|Docker' 'proton-mail-bridge|Proton Mail Bridge' \
  'tailscale-app|Tailscale' 'google-chrome|Google Chrome'; do
  cask="${entry%%|*}"
  app="${entry#*|}"
  if [[ ! -d "/Applications/$app.app" ]]; then
    brew install --cask "$cask"
  fi
done
if ! command -v codex >/dev/null 2>&1; then
  brew install --cask codex
fi
id hushline-agent >/dev/null
cat <<'EOF'
Administrator dependencies installed. Do not give hushline-agent ownership of Homebrew.
In System Settings > General > Sharing > Remote Login, allow hushline-agent.
Log in graphically as hushline-agent; start Docker Desktop and Tailscale in that session.
Enable their launch-at-login options. Authorize Docker's privileged helper as admin if asked.
Use Tailscale.app's CLI integration, then confirm `tailscale ip -4` works in Terminal.
Keep hushline-agent logged in (screen locking is fine); GUI LaunchAgents need that session.
Configure sleep settings for an always-on runner; do not enable automatic login.
Continue with MAC-HANDOFF.md. Mail/Bridge and GitHub/Codex authentication are set up AFTER restore.
EOF
