# Contributing to Drupack

The canonical repository is the drupal.org project [`drupack`](https://git.drupalcode.org/project/drupack). GitHub has a copy that builds and publishes the executables, and takes no pull requests. A `gh` command in a drupal.org checkout needs `-R tresbientech/drupack`, since the checkout has no GitHub remote.

Read before a change:

- `CONTEXT.md` for the vocabulary
- `docs/cli.md` for the commands and the surface that stays stable across 1.x releases
- `docs/adr/` for the decisions behind the current shape

## Issues and merge requests

- A subject of work starts with an issue in the [issue queue on drupal.org](https://git.drupalcode.org/project/drupack/-/work_items). Search the queue before a new one.
- A comment `/do:fork` on the issue creates its fork, `issue/drupack-<issue number>`. A personal fork is never used.
- The branch is named `<issue number>-<slug>`, is pushed to that fork, and has one commit.
- That commit's subject uses Drupal core's format, `fix: #3636009 Refuse the options drush cannot use`. The type is `fix`, `feat`, `task`, `refactor`, `perf`, `test`, `docs`, `ci` or `chore`.
- The merge request's title is the commit subject. A maintainer merges it on drupal.org by fast-forward, and closes the issue.
- A commit that belongs to no issue has a plain imperative subject.
- A commit message, or a document outside `docs/adr/`, states a decision in its own words and cites no ADR number.

## Build

Build on Linux `amd64` or `arm64` with Docker and BuildKit, Go, `php`, `python3` and `zstd`. Build the two builder images first. Each compiles PHP from source and takes over an hour. Docker stores them, so later builds reuse them. An image contains the library files that `runtime/builder/library-versions.txt` records. A pin move or a change to that file gives the image a new tag, so build it again. The build downloads the recorded files from the source archive that `runtime/builder/builder-inputs.sh` pins, so a newer library release upstream changes nothing.

```sh
bash runtime/builder/build-builder.sh musl "drupack-builder-musl:$(bash runtime/builder/builder-tag.sh musl)"
bash runtime/builder/build-builder.sh gnu "drupack-builder-gnu:$(bash runtime/builder/builder-tag.sh gnu)"
bash build/test/qa.sh
```

`build/test/qa.sh` builds the `job` image, builds the fixture site in `tests/fixture-site` and the engine executable inside it, and runs the tests. `drupack-build -help` prints the options of a hand build. The macOS and Windows builds run on their own hosts; `.github/workflows/release.yml` and `.github/actions/runtime-macos/action.yml` contain their commands and tools.

## Tests

A conformance case asserts what only a live run shows: an HTTP answer, a served certificate, a process, a database or an OS. A choice that a pure function makes, such as a refusal message or a start plan, gets a unit test instead.

Every Python script in `build/`, `runtime/` and `tests/` imports the standard library alone. A merge request runs ruff's security rules on them, and `ruff.toml` lists each accepted hit with its reason.

```sh
bash build/test/go-tests.sh
bash build/test/unit-tests.sh
ruff check .
DRUPACK_TEST_ENGINE=dist/engine/drupack-linux-amd64 python3 tests/conformance dist/fixture-linux-amd64 test-results/conformance --site-tests tests/fixture-site/tests
```

## Development loop

`build/dev/dev-server.sh` starts the built fixture site and lays `application/` over it on each start, so a PHP change applies without a build. A change under `launcher/` needs a build.

```sh
bash build/dev/dev-server.sh ./dev-data 7225
```

## Releases

Never push a version tag. To release `main`, dispatch `.github/workflows/upstream.yml` on GitHub with `version`, such as `1.0.1`, and approve its `approve` job once the candidate passes. The daily run releases the newest pins. It releases them alone when they cross a security fix and the last release is a week old. Otherwise it waits until you approve its `approve` job. To build a bump again once its candidate run has ended, dispatch with `force`. Its candidate run is the release QA, so no local `build/test/qa.sh` run comes before it.

The run's `node` job posts the release form on drupal.org as `nod_bot`. The `DRUPAL_ORG_SESSION` secret contains that session, which lasts about four weeks. `.github/workflows/release-node.yml` fails each morning once it expires. To renew it:

1. Log in on `classic.drupal.org` as `nod_bot` and open the [release form](https://classic.drupal.org/node/add/project-release/3624016).
2. In the developer tools' Network tab, copy the whole `Cookie` header of that request.
3. Store it with `gh secret set DRUPAL_ORG_SESSION --repo tresbientech/drupack`, which prompts for the value.
4. Close the window without logging out, since a logout ends the session.

When the `node` job fails, create the release by hand from the `notes` job's summary.
