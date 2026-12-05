# One extension list drives every builder, and a release contains its trust store

## Context

Three builders compile PHP: Linux, macOS and Windows. Each must ship the extensions that Drupal needs and no others. A static PHP build has no CA bundle from the system, so a release must contain its own.

## Decision

### The allowlist

- `runtime/extensions/php-extensions.txt` lists every shipped extension, one per line, with a trailing comment that lists what needs it.
- The three builders, `check-extensions.py` and the conformance suite read that file. None repeats a literal list.
- `check-extensions.py` reads the `ext-*` requirements of a site's lock, from its packages and its platform block. It fails the build when the lock declares a name that the file does not list.
- The conformance suite asserts that a binary loads exactly the names that the file lists, plus the extensions that PHP always compiles.
- `tests/conformance/harness.py` contains the facts that differ by platform.
- `build.ps1` hands static-php-cli the list without `pcntl`, `posix` and `password-argon2`, which it does not build on Windows. It runs no load check.
- On Windows the release job's conformance run fails the build for a name that the runtime does not load. The `bundle` job needs that job.
- A Drupal update that declares a new extension stops the build until someone adds a line.

### The Linux and macOS builders

- `runtime/builder/builder-inputs.sh` pins the FrankenPHP commit, the PHP version and a commit of static-php-cli v3. `build/release/upstream.py` moves all three.
- `runtime/builder/fetch-spc.sh` checks out that commit, verifies its hash and applies three patches. static-php-cli uses SQLite 3.45.2 and passes flags that newer releases reject. `spc-sqlite.patch` sets a current release, which the upstream run moves.
- static-php-cli is third-party code. Every builder installs its Composer packages with `--no-scripts --no-plugins`, and it runs in no job that has a secret or pushes.
- `spc-icu.patch` sets the name of the file that ICU publishes its source under since ICU 78. static-php-cli looks for the older name, which ends at 77.1. The patch also sets the address of the ICU archive for Windows.
- `spc-libjpeg.patch` builds the tools of libjpeg-turbo, which the Unix recipe of static-php-cli turns off. The Windows recipe builds them by default.
- static-php-cli compiles every other library from the file that `runtime/builder/library-versions.txt` records, with its release and SHA-256. The upstream run moves the file to each library's newest release.
- static-php-cli downloads the newest release of each library, so the records alone check a build and do not pin it. Each build therefore starts from the source archive: a tar file of the recorded files, with the cache of static-php-cli. The archive is an asset of the release `sources` in `tresbientech/drupack-deps`, named by its SHA-256. `builder-inputs.sh` pins that SHA-256.
- `runtime/builder/fetch-sources.sh` downloads the archive, checks the SHA-256 and unpacks it into the downloads folder. static-php-cli then downloads no recorded source. On Linux, `spc craft` still downloads `php-src` again, by the version of the pin.
- A tag builds as long as its archive exists, so nobody deletes an asset of that release. The archive also has the source of every library that a release links.

These rules cover the downloads and the checks on them:

- Each build unpacks the source archive, then downloads `php-embed`, the extensions and the libraries with `--for-packages` and `--no-alt`, the set that the upstream run records. It runs `runtime/builder/check-downloads.php` after `spc download` and again after the compile, which downloads what its own options miss.
- The checker stops the build on a source with no line in `library-versions.txt`, another file name or other bytes. It skips branch pins, binaries, and the toolchain sources `llvm-compiler-rt` and `re2c`. A site build with its own extensions downloads their sources from upstream, so its checker prints each difference and the build goes on.
- The Linux build removes the `custom-git` list from FrankenPHP's `craft.yml`. That list fetches extensions from git branches for a PHP that the build does not compile.

These rules cover the branch pins and the macOS cache:

- static-php-cli builds pthreads4w, libiconv-win, ext-yaml, libaom and libargon2 from a branch head. `runtime/builder/branch-pins.txt` pins each to a commit. A person moves each pin but libaom's, which the upstream run moves. `fetch-branch-pins.sh` checks out each commit. The build passes each checkout as `custom-local` to the download step of static-php-cli and to its build step, which downloads again.
- `builder-tag.sh` digests the pins, both lists, the build scripts, the three patches, the versions file, the checker and `branch-pins.txt` into a Linux image's tag. The pin checkouts and the source archive enter the compile container alone, so the image has neither.
- The macOS buildroot is cached under a key that hashes these inputs:
  - `build/macos/build.sh` and the pins
  - `fetch-spc.sh` with `fetch-commit.sh`, `branch-pins.txt` with `fetch-branch-pins.sh`, and `fetch-sources.sh`
  - the three patches, the versions file and the checker
  - `extensions-list.sh` and both lists
- A library release therefore builds a new image and a new buildroot.

