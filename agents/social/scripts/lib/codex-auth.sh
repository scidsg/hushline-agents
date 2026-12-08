#!/usr/bin/env bash

is_codex_auth_failure() {
  grep -Eiq 'refresh token (has expired|has already been used|has been revoked)|refresh_token_(expired|reused|invalidated)|token_expired|Provided authentication token is expired|Codex authentication failed; stopping without retries' "$@"
}
