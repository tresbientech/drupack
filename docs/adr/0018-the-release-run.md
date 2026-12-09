# A daily run releases a green bump, alone when it crosses a security fix and otherwise on the maintainer's approval, and the run posts the drupal.org release form

## Context

Drupack pins PHP, FrankenPHP, Go and its modules, Composer and the CA bundle. static-php-cli links about 40 C libraries into every platform's file, each at its newest release. A new upstream version reaches readers when the daily run releases it. A release builds five platforms and tests each one, so the graph must build each thing once. drupal.org has no API that creates a release node, and Packagist takes each `drupal/drupack` version from one.

## Decision

### The plan

- `build/release/release-plan.py` computes the release plan. It returns the version, the candidate run and the image tags. It also returns the unit rows, the runtime rows, the engine rows, the site's platforms and the test rows.
- `fetch` is the one port to GitHub. A failed call stops the gate.
- A main push first looks for a successful candidate run at its commit. With one, it builds nothing.
- Dispatches and the weekly run cover every platform, and a dispatch can select one. Another main push covers Linux amd64 when it touched a path that an executable contains.
- `release-plan.py candidate` prints the run that `publish.yml` reads: the run that is named for the version at the commit, with a live `release` artifact.

### The graph

- A builder image has a tag that is a digest of its inputs. A runtime leg for Linux pulls that tag, and a miss builds the image in the job. A fork builds and skips the push. The image has the toolchain and the compiled PHP that `embed.sh` links. It is 1.2 GB (glibc) or 1.5 GB (musl) compressed, with a 0.4 GB or 0.6 GB compile layer.
- Every platform passes the same stages: `unit`, then `runtime`, then `image`, then `engine`, `site` and `variant`, then `test`. A job needs only the jobs that it reads output from.
- `unit` runs the unit tests in Go on each system, in every run that builds. A main push that builds Linux amd64 alone still tests macOS and Windows. The Linux row also lints, runs the unit tests in Python and, on the weekly run and an all-platform dispatch, `govulncheck`.

These rules cover the `runtime`, `image` and `engine` stages:

- `runtime` is one matrix: one leg per Linux architecture and libc, one for macOS arm64 and one for Windows amd64. No compile starts after a red unit test. The steps of each system are in a composite action, `runtime-linux`, `runtime-macos` or `runtime-windows`.
- A leg uploads `runtime-TARGET`, and a leg for glibc on Linux adds `-glibc` to the name. Its component report runs the runtime's version and PHP.
- `image` builds the job image from the Linux runtimes, pushes it and exports the engine payload. It runs no site code. A failed leg on any system stops it, with QA and the demo.
- A job records a sha256 digest of each upload that a release file is made from, as a job output. These jobs are `image` for the engine payload, each `runtime` and `engine` leg, and `sbom`. `engine`, `sbom` and `bundle` check each such download against its record.
- `engine` packs `drupack` for each target on that target's runner and runs `--version` on each file.

These rules cover the `site`, `variant` and `test` stages:

- `site` calls `build.yml` on `tests/fixture-site` with `run-runtimes`. Each file runs the start cases.
- The `site` call runs the `build`, `native` and `windows-arm` jobs that a site repository runs, from a branch. It skips what a caller that is pinned to a tag adds: the tag check, the runtime download from a release, and `publish`.
- `variant` exports the variant fixture's payload in the job image. Its macOS and Windows test rows pack it and run its cases.
- `test` runs one `DRUPACK_SHARD` share or the start cases per row, on the files that `site` and `engine` uploaded. It starts only when `engine` and `site` succeeded.
- release.yml runs the `full` suite each Monday on `main`, with QA, under a `dev-` version. The weekly run publishes nothing.

These rules cover the release files and the SBOM:

- A candidate with a version and every platform ends with `sbom` and `bundle`. `sbom` scans the executables and the macOS and Windows runtimes with syft, in a job that can attest nothing.
- `bundle` needs `test`, `qa` and `sbom`. It writes the release files and the SBOM, and archives them as `release.tar`. It attests each file and the archive, then uploads the archive as `release`. No other job of `release.yml` can attest.
- A Linux or macOS runtime's SBOM report adds the libraries that its link step lists, from their records in pkg-config. Each project gets one component. PHP's own report takes precedence where both list a library. A Windows report adds the releases of the source libraries from the download record of static-php-cli, which the compile saved. It keeps the packages that `build-manifest.json` of static-php-cli lists, because the source archive also has the sources of other platforms.
- The SBOM merge drops a scanned component that shares a name and version with a listed one, unless both have a `purl` and the two differ.

This rule covers the push of the builder images:

