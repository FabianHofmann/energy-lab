# AGENTS.md

This workspace runs experiments that change several packages at once. It
holds no package code. The code lives in `repos/`, one git submodule per
upstream repository, and every change lands upstream as ordinary pull
requests.

## The stack

| Package      | Path               | What it is                                   | Imports              |
| ------------ | ------------------ | -------------------------------------------- | -------------------- |
| `mathspec`   | `repos/mathspec`   | An optimisation model's spec as YAML         | nothing of the stack |
| `linopy`     | `repos/linopy`     | Linear optimisation on labelled arrays       | `mathspec`           |
| `datarecord` | `repos/datarecord` | Dimensioned attribute data with a schema     | `mathspec`, `pypsa`  |
| `pypsa`      | `repos/PyPSA`      | Power system modelling, built on linopy      | `linopy`             |

Where the packages touch:

- `linopy` → `mathspec`: `linopy/spec/` builds a linopy model from a spec.
- `pypsa` → `linopy`: `pypsa/optimization/` and `pypsa/_linopy_compat.py`.
- `datarecord` → `mathspec`: `datarecord/schema/` takes its dtypes from mathspec.
- `datarecord` → `pypsa`: `datarecord/tools/pypsa.py`, behind the `pypsa` extra.

A change lands in this order: `mathspec` first, then `linopy` and
`datarecord`, then `pypsa`. A package can only use what a merged change
below it provides.

## Rules

- **Each repository's own rules apply inside it.** Before you change, commit
  or open a PR in `repos/<name>`, read its `AGENTS.md` (`PyPSA` has none:
  read its `CONTRIBUTING.md` and `.github/pull_request_template.md`). Where
  those rules differ from this file, they win inside that repository.
- **The workspace environment is for runs across packages.** `uv sync` at the
  root installs all four packages as editable installs from `repos/`, so each
  one sees the others at their checked-out commits. Run cross-package tests
  from the root: `uv run pytest repos/linopy/test/...`. A repository's own
  gates (lint, docs, full suite) run in that repository's own environment.
- **The `spec` extras of `pypsa` and `linopy` are not installed.** They pin
  `mathspec` to a git commit, and that clashes with the editable install.
  The root `pyproject.toml` lists their other dependencies directly.
- **Decisions are made upstream.** An experiment ends in a proposal: an
  upstream issue, a DEP in `datarecord`, or PRs. The argument goes there,
  not only into this workspace.

## Agents and context

The main thread holds decisions and results, not source code.

- Reading code to answer a question goes to an Explore agent. Ask the question; it
  returns the answer with `file:line` references, at most about 30 lines.
- Each step of an experiment that writes code or runs things goes to its own agent:
  the merge, the suite comparison, the baseline, the direct path, the sweeps. Give it
  the goal, the branch and what is already known. It returns a table and the
  commits it made.
- Steps that do not depend on each other run in parallel.
- Never print a file of more than 100 lines, or a diff of more than 50, in the main
  thread. Grep for what you need. Long runs write to a log, and you read only the
  summary lines.

## Experiments

An experiment answers one question across packages. The question is an
issue in this repository. The experiment's name is a short slug, such as
`spec-to-pypsa`.

| Thing                         | Where                                           |
| ----------------------------- | ----------------------------------------------- |
| The question                  | an issue in this repository                     |
| The combination of commits    | workspace branch `exp/<slug>`                   |
| The code in each package      | branch `exp/<slug>` in each repository it uses |
| The result and follow-ups     | `experiments/<slug>.md`, on `main` once answered |
| The list of all experiments   | `experiments/README.md` on `main`               |

Before you start one, read the reports in `experiments/` and the issues
labelled with the packages it touches.

Start one:

```bash
git switch -c exp/<slug>
cd repos/<name> && git switch -c exp/<slug> && cd -   # for each repository it touches
git config -f .gitmodules submodule.<name>.branch exp/<slug>
cp experiments/_template.md experiments/<slug>.md
```

Name the issue in the record, then add a row to `experiments/README.md` on
`main`.

While you work, commit inside the repository first, push its branch, then
commit the new submodule pointer in the workspace. A workspace commit then
names one exact combination of upstream commits, which anyone can check out
with `git switch exp/<slug> && git submodule update`.

Show what is checked out where:

```bash
git submodule foreach --quiet 'echo "$name: $(git branch --show-current) $(git rev-parse --short HEAD)"'
```

End one: fill in the result and the follow-ups in `experiments/<slug>.md`,
and set its status in `experiments/README.md`. The follow-ups list the
upstream PRs in landing order, with the pins each one must bump, and the new
issues the experiment opened. The issue closes when its follow-ups are done.

Then move the report to `main`, in a PR that changes only the report and its
row. The copy on `main` is final; `exp/<slug>` keeps the submodule pointers
and any scripts, so the runs stay reproducible.

```bash
git switch -c <branch> origin/main
git checkout origin/exp/<slug> -- experiments/<slug>.md
```
