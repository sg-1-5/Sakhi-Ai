# Contributing

Use `main` for stable releases and `develop` for shared integration. Once the maintainers establish `develop`, branch from it as `feature/ai-<task>` or `feature/platform-<task>`. Open PRs into `develop` and use reviewed release PRs to `main`. Require the other developer's approval and passing CI before merging. Replace CODEOWNERS placeholders and configure branch protection before relying on GitHub enforcement. Do not push without approval, force push, or manufacture history.

Read [AGENTS.md](AGENTS.md) and the [ownership map](docs/TEAM_RESPONSIBILITIES.md). Agree in a shared PR on contract changes or changes to another developer's area. Keep PRs small and mention migrations, contract impact, security or safety implications, commands and actual results. Keep the corresponding build log current.

Use synthetic fixtures and free local tools. Keep secrets and health records out of commits, PRs and CI output. Run the [local checks](README.md#checks) before requesting review.
