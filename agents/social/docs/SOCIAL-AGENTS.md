# Hush Line Social Agents

This repository owns the complete Hush Line social agent implementation: launchd
wrappers, agent shell entrypoints, Node planners/publishers, rendering libraries,
templates, assets, prereq checks, package files, tests, and LaunchAgent/LaunchDaemon
templates.

The `hushline-social` repository is only the runtime archive/env checkout. It may contain
generated archives and `.env.launchd`, but it must not own agent source code.

## Repository Layout

Default sibling layout:

```text
parent/
  hushline-agents/
  hushline-social/
```

Set `HUSHLINE_SOCIAL_REPO_DIR` when the social archive/env checkout is not a sibling of
`hushline-agents`. Feature screenshots are fetched online from the published
latest manifest before planning; a screenshots Git checkout is not used.
Downloads replace `~/.cache/hushline/screenshots/latest`, configurable with
`HUSHLINE_SCREENSHOT_CACHE_DIR`. `HUSHLINE_SCREENSHOTS_BASE_URL` overrides the
published source for testing. Only fold screenshots are downloaded, with a
64 MiB cache limit, 4 MiB per image, 256 images, and a 1 MiB manifest limit.
Replacement is staged and old releases are removed. A failed download preserves
the previous cache but stops the run; it does not silently publish stale images.
The existing cache plus a replacement may temporarily use up to 128 MiB.
Standalone planning commands require running `node agents/social/scripts/sync-latest-screenshots.js`
first. Scheduled and manual agent wrappers do this automatically.

## Schedules

Default local-time launchd schedules:

- `com.hushline.social.whistleblower-news-post-agent`: daily at 04:00, publishes at a random target between 04:00 and 09:00
- `com.hushline.social.hushline-feature-post-agent`: daily at 04:00, publishes at a random target between 04:00 and 09:00
- `com.hushline.social.hushline-verified-user-post-agent`: Monday through Friday at 04:00, selects one weekday per week, then publishes at a random target between 04:00 and 09:00

The scheduled posting agents plan and publish through one launchd job per content type.
Direct manual runs do not apply randomized timing or weekly weekday selection unless
`HUSHLINE_SOCIAL_RANDOMIZE_POST_WINDOW=1` is set.

## Freshness and Archive Safety

The feature planner fails closed when every screenshot candidate would repeat a recent
topic or concept. If the unused-screenshot rotation is stale, it expands across older
visuals and selects one only when the underlying topic and concept are still fresh. It
does not publish a cooldown fallback merely to fill the schedule.

Validation blocks repeated recent topics and concepts as well as paraphrased premises.
A different hook, template, or content format is not sufficient when the reader
problem, workflow decision, and lesson remain substantially the same.

Published records must be committed to the configured `HUSHLINE_SOCIAL_REPO_DIR`.
Automatic cleanup refuses to remove an unarchived `*-publication.json`; archive or
recover that dated folder before starting another scheduled run.

If the unused screenshot rotation contains only a blocked weekly category or saturated
topic, the feature planner expands across older screenshots and chooses an otherwise
eligible topic. Topic saturation and weekly caps remain enforced during that expansion.

## Clean Run Isolation

Every social runner waits for its randomized publication target before taking the
shared `hushline-social` checkout lock. While holding that lock, it resets tracked
changes, removes untracked files, performs a fast-forward-only pull, plans the post,
publishes enabled platforms, and archives the resulting publication records. This
prevents concurrent launchd jobs from mutating the same Git index or cleaning another
job's in-progress artifacts.

The lock wait defaults to one hour and can be changed with
`HUSHLINE_SOCIAL_REPO_LOCK_TIMEOUT_SECONDS`. A run fails closed when the lock cannot be
acquired or when an earlier publication record has not been archived; it never deletes
an unarchived `*-publication.json` merely to obtain a clean checkout.

LinkedIn is always published first. Mastodon and Bluesky are optional secondary
targets. Enable them with `HUSHLINE_SOCIAL_MASTODON_ENABLED=1` and
`HUSHLINE_SOCIAL_BLUESKY_ENABLED=1` in the launchd env file.

