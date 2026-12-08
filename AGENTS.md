# Repository conventions

- Use English documentation and commit subjects.
- When a commit is authorized, use `feat:`, `fix:`, `chore:`, or `doc:` (optional scope, for example `fix(public-api): ...`). Do not create commits or push without user authorization.
- After the initial versioning bootstrap, submit changes through a feature-branch PR targeting `develop`. Never push directly to `main` or `develop`; promotion to main also requires a PR. The repository owner must approve changes, except that the owner may merge PRs without review approval. Required checks and conversation resolution apply to everyone, including the owner.
- Follow `VERSIONING.md`: published service versions are derived from reachable release tags and commit counts. Never move or overwrite a published release tag.
- Promote the same image digest through develop, stage, Preproduction and Production; do not rebuild during promotion.
- Keep each service independently buildable. Synchronize shared observability source with `scripts/sync-observability.ps1`.
