# Releasing

Releases are published by GitHub Actions ([release.yml](.github/workflows/release.yml)) from the exact validated CI artifact for a `v<version>` tag. [ci.yml](.github/workflows/ci.yml) runs the same tests on every push to
`main` and on pull requests.

## One-time setup

1. Create a [RubyGems](https://rubygems.org) account with MFA enabled.
2. On rubygems.org, verify the **trusted publisher** for the gem:
   - Gem name: `logstash-input-elasticsearch_compat`
   - Repository owner / name: `techzilla` / `logstash-input-elasticsearch_compat`
   - Workflow filename: `release.yml`
   - Environment: `rubygems`
3. In the GitHub repository settings, create the `rubygems` environment. Optionally require a
   reviewer so each publish waits for approval.

For a genuinely new gem name, configure a pending trusted publisher with the same
settings and set the repository Actions variable RUBYGEMS_OWNER_ID to your numeric
RubyGems account ID. Existing gems do not require this variable.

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
4. **Commit and validate**: push the versioned commit to a temporary branch, dispatch
   CI on that branch, and wait for the exact commit to pass. For a manual release,
   push the validated commit to main, dispatch CI on main and wait for success.
   Then push the tag pointing to that same commit. The release workflow verifies
   version consistency, retrieves the CI bundle, and publishes without rebuilding.
   If a manual tag already exists without CI, dispatch CI on that tag and retry Release.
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
automerge. Require the GitHub Actions check "Unit, Ruby and integration tests" on main,
prevent force pushes and deletion, and do not require a pull request for
every change. No bypass actor is needed. Temporary release-candidate branches
must allow creation and deletion without required checks; their exact commits
are validated before being fast-forwarded into main.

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
prepare-release.yml. Release necessity is determined by comparing the validated
main artifact to the latest stable published Java gem, without consulting Git
tags or GitHub Release assets. If no artifact has been published, publication is
needed. If the artifacts are equivalent, stop; if different, determine the version.

Version determination uses the declared VERSION for an unpublished gem. For an
existing publication with a matching tag, classify first-parent commits since
that tag. If the published version has no matching tag, increment the major
version and record the missing-tag policy in the changelog. No historical
reference is invented. Conventional classifications:

- fix, security, deps, perf, revert, refactor: patch
- feat: minor
- conventional commit exclamation mark or BREAKING CHANGE footer: major
- ci, test, docs, chore, style, build: no release intent

An identical runtime artifact always vetoes a release. A changed artifact
with an available tag but missing classification blocks release. The comparison ignores archive
timestamps/order, the project's embedded build POM, top-level Markdown,
standalone docs and the raw gemspec (runtime gem metadata is compared).
Bytecode changes including debug information can still cause differences.
Licensing, runtime resources, dependency metadata and JAR contents are compared.
Any comparison error blocks publication. Changed JARs report added, removed,
and modified entries plus text diffs for selected META-INF metadata. The
Artifact diagnostics workflow can compare an existing retained CI bundle
against its same-version RubyGems artifact without rebuilding either.

By default prepare-release runs in dry-run mode. Set the repository Actions
variable AUTO_RELEASE=true only after reviewing dry-run results, verifying
required checks, confirming trusted publishing, and exercising the tests.
No special-case versions or historical source commits are required. The initial release's
version is selected from VERSION; its tag is created only after validated main CI.
Publication reconciliation independently retries pending tagged versions and
incomplete pipeline-managed releases. Untagged historical releases and manual
publications do not need GitHub Release assets. An in-flight version mismatch is
handled by reconciliation; unexplained mismatches block promotion.

For an initial publication, the existing main CI artifact and declared version
are used directly: no version bump, candidate commit or rebuild is needed.
VERSION, pom.xml and the initial changelog section must agree.
Automated releases update VERSION, pom.xml and CHANGELOG.md
on a temporary release-candidate branch, explicitly dispatch standalone CI,
and wait for success on that exact commit. CI retains the integration-tested
gem, resolved runtime Maven SBOM, checksums and source SHA for 90 days.
The controller rejects stale candidates, atomically fast-forwards main and
creates an annotated tag pinning the CI run and attempt, then dispatches
release.yml with the built-in GITHUB_TOKEN. Publication verifies that the
pinned CI run passed for the exact commit, verifies the bundle, and uploads
the original gem without rebuilding or re-running tests. No GitHub App
private key or personal token is required. Failed publication retries the
same tag and original artifact on subsequent successful main CI; no new
version is allocated. If the artifact expires, publication fails closed and
requires manual recovery. If the gem already exists on RubyGems, its bytes
must match the validated gem before creating or updating GitHub Release
assets. The published-dependency audit resolves the graph at the published tag.
If the tag is absent, it scans JARs extracted from the actual published gem;
shading may limit binary dependency detection.

Manual dispatch of Release must select a stable vX.Y.Z tag. Manual release
tags are an explicit override of the autonomous release gate; do not use
them for routine dependency maintenance.

Run release tool unit tests locally:
    python3 -m unittest discover -s scripts -p 'test_*.py'
