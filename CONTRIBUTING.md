# Contributing to ApplyPilot

Thank you for your interest in contributing to ApplyPilot. This guide covers everything you need to get started.

## Development Setup

### Prerequisites

- Python 3.11 or higher
- Git

### Clone and Install

```bash
git clone https://github.com/Pickle-Pixel/ApplyPilot.git
cd ApplyPilot
pip install -e ".[dev]"
playwright install chromium
```

This installs ApplyPilot in editable mode with all development dependencies (pytest, ruff, etc.) and downloads the Chromium browser binary for Playwright.

### Enable the pre-push hook

Point git at the tracked hooks directory once per clone so the same checks CI
runs (`ruff check src/` + `pytest tests/`) run automatically before every push:

```bash
git config core.hooksPath .githooks
```

A push that fails lint or tests is blocked; bypass with `git push --no-verify`
if you really need to.

### Verify Installation

```bash
applypilot --version
pytest tests/ -v
ruff check src/
```

## How to Contribute

### Adding New Workday Employers

Workday employer portals are configured in `src/applypilot/config/employers.yaml`. To add a new employer:

1. Find the company's Workday career portal URL (`https://{tenant}.wd{N}.myworkdayjobs.com/{site_id}`)
2. Note the tenant, the instance number (wd1, wd3, wd5, etc.) and the site ID
3. Add an entry under `employers:` in `src/applypilot/config/employers.yaml`:

```yaml
  company:
    name: "Company Name"
    tenant: "company"
    site_id: "Company_Careers"
    base_url: "https://company.wd5.myworkdayjobs.com"
```

4. Test discovery: `applypilot run discover --source workday`
5. Submit a PR with the new entry

### Adding New Career Sites

Direct career sites are configured in `src/applypilot/config/sites.yaml` and scraped by the AI-powered smart extractor. To add a new site:

1. Find the careers search URL and replace the query and location with `{query_encoded}` and `{location_encoded}`
2. Add an entry under `sites:` in `src/applypilot/config/sites.yaml`:

```yaml
  - name: "Company Name"
    url: "https://company.com/careers?q={query_encoded}&l={location_encoded}"
    type: search
```

3. Test: `applypilot run discover --source smartextract`
4. Submit a PR

### Bug Fixes and Features

1. Check existing [issues](https://github.com/Pickle-Pixel/ApplyPilot/issues) to avoid duplicating work
2. For new features, open an issue first to discuss the approach
3. Fork the repo and create a feature branch from `main`
4. Write your code with type hints and docstrings
5. Add tests for new functionality
6. Update the CHANGELOG.md under an `[Unreleased]` section
7. Submit a PR

## Running Tests

```bash
# Run all tests
pytest tests/ -v

# Run a specific test file
pytest tests/test_master_tailor.py -v
```

## Linting and Code Style

ApplyPilot uses [Ruff](https://docs.astral.sh/ruff/) for linting and formatting.

```bash
# Check for issues
ruff check src/

# Auto-fix what can be fixed
ruff check src/ --fix

# Format code
ruff format src/
```

### Code Style Guidelines

- **Type hints**: All function signatures must have type annotations
- **Docstrings**: All public functions and classes must have docstrings (Google style)
- **Naming**: snake_case for functions and variables, PascalCase for classes
- **Imports**: Sorted by Ruff (isort-compatible)
- **Line length**: 120 characters maximum

## PR Guidelines

- **One feature per PR.** Keep changes focused and reviewable.
- **Include tests.** New features need test coverage. Bug fixes need a regression test.
- **Update CHANGELOG.md.** Add your changes under `[Unreleased]`.
- **Write a clear PR description.** Explain what changed and why.
- **Keep commits clean.** Squash fixup commits before requesting review.
- **CI must pass.** All linting and tests must be green.

## Project Structure

```
ApplyPilot/
├── src/applypilot/       # Main package
│   ├── __init__.py
│   ├── cli.py            # CLI entry points
│   ├── pipeline.py       # Stage orchestration (run, --stream)
│   ├── discovery/        # Stage 1: job discovery scrapers
│   ├── enrichment/       # Stage 2: description extraction
│   ├── scoring/          # Stages 3-5: scoring, resume tailoring, cover letters
│   ├── apply/            # Stage 6: browser automation
│   ├── tracking/         # Stage 7: Gmail response tracking
│   ├── wizard/           # `applypilot init`
│   └── config/           # Default configuration files (employers, sites, searches)
├── web/                  # Next.js dashboard served by `applypilot dashboard`
├── tests/                # Test suite
├── docs/                 # Documentation
└── pyproject.toml        # Package configuration
```

## License

By contributing to ApplyPilot, you agree that your contributions will be licensed under the [GNU Affero General Public License v3.0](LICENSE).
