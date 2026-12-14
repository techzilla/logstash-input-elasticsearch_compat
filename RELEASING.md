# Releasing

Releases are driven by [Conventional Commits](https://www.conventionalcommits.org/) and
[release-please](https://github.com/googleapis/release-please). Nobody edits versions or the
changelog by hand.

## How it works

1. Every change lands on `main` as a squash merge whose subject is the PR title, e.g.
   `fix: reject empty bulk bodies` or `fix(deps): update netty to 4.1.141 [SECURITY]`.
2. On each push to `main`, [release.yml](.github/workflows/release.yml) runs release-please. It
   reads the commits since the last `vX.Y.Z` release:
   - only `chore`, `ci`, `test`, `build`, `docs`, `style`, `refactor`: nothing to release.
   - any `fix`, `perf` or `revert`: patch. Any `feat`: minor. `!` after the type or a
     `BREAKING CHANGE:` footer: major.
   It then opens or updates one release PR that bumps `VERSION`, `pom.xml`,
   `.release-please-manifest.json` and `CHANGELOG.md`, and enables auto-merge on it.
3. When the required CI check passes on the release PR, GitHub merges it. release-please tags
   the merge commit and creates the GitHub release. The same workflow then runs the full [CI](.github/workflows/ci.yml)
   (unit, Ruby, Docker integration tests, Grype audit) on the tagged commit, and publishes that
   exact gem to RubyGems, verifies the published bytes, and attaches the gem, SBOM and checksums
   to the GitHub release.

release-please runs with a token from the release GitHub App. Pull requests and merges made
with the built-in `GITHUB_TOKEN` trigger no workflows: the release PR would get no CI (so the
required check could never pass) and merging it would not start the release. Without the App
configured, release.yml falls back to `GITHUB_TOKEN` and warns; then approve the release PR's
parked CI run ("Approve workflows to run") and merge it by hand.

0.1.0 was published before release-please and has no tag. `bootstrap-sha` in
[release-please-config.json](release-please-config.json) names its source commit (rebuilt and
verified runtime-equivalent to the RubyGems gem), and the manifest records 0.1.0 as the
previous version. Later releases are tagged by release-please.

## Dependency updates

Releases happen for security fixes, not for routine dependency updates.

- Routine updates are `chore(deps)` (`:semanticCommitTypeAll(chore)`): they keep `main` current
  and never release. Patch and minor updates merge automatically once CI passes; majors wait
  for review.
- Security updates are `fix(deps): ... [SECURITY]` (`vulnerabilityAlerts.semanticCommitType`)
  and release a patch. Renovate opens them immediately, ignoring the 3-day minimum release age,
  from GitHub's Dependabot alerts (enabled in the repository settings) and the OSV database
  (`osvVulnerabilityAlerts`, experimental, direct dependencies only). A security fix in a
  dependency the gem does not ship (test libraries, log4j) also releases, harmlessly.

Grype is a gate, not a trigger: CI fails any build with a high or critical vulnerability in its
runtime dependencies, and the daily published-release audit alerts when the released gem is
affected. Both count only vulnerabilities with a fixed version available (`only-fixed`), so they
fail when there is something to act on; unfixed ones show only in Dependabot alerts.

**Advisory after a routine update.** If Renovate already moved `main` to a fixed version as a
routine update before the advisory appeared, Renovate has nothing left to open, so nothing
releases. The 3-day minimum release age makes this less likely, but when the daily
published-release audit fails while CI on `main` passes, release by hand: merge a PR whose
title is `fix(security): release patched <dependency> (<CVE>)` (an empty commit is enough).

A vulnerability that is only fixed by overriding a transitive dependency needs a hand-written
`fix(deps): ...` commit.

## Writing commits

Use `fix:` or `feat:` only for changes users of the plugin receive. Tests, CI, docs and tooling
use their own types and never trigger a release. To force a specific version, add a
`Release-As: X.Y.Z` footer to a commit.

The [PR title](.github/workflows/pr-title.yml) check flags titles that are not Conventional
Commits.

## One-time setup

1. RubyGems **trusted publisher** for `logstash-input-elasticsearch_compat`: repository
   `techzilla/logstash-input-elasticsearch_compat`, workflow `release.yml`, environment
   `rubygems`. No API key is stored; the workflow exchanges a GitHub OIDC token.
2. GitHub repository settings:
   - Environment `rubygems` (optionally with a required reviewer to approve each publish).
   - Dependabot alerts enabled (Settings > Advanced Security), so Renovate sees advisories.
   - Release GitHub App (see below); without it, also allow GitHub Actions to create and approve
     pull requests (Actions > General).
   - Squash merging with the PR title as the commit subject and the PR body as the message;
     auto-merge enabled.
   - Ruleset on `main`: require the "Unit, Ruby and integration tests" check, block force pushes
     and deletion.
3. Install the Renovate GitHub App for the repository.
4. Create the release GitHub App: a private App owned by you, installed only on this repository,
   no webhook, with repository permissions **Contents**, **Pull requests** and **Issues** set to
   read and write. Store its client ID as the Actions variable `RELEASE_APP_CLIENT_ID` and a
   generated private key as the secret `RELEASE_APP_PRIVATE_KEY` of the `release` environment,
   whose deployment branches are limited to `main`, so no other branch's workflows can read it:
   `gh secret set RELEASE_APP_PRIVATE_KEY --env release < key.pem`. It needs no bypass in
   the ruleset: its release PR passes the same required check as any other PR.

## Verifying locally

Docker required:

```bash
mise install
mvn verify -Pintegration
jruby -S rspec spec/inputs
```

Performance checks are not run in CI: `mvn verify -Pintegration,throughput`.

## If something fails

- **Publish failed** after the tag was created: open the failed Release run and use
  *Re-run failed jobs*. The tested gem is kept for 30 days. Publishing is idempotent: a version
  already on RubyGems is not pushed again, but its bytes are still checked.
- **Manual fallback**, from a checkout of the tag:

  ```bash
  mvn package -DskipTests
  jruby -S gem build logstash-input-elasticsearch_compat.gemspec
  gem push logstash-input-elasticsearch_compat-<version>-java.gem
  ```

The daily [published dependency audit](.github/workflows/security.yml) rebuilds the runtime
dependency graph at the latest released tag and scans it with Grype.
