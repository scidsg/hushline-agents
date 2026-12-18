const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const root = path.resolve(__dirname, '..');
const quote = value => `'${value.replaceAll("'", "'\\''")}'`;

for (const [message, attempts] of [
  ['Your refresh token has expired. Please log out and sign in again.', 1],
  ['Your refresh token has already been used.', 1],
  ['refresh_token_invalidated', 1],
  ['HTTP 401 token_expired', 1],
  ['Connection reset by peer', 3],
]) {
  test(`planner retry count for ${message}`, () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'social-auth-'));
    try {
      const counter = path.join(dir, 'attempts');
      const result = spawnSync('bash', ['-c', `
        source ${quote(path.join(root, 'scripts/agent_daily_social_planner.sh'))}
        CODEX_MAX_ATTEMPTS=3
        CODEX_RETRY_DELAY_SECONDS=0
        codex() {
          echo attempt >> ${quote(counter)}
          echo 'failed to connect to websocket'
          echo ${quote(message)}
          return 7
        }
        run_codex_from_prompt
      `], { encoding: 'utf8' });
      assert.equal(result.status, 7, result.stderr);
      assert.equal(fs.readFileSync(counter, 'utf8').trim().split('\n').length, attempts);
      if (attempts === 1) {
        assert.match(result.stderr, /Sign in again using the runner's CODEX_HOME/);
        assert.doesNotMatch(result.stderr, /Codex transcript tail/);
        assert.doesNotMatch(result.stdout, /Retrying/);
      }
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });
}

test('outer retry stops on authentication errors mixed with connection errors', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'social-auth-outer-'));
  try {
    const counter = path.join(dir, 'attempts');
    const result = spawnSync('bash', ['-c', `
      source ${quote(path.join(root, 'scripts/lib/transient-retry.sh'))}
      export HUSHLINE_SOCIAL_TRANSIENT_RETRY_MAX_ATTEMPTS=3
      export HUSHLINE_SOCIAL_TRANSIENT_RETRY_INTERVAL_SECONDS=0
      fail() {
        echo attempt >> ${quote(counter)}
        echo 'failed to connect to websocket: HTTP 401 token_expired'
        return 7
      }
      run_with_transient_retry planner fail
    `], { encoding: 'utf8' });
    assert.equal(result.status, 7);
    assert.equal(fs.readFileSync(counter, 'utf8'), 'attempt\n');
    assert.doesNotMatch(result.stdout, /Retrying/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
