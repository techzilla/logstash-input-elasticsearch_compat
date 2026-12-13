# Releasing

Releases are driven by [Conventional Commits](https://www.conventionalcommits.org/) and
[release-please](https://github.com/googleapis/release-please). Nobody edits versions or the
changelog by hand.

## How it works

1. Every change lands on `main` as a squash merge whose subject is the PR title, e.g.
   `fix: reject empty bulk bodies` or `fix(deps): update Netty to 4.1.141`.
2. On each push to `main`, [release.yml](.github/workflows/release.yml) runs release-please. It
   reads the commits since the last `vX.Y.Z` release:
   - only `chore`, `ci`, `test`, `build`, `docs`, `style`, `refactor`: nothing to release.
   - any `fix`, `perf` or `revert`: patch. Any `feat`: minor. `!` after the type or a
     `BREAKING CHANGE:` footer: major.
   It then opens or updates one release PR that bumps `VERSION`, `pom.xml`,
   `.release-please-manifest.json` and `CHANGELOG.md`.
3. Merge the release PR when you want to release. release-please tags the merge commit and
   creates the GitHub release. The same workflow then runs the full [CI](.github/workflows/ci.yml)
   (unit, Ruby, Docker integration tests, Grype audit) on the tagged commit, and publishes that
   exact gem to RubyGems, verifies the published bytes, and attaches the gem, SBOM and checksums
   to the GitHub release.

The release PR is created with `GITHUB_TOKEN`, which does not trigger `pull_request` workflows,
so release.yml dispatches CI on the release PR branch. That run reports the required
"Unit, Ruby and integration tests" check on the PR's commit.

0.1.0 was published before release-please and has no tag. `bootstrap-sha` in
[release-please-config.json](release-please-config.json) names its source commit (rebuilt and
verified runtime-equivalent to the RubyGems gem), and the manifest records 0.1.0 as the
previous version. Later releases are tagged by release-please.

## Dependency updates

Renovate labels each update with its commit type, using its default rule:

- `fix(deps)`: Maven dependencies shipped in the gem (compile scope: Netty, Jackson). These
  trigger a patch release.
- `chore(deps)`: everything else: test dependencies, Maven plugins, GitHub Actions, toolchain
  pins and log4j (provided by Logstash, not shipped). No release.

Patch and minor updates merge automatically once CI passes; major updates wait for review.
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
   - Actions > General: allow GitHub Actions to create and approve pull requests.
   - Squash merging with the PR title as the commit subject and the PR body as the message;
     auto-merge enabled.
   - Ruleset on `main`: require the "Unit, Ruby and integration tests" check, block force pushes
     and deletion.
3. Install the Renovate GitHub App for the repository.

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
