# Service release versions

Each service has an independent `MAJOR.MINOR.PATCH` version and immutable Git tags named `<service-id>/vX.Y.Z`. `Version.props` provides the standalone/local baseline (initially `0.1.0`). Published builds receive the calculated version at compile time; CI does not create version-bump commits or rewrite source history.

Use English Conventional Commit subjects: `feat: ...`, `fix: ...`, `chore: ...`, or `doc: ...`. Optional scopes are supported, for example `fix(public-api): handle timeouts`. Scope is descriptive; changed paths decide which services are affected. Breaking changes require a separately reviewed major-version policy; `!` is rejected by this automation.

After a merge/push to `develop`, each affected service pipeline finds its highest reachable release tag and counts non-merge commits since it. Commits are counted once, including commits from merged branches. With squash merges, the squash commit counts once. Shared scripts, workflows, observability, CI configuration and Markdown changes affect all services. Historical commits through `dd39e2a` are excluded from the initial count.

- Each `feat` adds one minor version and resets the previous patch to zero.
- Each `fix`, `chore`, and `doc` adds one patch version, including when features are present.
- Example: `1.4.7` plus two features, one fix and one documentation commit becomes `1.6.2`.
- No new relevant commits means no new release. Unsupported commit subjects fail release calculation.

All four types advance versions so maintenance and documentation releases have distinct, traceable identities. Existing tags are never moved or deleted. The annotated release tag records version, commit counts, source revision and exact GHCR image digest. Creation happens only after the built image passes the runtime/logging smoke tests and is pushed successfully. Failed attempts may leave unreferenced images; retries use unique upload tags.

## Promotion

1. Merge into `develop`: build and verify each affected service once, publish to GHCR, create its release tag.
2. On the GitHub Actions page select that service's workflow on `main`, choose `stage`, and supply its exact release tag (for example `public-api/v0.2.0`).
3. Repeat with `Preproduction`, then `Production`, using the **same release tag**.

Promotion pulls the recorded digest and runs the service under the target environment. It never rebuilds the image. A successful check creates an immutable approval tag such as `public-api/stage/v0.2.0` with the same release identity. Later environments require the previous approval. These tags record image qualification, **not application deployment**. Deployment remains deferred. Configure GitHub Environment reviewers as organizational policy requires.

Pushes to `main` and pull requests validate locally without publishing. Select `develop` on the develop branch to retry a release manually. Serialize release operations per service. Do not force-push develop or rewrite release tags. Protect `develop` and `main` with two active rulesets. `ci/branch-ruleset.json` requires pull requests, the commit-policy check with an up-to-date branch, and resolved conversations, and blocks force pushes and deletion; it has no bypass actors, including administrators. `ci/owner-review-ruleset.json` separately requires one code-owner approval and automatically exempts only repository owner `khojastedev-bit` (GitHub user ID `233403548`) from that review rule. When migrating from classic branch protection, create and verify both rulesets before removing the classic protection rules. To roll back, restore classic branch protection before removing its replacement ruleset. Administrators must configure enforcement according to their GitHub plan.

## Logs

Every event includes the compiled `service.version`. `labels.ServiceRevision` identifies the source commit when available. Runtime `Service__Version` does not override compiled identity. In Kibana, use `service.name : "PublicApi" and service.version : "0.2.0"` to inspect a release across environments. Local source builds use `Version.props`; Docker builds accept `SERVICE_VERSION` and `SOURCE_REVISION` build arguments.

Run `python scripts/test_release.py` for count, history and tag immutability tests. The service pipelines additionally execute image startup, shutdown, request uniqueness, exception and JSON/ECS identity checks.
