# CLAUDE.md

Home Assistant custom integration (HACS) `skylight_calendar`: exposes Skylight grocery/to-do lists as `todo` entities, built on the `pyskylight` library.

## Commits

Commit as `bmmiller <bmmiller@gmail.com>` (set with `git config user.name` / `user.email` in this repo).

## Privacy

This repository is public. Never add real household names, frame/list/item IDs, family member names or email addresses to code, tests, docs or commit messages; use placeholders such as "Home" and `1234567`.

## Commands

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```