These rules cover the builder image for Linux:

- The builder image for Linux is the toolchain image of FrankenPHP on the pinned RHEL 8 base, plus one layer. That layer has the paths that `embed.sh` reads from the PHP compile. `build-builder.sh` lists them: PHP's libraries, headers and tools, spc, the Go toolchain and, for musl, zig. Sources, downloads and Go caches stay out. They are over 80 percent of the compile's bytes.
- The build for glibc links against glibc 2.28, the glibc of the RHEL 8 toolchain image. `build/install/install.sh` and self-update take the glibc file on glibc 2.28 or later, and the musl file below it.

### The Windows builder

- `build/windows/build.ps1` runs the same pinned static-php-cli on the runner, at the PHP and FrankenPHP pins of `builder-inputs.sh`. It compiles PHP and its libraries into one static library, and Drupack links FrankenPHP against it.
- static-php-cli compiles no ICU on Windows. It links a prebuilt archive that static-php.dev builds again each week and replaces in place. The build downloads a copy from a release of `tresbientech/drupack-deps` on GitHub, so that the bytes stay the same. `build.ps1` pins the SHA-256 of that copy and checks it before the compile. For a new ICU release, a person adds a release there, then moves the address in `spc-icu.patch` and the pin.
- The link passes the flags that the FrankenPHP link of static-php-cli passes on Windows. `build.ps1` has a copy, which follows static-php-cli when its pin moves. The conformance run on Windows checks it.
- The file watcher is a DLL from its own release, pinned by URL and SHA-256. The other builders compile it.
- PHP links the static C runtime, so `crtenv_windows.go` sets PHP's environment through cgo.

These rules cover the caches of the Windows builder:

- The release job caches the buildroot and the header folders of PHP's source, under a key that hashes every input of the compile. `build.ps1` writes a marker when the compile ends, and the job saves the cache once the marker exists.
- The job also caches the checkouts of `branch-pins.txt`, under a key of the pin list and its two scripts. SourceForge, which serves pthreads4w, has served a web page in place of a download. The job fetches the checkouts only when both caches miss. It saves them before the compile, which builds them in place.
- `.gitattributes` sets shell scripts, patches and `branch-pins.txt` to LF, and `fetch-commit.sh` turns `core.autocrlf` off in each checkout.

### The image tools

Every runtime has a `tools/` directory beside its entry executable, with `oxipng` and `jpegtran`:

- `jpegtran` comes from the build of libjpeg-turbo that GD links, so it needs no pin of its own. Each build copies it from the build root.
- `oxipng` comes from a release asset that `runtime/builder/oxipng.txt` pins with its SHA-256, one per target. A Linux runtime of either C library takes the static musl asset of its architecture.
- The upstream run moves `oxipng.txt` to the newest release in its major, with the digest that GitHub gives each asset.
- `oxipng.exe` imports `vcruntime140.dll`, which a Windows host can lack. `build.ps1` copies it from the Build Tools into `tools/`, and stops on an import of a DLL of the VC runtime that has no copy beside the file that imports it.
- The launcher puts `tools/` on the `PATH` of every child, after the application's `bin/` and Bundled Node, and before the host's `PATH`.

### Trust store and php.ini

- `runtime/cacert.pem` ships beside the runtime. It is curl's published bundle, and the upstream run moves it to each new extract.
- The launcher sets `DRUPACK_CA_FILE` for every child. It does not override a value that a caller set, so a reader behind a proxy that inspects TLS points at their own bundle.

## Reason

One file removes the drift between three builders. If `build-static.sh` derived the set from the embedded application, a build would ship without `pdo_mysql`, `pdo_pgsql`, `opcache` and `argon2`. The list is hand-written because the lock never declares those four.

The platform facts sit in one Python file. The builder containers for Linux have bash and no Python, and the build host for Windows has no guaranteed Python. The conformance suite checks the finished executable on every Windows leg, so it contains the facts. `build.ps1` repeats the three names that static-php-cli does not build on Windows, because it must hand over a list that the tool accepts.

PHP's own Windows build rebuilt its libraries with each PHP release, about every four weeks. It also tied a PHP minor move to a prebuilt DLL per extension. A compile on the runner builds Windows with the library releases that the other platforms use. ICU stays a prebuilt archive: static-php-cli has no Windows recipe for it.

With the pinned spc commit, a rebuild compiles with the same tool. static-php-cli publishes releases since 3.0.0, but FrankenPHP's static build runs the unchecked nightly of the v3 branch. The pin follows that branch, and a commit pin with a hash check is the available control.

Bundling the CA file allows a release to reach updates.drupal.org on a host with no CA package. It does the same on Windows, where curl reads no system path. A published release has the bundle that it shipped with.
