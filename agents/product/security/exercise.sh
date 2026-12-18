#!/bin/bash
# Run only the existing regression suites from the supplied trusted main commit.
set -euo pipefail
export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
unset DOCKER_CONTEXT
sha=$(git rev-parse --verify "$1^{commit}")
app=$(docker image inspect hushline-app:latest --format '{{.Id}}')
pg=$(docker image inspect postgres:16.4-alpine3.20 --format '{{.Id}}')
name="hl-regression-$(uuidgen | tr '[:upper:]' '[:lower:]')"
echo "Source $sha, app $app, database $pg"
expected=$(git show "$sha:poetry.lock" | shasum -a 256)
actual=$(docker run --rm --pull=never --network none --read-only --cap-drop ALL --entrypoint cat "$app" /app/poetry.lock | shasum -a 256)
if [[ "$actual" != "$expected" ]]; then
  echo "INCOMPLETE: local image dependencies differ from the requested lockfile"
  exit 78
fi
# Stage the single JS dependency before starting the isolated network.
# Check its pinned digest on every use. No package scripts run on the host.
lock=$(git show "$sha:package-lock.json" | (cd /var/empty && jq -er '.packages["node_modules/openpgp"] | select(.name=="@protontech/openpgp") | [.version,.integrity] | @tsv'))
version=${lock%%$'\t'*}
digest=${lock#*$'\t'}
[[ $version =~ ^[0-9]+[.][0-9]+[.][0-9]+$ ]] || exit 78
cache="/Volumes/Storage B/hushline-dev/projects/security-runs/dependencies"
mkdir -p "$cache"
package="$cache/openpgp-$version.tgz"
if [[ ! -f $package ]]; then
  curl --max-time 90 -fsS "https://registry.npmjs.org/@protontech/openpgp/-/openpgp-$version.tgz" -o "$package.$name"
  mv "$package.$name" "$package"
fi
if [[ "sha512-$(openssl dgst -sha512 -binary < "$package" | openssl base64 -A)" != "$digest" ]]; then
  echo "INCOMPLETE: OpenPGP package integrity mismatch"
  exit 78
fi
docker network create --internal --opt com.docker.network.bridge.gateway_mode_ipv4=isolated "$name" >/dev/null
cleanup() {
  docker rm -fv "$name-app" "$name-db" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null
}
trap cleanup EXIT
trap 'exit 130' INT TERM
docker run --pull=never --rm -d --name "$name-db" --network "$name" --network-alias postgres \
  --tmpfs /var/lib/postgresql/data:size=512m --memory=768m --cpus=1 \
  -e POSTGRES_USER=hushline -e POSTGRES_PASSWORD=hushline -e POSTGRES_DB=hushline "$pg" >/dev/null
git archive --add-file="$package" "$sha" | timeout -k 10 1200 docker run --pull=never --rm -i --name "$name-app" \
  --network "$name" --read-only --tmpfs /tmp:size=256m --tmpfs /app:size=256m \
  --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --memory=1536m --cpus=2 \
  -e FLASK_ENV=development -e IS_DOCKER=1 -e ALIAS_MODE=always -e FIELDS_MODE=always \
  -e SESSION_COOKIE_NAME=session -e WEBAUTHN_RP_ID=localhost -e WEBAUTHN_ORIGIN=http://localhost:8080 \
  -e WEBAUTHN_RP_NAME=Local -e NOTIFICATIONS_ADDRESS=test@example.invalid \
  -e NOTIFICATIONS_REPLY_TO=test@example.invalid -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /bin/sh "$app" -ec '
    cd /app
    tar --no-same-owner -xf -
    mkdir -p node_modules/openpgp
    tar -xzf openpgp-*.tgz --strip-components=1 --no-same-owner -C node_modules/openpgp
    node -e "require(\"openpgp\")"
    set -- /root/.cache/pypoetry/virtualenvs/hushline-*/bin/python
    export SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
    export ENCRYPTION_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32)+chr(61))")
    export SESSION_FERNET_KEY="$ENCRYPTION_KEY"
    exec "$1" -m pytest -q --tb=short -m "not external_network" -ra \
      tests/test_security_headers.py tests/test_routes_auth.py tests/test_secure_session.py \
      tests/test_embeds.py tests/test_webauthn.py tests/test_inbox.py tests/test_crypto.py \
      tests/test_2fa.py tests/test_settings_twofa.py tests/test_recovery_codes.py \
      tests/test_security_key_login.py tests/test_settings_security_keys.py tests/test_password_hasher.py \
      tests/test_registration_and_login.py tests/test_admin.py tests/test_authentication_log_model.py \
      tests/test_chat_keys.py tests/test_conversation.py tests/test_replies.py tests/test_pqc.py \
      tests/test_data_export.py tests/test_delete_account.py tests/test_content_safety.py \
      tests/test_safe_template.py tests/test_email_headers.py tests/test_embeddable_forms_settings.py \
      tests/test_encrypted_field_consolidated_coverage.py tests/test_encrypted_field_inventory.py \
      tests/test_single_tenant_workflow_security.py tests/test_workflow_pr_head_qualification.py
  '
