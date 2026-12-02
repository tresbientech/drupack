# drupal.org has the code, GitHub builds it, and the demo has its own repository

## Context

Drupack's code needs one place for merge requests to land. Its executables need runners for Linux, macOS and Windows, which drupal.org does not offer. Drupacked Demo is a Packaged site with its own release rhythm, and it must not move the engine's version.

## Decision

### drupal.org

- `project/drupack` on drupal.org is canonical. `main` and the version tags live there, and drupal.org rejects a force push to `main`.
- A maintainer squash-merges a merge request on drupal.org.
- drupal.org's runners run the Go and Python unit tests in the pipeline of a merge request. A daily pipeline schedule starts `upstream.yml` and `release-node.yml` on GitHub. They build nothing.
- The issue queue has open questions, follow-ups, plans and specs. A decided question lands as an ADR.

### GitHub

- `tresbientech/drupack` is a copy that builds, tests and publishes the release files. It takes no issues and no pull requests.
- A drupal.org webhook on push and tag events calls `repository_dispatch`. `sync.yml` clones drupal.org and pushes `main` and the tags to GitHub. It never forces and never prunes.
- Every push to GitHub uses a deploy key for SSH. A push made with a job's own token starts no workflow.
- `upstream.yml` pushes the tag, then `main` with the bump, to drupal.org with an access token for the project, then to GitHub.
- A version tag starts `publish.yml`. It verifies the release files built and tested by a candidate run of `release.yml`, and publishes them as a GitHub Release.
- A manual dispatch builds every platform. A push to `main` builds Linux amd64 alone, when it touched a path that an executable contains.

### Drupacked Demo

- `tresbientech/drupacked-demo` is a Site repository. Its workflow calls `build.yml` at a Drupack tag.
- The demo has its own version, `YYYY.MM.N`: the year, the month, and a counter that restarts at 1 each month.
- The demo's daily run bumps its Composer pins, its Node pin and the Drupack tag that it uses. After any move, the run tags the demo.

### The demo and this repository

These rules cover the daily run, the release graph and the demo scripts.

- The daily run in this repository moves the runtime's pins on the highest tag, and moves no site package. It releases a bump that crosses a security fix, and any other bump on the maintainer's approval. A `version` dispatch releases `main`.
- A Drupack release publishes no demo file. It publishes its macOS and Windows runtimes, which `build.yml` packs in native jobs.
- No release depends on the demo. `release.yml` and `build/test/qa.sh` build and test `tests/fixture-site`, a small site. Its Composer lock is moved by hand.
- `.github/workflows/site-build.yml` builds the demo's latest release through `build.yml`, with every case, on Linux amd64. A release candidate dispatches it at its own branch. Each successful push or weekly run on `main` starts it too. It runs when ghcr has the job image of that commit. The run fails on a registry answer other than found or missing. No release waits for it.
- `drupack.tresbien.tech/demo.sh` and `/demo.ps1` redirect to the install scripts of the demo's latest release.

## Reason

drupal.org has the project page, the issue queue and the Packagist release of `drupal/drupack`, so a merge there is the real merge. GitHub has the macOS and Windows runners and the immutable Releases. A webhook starts the copy on each push. A poll would list the refs of drupal.org 288 times a day. GitHub's cron starts late under load, so drupal.org's pipeline schedule is the clock.

A release builds the fixture site instead of the demo. The demo has Drupal CMS, Canvas and patches, which can break with no Drupack change. A demo break once delayed a release for a night, although no release file contains a demo byte. The release tests the fixture with every engine case that the demo ran. A defect that occurs only in a large site appears in the demo's report before approval, on Linux amd64 alone.

The demo has its own repository because on one tag line every demo bump is a Drupack release. Each such tag causes a `self-update` prompt for every engine user and needs a release node on drupal.org. With two lines, a demo reader sees no engine prompt, and an engine user sees no demo bump.
