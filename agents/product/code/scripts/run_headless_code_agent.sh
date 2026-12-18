#!/bin/bash
set -euo pipefail
export PATH="$HOME/.local/hushline-runtime/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
export SSH_AUTH_SOCK="$HOME/.local/state/hushline-headless/ssh-agent.sock"
# Login, network, and Docker can become ready in different orders after boot.
for _ in {1..60}; do
  if ! ssh-add -l >/dev/null 2>&1; then
    ssh-add --apple-load-keychain </dev/null >/dev/null 2>&1 || true
    if ! ssh-add -l >/dev/null 2>&1; then
      SSH_ASKPASS="$HOME/hushline-agents/agents/product/code/scripts/read_signing_passphrase.sh" \
        SSH_ASKPASS_REQUIRE=force \
        ssh-add "$HOME/.ssh/id_ed25519" </dev/null >/dev/null 2>&1 || true
    fi
  fi
  identity="$(gh api user --jq .login 2>/dev/null || true)"
  if [[ -n "$identity" && "$identity" != "hushline-dev" ]]; then
    echo 'Refusing to start: GitHub account is not hushline-dev.' >&2
    exit 75
  fi
  if [[ "$identity" == "hushline-dev" ]] && ssh-add -l >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    compose=(docker compose -p hushline
      -f "$HOME/hushline/docker-compose.yaml"
      -f "$HOME/.config/hushline/handoff-compose.json"
      -f "$HOME/.config/hushline/handoff-ports.yaml")
    # Colima can restart Docker during provisioning after its socket first appears.
    if "${compose[@]}" up -d --no-build --pull never --no-deps --wait postgres blob-storage &&
      "${compose[@]}" up -d --no-build --pull never --no-deps app webpack; then
      exec "$HOME/.codex/hushline-agents-runner/agents/product/code/scripts/code_agent.sh"
    fi
  fi
  sleep 2
done
echo 'Runner startup timed out waiting for credentials, network, or Docker; no code work started.' >&2
exit 75
