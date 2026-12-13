# Releasing

Releases are published by GitHub Actions ([release.yml](.github/workflows/release.yml)) when a
`v<version>` tag is pushed. [ci.yml](.github/workflows/ci.yml) runs the same tests on every push to
`main` and on pull requests.

## One-time setup

1. Create a [RubyGems](https://rubygems.org) account with MFA enabled.
2. On rubygems.org, add a **trusted publisher** (for a gem not yet published, use
   *Pending trusted publishers* in your profile):
   - Gem name: `logstash-input-elasticsearch_compat`
   - Repository owner / name: `techzilla` / `logstash-input-elasticsearch_compat`
   - Workflow filename: `release.yml`
   - Environment: `rubygems`
3. In the GitHub repository settings, create the `rubygems` environment. Optionally require a
   reviewer so each publish waits for approval.

For the first publication using a pending trusted publisher, set the repository Actions
variable `RUBYGEMS_OWNER_ID` to the numeric account ID shown on the RubyGems
Pending Trusted Publishers page. Existing gems do not require this variable.

No API key is stored anywhere: the workflow exchanges a short-lived GitHub OIDC token for a
RubyGems credential.

## Each release

1. **Version**: set the same version in `VERSION` and `pom.xml` (`<version>`).
2. **Changelog**: add a `## <version>` section to `CHANGELOG.md` (it becomes the GitHub release
   notes).
3. **Verify locally** (optional; CI repeats it), Docker required:
   ```bash
   mise install
   mvn verify -Pintegration
   jruby -S rspec spec/inputs
   ```
   Performance checks are not run in CI: `mvn verify -Pintegration,throughput`.
4. **Commit, tag, push**:
   ```bash
   git commit -am "release: v<version>"
   git tag -a v<version> -m "v<version>"
   git push origin main v<version>
   ```
   The release workflow checks that the tag, `VERSION`, `pom.xml` and the changelog agree, runs
   the full test suite, publishes the gem to RubyGems and creates a GitHub release with the gem
   attached.
5. **Smoke test** the published gem on a clean Logstash:
   `bin/logstash-plugin install logstash-input-elasticsearch_compat`.

## Manual fallback

```bash
mvn package -DskipTests
jruby -S gem build logstash-input-elasticsearch_compat.gemspec
gem push logstash-input-elasticsearch_compat-<version>-java.gem
```


## Autonomous maintenance

The main branch is the only release line. Renovate opens dependency PRs.
Enable repository auto-merge, squash merging (PR title as commit subject,
PR body as commit body), and require the CI check before enabling Renovate
automerge. Do not allow unreviewed bypass of checks. Direct release commits
from GitHub Actions must be permitted by the chosen branch rules; a rule
requiring PRs for every actor will block automatic release commits. If direct
automation pushes cannot be authorized, keep AUTO_RELEASE disabled and use
manual tags instead.

Install the hosted Renovate GitHub App for this repository. Enable GitHub
dependency graph and vulnerability alerts. Renovate handles direct updates;
transitive-only vulnerabilities may need an explicit dependency-management
override. Major upgrades require human review. CI audits runtime dependencies
by generating a CycloneDX SBOM of resolved Maven compile/runtime dependencies
and scanning it with Anchore Grype. The same scanner runs against the published
release's dependency graph daily. High or critical findings and scanner failures
block CI; no NVD API key is required. The original OWASP audit profile remains
available for optional local use (configure an NVD API key separately).

CI runs on pull requests, main pushes, and daily. Successful main CI triggers
prepare-release.yml. It verifies the tested commit is still main, compares
the candidate built at the published version with the published Java gem,
and classifies first-parent commits since the published tag:

- fix, security, deps, perf, revert, refactor: patch
- feat: minor
- conventional commit exclamation mark or BREAKING CHANGE footer: major
- ci, test, docs, chore, style, build: no release intent

An identical runtime artifact always vetoes a release. A changed artifact
with missing classification blocks release. The comparison ignores archive
timestamps/order, the project's embedded build POM, top-level Markdown,
standalone docs and the raw gemspec (runtime gem metadata is compared).
Bytecode changes including debug information can still cause differences.
Licensing, runtime resources, dependency metadata and JAR contents are compared.
Any comparison error blocks publication.

By default prepare-release runs in dry-run mode. Set the repository Actions
variable AUTO_RELEASE=true only after reviewing dry-run results, verifying
required checks, confirming trusted publishing, and exercising the tests.
The initial release is explicit: push the intended version tag after these
workflows land. Subsequent automated releases update VERSION, pom.xml and
CHANGELOG.md, atomically push the release commit and tag, then explicitly
dispatch release.yml with the built-in GITHUB_TOKEN. No GitHub App private
key or personal token is required. A failed publication retries the same
tag on a subsequent successful main CI run; no new version is allocated.
Published gems are compared before a retry attaches the actual RubyGems
artifact to GitHub. The release also attaches a resolved runtime Maven SBOM
and checksums. The published-dependency audit resolves the graph at the
published tag; it is not a scan of the downloaded shaded binary.

Manual dispatch of Release must select a stable vX.Y.Z tag. Manual release
tags are an explicit override of the autonomous release gate; do not use
them for routine dependency maintenance.

Run release tool unit tests locally:
    python3 -m unittest discover -s scripts -p 'test_*.py'