- image pushes the builder images for Linux that every runtime leg built, on amd64, with one lane per architecture in parallel. After `docker load`, docker uploads a layer before it detects that ghcr already has it. So the second image of a lane reuses the base layers of its first image. `builder-tag.sh` takes each image's machine type as an argument. QA pulls them, so it needs image.

### The upstream run

- `.github/workflows/upstream.yml` runs on GitHub, and the pipeline schedule of drupal.org dispatches it daily with no input. That run builds and tests the bump, and a green bump goes on to release.
- A dispatch with `version` releases `main` under that version with no bump.
- `build/release/upstream.py` moves each pin to its newest version inside its line.
- A newer Composer release is written only after its `composer.phar.sig` verifies against a key that is kept in the repository.
- A newer curl extract replaces `runtime/cacert.pem` once it matches curl's published SHA-256.
- A newer major of a pin is never written. A library takes the release that matches the pattern of static-php-cli itself, and a newer major can be that release.
- A candidate starts when something that the executables contain moves: PHP, Composer, FrankenPHP, Go, the CA bundle, SQLite, a library, libaom's tag or oxipng. The run stops when none moves.

These rules cover the record of library sources:

- `runtime/builder/library-versions.txt` has one `NAME RELEASE FILE SHA256` line for each source that static-php-cli downloads for the builds. The probe resolves the set from `php-embed` and the two extension lists, for the musl target on Linux, and hashes each file.
- A source at a fixed URL, such as bzip2, has `-` as its release in the file. A source at a branch head gets an empty `custom-local` folder in the probe and stays out of the file. `runtime/builder/branch-pins.txt` has its commit. The probe stops on any other `git` download.
- The run moves libaom's line of `branch-pins.txt` to the newest `vX.Y.Z` tag that gitiles lists, with the commit of that tag. A newer major counts, as for any library. Gitiles' answer is remote input, and the run checks the tag and the commit before it writes.

These rules cover the `libraries` job and its record:

- static-php-cli runs in the `libraries` job, which has no secret and whose token reads public content. The job first picks the PHP, FrankenPHP with static-php-cli, and SQLite pins in its own checkout. It then downloads on them with `--source-only --no-alt`, so that the record has the candidate's sources from their primary URLs.
- The upstream job picks the same pins again, and stops unless they equal the pins on which the probe downloaded. A release that is published between the two jobs ends that night's run. The job takes the answers as data and checks each name, release, file and hash.
- The file contains what the run downloaded. GitHub can serve a generated archive with new bytes under the same release. The next run then records the new hash, and its `bumped` row lists both hash prefixes. A candidate's compile stops on a source that the file lacks or whose bytes differ.
- The `libraries` job also packs the downloaded files and their cache into the source archive, a tar file with fixed names, times and owners. Equal sources give equal bytes, so a run that starts again names the same candidate. The job keeps the archive as an artifact of the run.
- When a record moves, the bump pins the archive's SHA-256 in `builder-inputs.sh`. Before it pushes the candidate branch, the upstream job uploads the archive to the release `sources` of `tresbientech/drupack-deps`. It checks the SHA-256 first, and uses the secret `DRUPACK_DEPS_TOKEN`, which writes to that repository alone. The candidate's builders then restore the archive.

These rules cover the other pins and the candidate:

- `runtime/builder/spc-sqlite.patch` has the release of SQLite as a URL. The run rewrites it from sqlite.org's product list, inside the 3 line.
- A moved `watcher` line writes the same release into the Windows build, which downloads its own copy.
- The ICU archive that the Windows build links has no release to record. Its SHA-256 pin in `build.ps1` moves by hand.
- `golangci-lint`, `govulncheck` and the Go modules of the launcher move only in a run that releases. The modules stay inside their majors, and a module that needs a newer Go waits.
- The candidate of a bump is the bump on the highest tag, which must match drupal.org's tag. It is on a GitHub-only branch, named by the SHA-256 of the tag's commit and the bump's diff. The tag's own scripts run the probe and the bump, and the tag's `release.yml` and `publish.yml` build and publish it.
- A hand version builds on `main` HEAD, which must match drupal.org's `main`, and uses the version as the name of its branch.
- A bump is skipped when its candidate already finished: it released, waits for approval, failed or was rejected. A dispatch that sets `force` builds it again. A named version always builds.
- While a bump waits for approval, a later run of the same pins takes its green candidate to `check` again. It releases that candidate when `check` prints `auto=true`, and otherwise ends with the first run still waiting. A security fix that arrived before the seven days were up thus releases once they end.

### The candidate and the tag

