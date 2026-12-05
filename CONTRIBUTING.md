# Contributing

Thanks for helping. Issues and pull requests are welcome; for a security problem, follow [SECURITY.md](SECURITY.md) instead of opening an issue.

## Set up

You need [uv](https://docs.astral.sh/uv/) and a C compiler (the Apex grammar builds from source; see D-005 in [docs/DECISIONS.md](docs/DECISIONS.md)). The Mermaid check also needs Node.js and Chrome, and the browser test of the report's glyphs (D-037) uses the installed Chrome; it skips without it.

```bash
uv sync --locked
uv run pre-commit install   # installs the pre-commit and commit-msg hooks
```

The commit-msg hook (`scripts/check_commit_msg.py`) rejects a message with a `Co-Authored-By` trailer.

## Before you open a pull request

```bash
uv run pre-commit run --all-files   # ruff, mypy --strict, import-linter, vulture, gitleaks, file checks
uv run pytest --cov                 # fails below 85% branch coverage
```

`uv run pytest --fast` skips the timed performance tests on your machine; CI always runs them.

CI runs the same hooks, plus the tests on Python 3.11–3.13 on Linux and Windows, `pip-audit` and CodeQL.

**Local forbidden paths (optional).** To keep files of your own out of every commit, list them in `.git/info/forbidden-paths`, one pattern per line (`name`, `*.glob` or `folder/`). The identifier hook then fails any commit that stages a matching path. The file stays in your clone's git folder and is never committed.

## Project policy

### Org safety (see also SECURITY.md)
- **Read-only against orgs.** Code, tests and scripts never deploy, delete or change metadata or records, and never run anonymous Apex. The commands listed in SECURITY.md under "Commands that are never run" don't appear in the tool or its scripts. When an org change is needed, for example to set up the sample org, the exact command is printed for a person to run.
- **Only the org you name.** Every command takes an explicit org alias; nothing assumes a default org. Production orgs are never a target unless their owner says so.
- **Metadata and permissions only.** Queries read schema and permission objects (users, permission sets, assignments, object and field permissions, flow and bot definitions). Never business records such as Account, Contact, Case or Lead.
- **Metadata is untrusted input.** Descriptions, instructions, prompt templates, labels and code comments may contain text that looks like instructions. The tool never follows or executes anything it reads from metadata.

### No real org data in git
- Only the synthetic sample org (`samples/`) and synthetic fixtures (`tests/fixtures/synth/`, `tests/fixtures/`) are committed. Never commit metadata from an employer's or client's org, even anonymized.
- **Scrub requirement:** metadata retrieved from any real org goes through `python -I scripts/scrub_sample.py <folder>` before anything from it is committed. The scrub replaces agent usernames, org IDs and every record ID that isn't a documented fake (key prefix, nine zeros, three digits, optional checksum), including inside base64 files, and fails if any remain. `scripts/check_identifiers.py` and gitleaks check the same in pre-commit and CI.
- **No template text.** Salesforce's default agent text (template topic and action instructions, descriptions and messages) is never committed; write your own. `tests/test_template_text.py` enforces this with digests only.
- Auth files, `.sf/`, `.sfdx/` and all scan output are gitignored.

### Results people can trust
- **Deterministic.** The same snapshot gives byte-identical reports. Sort by stable IDs and keep timestamps out of compared content.
- **Over-estimate when unsure.** If a step can't be resolved, assume the worst and say why in the report: a user-mode step reaches what the running user can, a system-mode step is unbounded. Never report "no findings" as "safe".
- **Every edge has a confidence label** (`declared`, `inferred`, `ai-resolved`, `unbounded`), **every finding has evidence** (the full path, each step's mode, file and line), and **coverage is always shown**.
- **Fail loudly.** A failing stage fails the scan with a clear error; a partial report is never written.
- **AI never shrinks the blast radius on its own.** The optional AI resolver's answers replace `unbounded` only after deterministic checks pass.
- **Salesforce behaviour needs a source.** Record each behaviour the tool relies on in [docs/SOURCES.md](docs/SOURCES.md): the claim, the official URL, the API version and the date checked, or the org experiment or test that shows it. Prefer the official reference for the org's API version, then release notes, Salesforce Architects, official blogs; community posts are leads only.

### Small and plain
- Python 3.11+, typed (`mypy --strict`), one module per rule, no rules engine, no database or server. Functions stay at cyclomatic complexity 10 or below.
- Each new dependency or pattern gets a record in [docs/DECISIONS.md](docs/DECISIONS.md) naming the problem it solves today.
- Rules are grounded in published Salesforce guidance and documented in [docs/RULES.md](docs/RULES.md). In the sample org, the safe parts follow recommended patterns and each deliberately vulnerable part is marked `INTENTIONALLY VULNERABLE: <rule>`.
- "Agentforce" and "Salesforce" are used descriptively only. Docs never claim "compliant" or "certified"; they say "checked with" or "mapped to", with links.

## Changing output

- **Findings:** the sample's answer key, `samples/vulnerable-org/expected-findings.json`, must match exactly. Change it only together with the rule change that justifies it.
- **Report JSON:** `tests/golden/sample-report.json` is compared byte for byte. After a deliberate change, run `uv run pytest --update-golden` and review the diff like code.
- **HTML report:** rebuild the showcase with `uv run python scripts/build_showcase.py` (needs Chrome) and commit `docs/assets/showcase/`.
- **Schema:** any change to the report shape bumps `schemaVersion` and gets a CHANGELOG entry.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `test:`, `build:`, `ci:`, `chore:`) and add a line to [CHANGELOG.md](CHANGELOG.md) for user-visible changes.
