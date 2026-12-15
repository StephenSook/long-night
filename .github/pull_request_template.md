## What changes and why

<!-- One logical change. Say why, not only what. -->

## Checks run locally, each on its own exit code

- [ ] `python3 tools/check_repo.py`
- [ ] `python3 tools/check_banned_api.py`
- [ ] `python3 -m unittest discover -s tests/host -v`
- [ ] `python3 tools/numbers.py --check` and `--headlines`
- [ ] If `web/site/` changed: `npm run lint`, `npm run test` and `npm run build`

## If this touches a result or a claim

- [ ] `tools/verify_evidence.py` recomputes every number from a committed log.
- [ ] Planted defects are labelled planted.
- [ ] No surface claims something the code does not do.
