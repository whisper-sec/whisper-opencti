# Contributing

## Set up

Python 3.11 or 3.12, and Docker for the local OpenCTI stack.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r tests/test-requirements.txt -r requirements-dev.txt
bash .githooks/install-hooks.sh
make lint && make test
```

[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) covers the local stack and
[docs/TESTING.md](docs/TESTING.md) the tests.

## Send a change

1. Branch from `develop` and open the pull request against `develop`.
2. Title it `type(scope): summary (#issue)`, for example
   `fix(notes): leave out an unknown threat level (#111)`. Types: `feat`,
   `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`,
   `revert`.
3. Add or update a test for every behaviour you change.
4. Never commit an API key, an OpenCTI token or a customer's indicators. Use
   the reserved documentation ranges (`192.0.2.0/24`, `example.com`) in tests.

## Release

Merging a pull request into `main` publishes a release. The label on that pull
request decides the version:

| Label | Result |
| --- | --- |
| `release:major` | `v1.4.2` becomes `v2.0.0` |
| `release:minor` | `v1.4.2` becomes `v1.5.0` |
| `release:patch`, or no label | `v1.4.2` becomes `v1.4.3` |
| `release:skip` | nothing is tagged or published |

The tag, the signed image and the GitHub release follow on their own. For a
release candidate, push a tag such as `v1.5.0-rc1` by hand. Details:
[docs/ci-cd-guide.md](docs/ci-cd-guide.md#release-process).