- The `upstream` job dispatches `release.yml` on every platform with `version`. The run is named `Release candidate VERSION`.
- A bump that moves PHP, Composer, FrankenPHP, Go or the CA bundle runs the `full` suite. Every platform runs every case. A bump that moves SQLite, libraries, libaom or oxipng alone runs `gate`, as a named version does. The docs pin, which every candidate moves, changes no suite. Under `gate`, Linux amd64, macOS arm64 and Windows amd64 run every case. Linux arm64 and Windows arm64 run the start cases.
- The builds of the QA fixture and the host run the start cases. The test rows for Linux run the same file in full.
- A release's `site` job calls `build.yml` on the fixture. A candidate's `demo` job dispatches `site-build.yml` at the candidate's branch. That run builds the latest release of the Drupacked Demo on the `dev-COMMIT` image of the candidate. Nothing waits for that run.

These rules cover the wait, the approval and the push:

- `build/release/wait-for-run.sh` finds the run by the candidate's commit and polls it. It prints each failed job and, once the run completes, reruns the failed jobs once.
- The candidate's `qa` jobs are the release's QA. No local run precedes a release.
- On green, the `check` job runs `release-node.py gate` on the candidate of a bump. The job has no secret, because it reads the answers of php.net and OSV.dev.
- A bump that crosses a security fix skips `approve` once the GitHub release of the highest tag is seven days old. Any other green candidate waits in the `approve` job for the maintainer's approval in the `release` environment. A bump also waits there when its `check` job failed.
- The `release` job first fetches drupal.org's tags and `main`. It stops when the version no longer sorts above every tag, or when a hand version's `main` moved since its candidate. An approval that comes after another release thus publishes nothing.
- The `release` job then pushes the next tag to drupal.org, then to GitHub. It cherry-picks the candidate onto drupal.org's `main` and pushes it there, then to GitHub. While `main` sits at the tag's parent, the cherry-pick is a fast-forward. `sync.yml` copies a ref that GitHub refused.
- A conflict leaves `main` as it was. The `main` job then turns the run red after `node`, with the commit to apply by hand. Until then `main` lacks those pins, and the next bump and any hand version do not contain them.
- The `upstream` job builds one candidate at a time, in the concurrency group `upstream`. A run that waits at `approve` has left the group, so it blocks no later run. Pending jobs wait in order, up to 100.
- Once the candidate of a bump is green, its run cancels every run named `Upstream bump` that waits for approval. A waiting bump has older pins, because `decide` skips a set of pins once its candidate has ended. A failed cancel blocks no release.
- A release cancels every run named `Upstream bump` that still waits for approval, because the release took its version. The cancelled runs delete their branches.
- A `cleanup` job deletes the candidate branch for any result: a red candidate, a rejection or a release. The push of a candidate branch overwrites a branch that a cancelled run left.

These rules cover the `main` run and the tag run:

- The gate of the `main` run looks for a candidate run at the same commit. When one exists, every build job skips. A cherry-picked bump has a commit of its own, so its `main` run builds Linux amd64.
- The tag starts `publish.yml`, which builds nothing. It finds the candidate run that is named for the tag's version, at the tag's commit, and downloads `release`. A tag with no such run fails.
- `publish.yml` runs `gh attestation verify` on the archive, against `release.yml` and the commit. It checks the version and the commit in `release.json`. Then it tags the job image with the version and creates the GitHub Release.
- A dispatch of `publish.yml` with a version verifies the candidate's files at the dispatched commit and publishes nothing.
- The archives of builder images last one day, and only their own run reads them.
- A `tag` job waits for the tag's `publish.yml` run with the same script. No person pushes a version tag; the maintainer approves the push.

### The drupal.org release form

- The `notes` job writes the release notes with `drupalorg-cli`, pinned by version and SHA-256, from the commits that refer to an issue. Bug becomes "Bug fixes" and Feature becomes "New features". The script never ticks "Security update".
- The notes of a bump release open with an "Upgraded packages" list. It has every `bumped` row of the summary in the body of the tag commit, as name, old value and new value. The node on drupal.org and the GitHub Release both contain it. `upstream.py` has the one reader of that table.

These rules cover the security fixes in the notes:

- A "Security fixes" list follows it in both. A PHP move lists each release that it crosses and that php.net tags `security`, linked to PHP's ChangeLog.
- Every other move lists the OSV.dev advisories that match its old value and not its new one. An advisory is left out when the new value still matches one of its aliases. Each appears once, under its CVE when it has one, linked to its OSV.dev record.
- `build/release/osv-packages.txt` lists the OSV.dev package for each summary row, or `none`. A row for a Go module of the launcher is its own Go package. A unit test fails on a row that the file lacks.

These rules cover the advisory sources:

- OSV.dev reads a git tag only once it has indexed it. It has no tag records for libwebp, libaom, libavif, libsodium, libyaml, APCu, gettext or libiconv. Their moves list nothing.
- A source that fails or returns a malformed answer produces the line "Security fixes unchecked: SOURCE did not answer", and the release goes on. The notes never contain a statement that a release has no fixes.

These rules cover the `node` job:

- The `node` job posts the form as `nod_bot` with `build/release/release-node.py`, once the tag run has published.
- `DRUPAL_ORG_SESSION` contains the `Cookie` header of a browser that is logged in as `nod_bot`. The cookie goes to `www.drupal.org` only. A redirect that leaves that site stops the script.
- The `node` job runs this repository's code alone. The `notes` job runs `drupalorg-cli` and has no secret.
- `release-node.yml` goes red while Packagist lists no release for the highest tag, and when the session fails to open the form. A session lasts about four weeks.

## Reason

A builder image tagged by its inputs removes the objection that one image cannot serve several extension sets: another list is another tag. With testing in shares, the elapsed time stays near the time of the longest share.

A job that waits only for what it reads shows each failure in the stage where it happens. A unit test fails within four minutes, before any compile. A compile fails in its runtime leg, a pack in `engine` or `site`. The release calls `build.yml` on its own runtimes, so every candidate runs the build and test jobs of the workflow that site repositories call.

macOS builds for Apple silicon alone. FrankenPHP publishes no macOS x86_64 build since 1.13.6. Intel Macs are the least used target, and GitHub retires its last runner image for Intel in 2027.

A bump of PHP or FrankenPHP changes every platform's file, so it tests every platform before its tag. A named version changes Drupack's own code, which the three full platforms run on each system. A library release changes every platform's file, and October 20 to November 20, 2026 had ten of them. Its bump runs `gate` too, which runs every case once on each system. Windows arm64 runs the amd64 file under emulation, and Linux arm64 runs the code that Linux amd64 tests. The weekly run shows a defect on Linux arm64 and Windows arm64 within seven days.

A script plans the run so that a unit test checks the plan. A plan written in workflow expressions shows its mistakes in a finished run alone. A failed lookup that read as no candidate would rebuild what a candidate already built.

The engine ships the pinned `composer.phar`. Its bump checks the SHA-384 signature that `composer self-update` checks, against a key that is stored in the repository. So a download server that was tampered with cannot pass.

A release delivers a new executable to readers, so a tool that no executable contains starts no candidate. Go modules publish more often than a run on every platform is worth, so they join a bump that already pays for one.

A library fix once waited for the next PHP or FrankenPHP bump: six releases shipped libpq 18.6 after 18.7 existed. static-php-cli already resolves each library's newest release for the build, so the run queries it and has no list of its own. The run hashes each file that it downloads. So a build can fail on a file that differs from the file that the run recorded.

Third-party code runs in the libraries job alone, which holds no secret. In its own job, a wrong answer can start a candidate and nothing else. The upstream job runs `go get` and `go mod tidy`, which run no module code. It commits its working tree and pushes the candidate branch with the deploy key of the mirror. GitHub refuses a job token's push of a branch whose workflow files differ from main's. A candidate on the last tag differs whenever main changed a workflow since that tag, or the bump moved a pin in `release.yml`. The release job has the deploy key and the drupal.org token.

A tag publishes from a workflow of its own, so each graph shows one concern. A candidate shows no skipped publish job, and a tag no skipped build. The run that builds the files attests them, and the tag run verifies before it writes, so a release ships the files that were tested.

The upstream run is on GitHub, where the builds run. A red platform never ships, since the candidate is tested before the tag moves, and the tag run publishes the candidate's files. The owner reads the bump summary at the approval, before a routine release, because a bad upstream release reaches every executable and self-update within a day. A security fix skips that reading. Its candidate passed every test, and a known flaw left in every engine costs more than a review. The seven days count from the last GitHub release, because a tag's commit predates the wait for approval.

A bump builds on the last tag, so a bump release contains pin moves and nothing that `main` merged since. A patch release must add nothing to the stable surface, and every bump release is a patch release. Features and fixes reach readers through a hand version from `main`.

From November 1 to 22, 2026, the daily release produced 19 tags in 16 days. A red bump blocked the line until a same-day fix. A red bump now tags nothing, so it blocks nothing, and a release with no approval comes at most once in seven days. On December 2, 2026, a green OpenSSL bump with 13 listed CVEs waited for a dispatch and a second build of the same candidate.

drupal.org staff accept a plain HTTP post with an honest user agent for limited use. They advise against a browser driver. A maintainer's own cookie would act as a person on all of drupal.org. A release cannot be deleted, so the post follows a green tag run and is sent once.