## Install

GUI user LaunchAgents:

```bash
./agents/social/scripts/install_launch_agent.sh --scope gui
```

Server LaunchDaemons:

```bash
sudo ./agents/social/scripts/install_launch_agent.sh --scope daemon
```

Prereq check:

```bash
./agents/social/scripts/check_launchd_prereqs.sh --scope gui
./agents/social/scripts/check_launchd_prereqs.sh --scope daemon
```

The installer reads `hushline-social/.env.launchd` by default. Override with
`--env-file /path/to/.env.launchd` or `HUSHLINE_SOCIAL_ENV_FILE`.

For daemon installs, the env file must be mode `600` or stricter and owned by the
target launchd user selected by `sudo`. The prereq checker reads only simple
`KEY=VALUE` or `export KEY=VALUE` entries; shell commands, substitutions, and other
shell syntax are not supported in `.env.launchd`.

Required publishing env:

- `LINKEDIN_ACCESS_TOKEN`
- `LINKEDIN_AUTHOR_URN`

Optional Mastodon publishing env:

- `HUSHLINE_SOCIAL_MASTODON_ENABLED=1`
- `MASTODON_INSTANCE_URL` using `https://`
- `MASTODON_ACCESS_TOKEN`
- `MASTODON_VISIBILITY` set to `public`, `unlisted`, `private`, or `direct`; defaults to `public`

Optional Bluesky publishing env:

- `HUSHLINE_SOCIAL_BLUESKY_ENABLED=1`
- `BLUESKY_IDENTIFIER` set to the Bluesky handle or DID
- `BLUESKY_APP_PASSWORD` set to a Bluesky app password
- `BLUESKY_SERVICE_URL` using `https://`; defaults to `https://bsky.social`

## Manual Runs

Use the wrappers so env loading, locking, retries, and repo updates match
scheduled runs:

```bash
./agents/social/scripts/run_whistleblower_news_post_agent_launchd.sh
./agents/social/scripts/run_hushline_feature_post_agent_launchd.sh
./agents/social/scripts/run_hushline_verified_user_post_agent_launchd.sh
```

Date overrides:

```bash
./agents/social/scripts/run_whistleblower_news_post_agent_launchd.sh --date YYYY-MM-DD
./agents/social/scripts/run_hushline_feature_post_agent_launchd.sh --date YYYY-MM-DD
./agents/social/scripts/run_hushline_verified_user_post_agent_launchd.sh --date YYYY-MM-DD
```

Manual daily plan-and-publish flow:

```bash
./agents/social/scripts/run_manual_daily_post_launchd.sh --date YYYY-MM-DD
```

## Logs

Launchd stdout and stderr logs are written under:

```text
hushline-agents/logs/social/
```

The combined wrapper log defaults to:

```text
hushline-agents/logs/social/social-daily.log
```

## Boundaries

- Change all social agent code, templates, package files, tests, deploy templates, and
  social runner docs in this repository.
- Keep generated archives in the configured social archive checkout unless a workflow
  explicitly writes them elsewhere.
- Do not commit `.env.launchd`, Codex transcripts, access tokens, private keys, or
  unsanitized runtime logs.

### Recovering expired Codex authentication

The feature runner uses `CODEX_HOME=/Users/scidsg/.codex-hushline-agents` in
the installed launchd configuration. A normal terminal login may use a different
credential cache. For an expired or revoked refresh token, sign in using the
runner's home: `env CODEX_HOME=/Users/scidsg/.codex-hushline-agents codex login`.
Use the configured home and service user if your installation differs.
`codex login status` reports the stored login method; it does not prove a request
will authenticate successfully. Never paste authentication files into logs or tickets.

The planner stops on terminal authentication errors without repeating the prompt
or retrying. The outer connection retry also rejects these errors, even when the
transcript includes “failed to connect to websocket.” Ordinary network failures
retain their retry behavior. Verify authentication before manually rerunning a
publishing wrapper; that wrapper publishes content.
