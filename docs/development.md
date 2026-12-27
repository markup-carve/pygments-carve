# Development

Install with `pip install -e '.[test]'` and run `pytest`. The 0.2 scope inventory lives in `tests/test_carve_inventory.py`.

For the full 0.2 corpus sweep, run `git submodule update --init` for the shared grammar cases, then clone `markup-carve/carve` into `spec-02` (or set `CARVE_SPEC_02` to that checkout). CI checks out the specification tag pinned in `.github/workflows/ci.yml` and fetches it automatically. Check out that tag to get the results CI gets. The `main` branch works too, but it can hold cases for rules this release does not cover yet.
