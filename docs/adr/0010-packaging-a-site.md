# A build packs an existing site with its extensions and Node

## Context

A site that already exists differs from one built from a recipe. It has its own docroot, a database that it already has, and no recipe. It may need PHP extensions that the engine omits, or Node for its Drush commands. The Site contract (`drupack.yml`) has a field for each difference.

## Decision

Packaged sites are [experimental within 1.x](0019-the-stable-surface.md).

### Existing site

- The docroot comes from `extra.drupal-scaffold.locations.web-root` in `composer.json`. The build writes it to `site.json`. A build for a project without it stops with an error.
- `recipe` is optional. A build without one packs no Seed site.
- A first start of such a site needs `--database mysql` or `--database pgsql`. A SQLite start stops and prints both. A start against a database that has no site stops too.
- `settings` is the path of a PHP file in the site. The generated `settings.php` requires it last. The build stops when that file is absent from the site.

### The files folder

These rules cover the location of public files and what the server publishes.

- Public files are in `files` in Site data, which may be a link or a mount. The launcher checks this one path, because Caddy, PHP and Twig all read the folder that it resolves to. The settings set `file_public_path` to `sites/default/files`.
- A start, `drush` and `export` exit with an error for a `files` that leads to Site data or above it. They also exit with an error for one that overlaps a folder in Site data that contains private files, logs, runtime state, configuration exports, a static export or the application copy. The check compares file identities, so letter case and Windows junctions cannot hide an overlap.
- The server publishes the folder, apart from `private` and `config_*` at its top and the names that its request guards reject. A link placed inside the folder publishes its target.

### Earlier releases and targets

These rules cover records from earlier releases and the default targets.

- A Listener record from an earlier release can contain the path of a files folder. A start, `drush` and `export` print the link command and exit with an error until `files` leads there. A recorded folder that overlaps private Site data gets the steps to move its uploads.
- `platforms` and `libc` set the default targets of the site, with the values of `--platform` and `--libc`. The flags and the CI inputs override the file.

### Added extensions

- `extensions` is a list of PHP extensions beyond `runtime/extensions/php-extensions.txt`. The engine list stays the base, so a site cannot drop a database driver.
- `build/pack/site-runtimes.sh SITE OUTPUT` merges both lists and compiles the Linux runtimes on a Docker host. `drupack-build --runtimes OUTPUT` packs the site against them.
- The script compiles for the host's architecture only. It exits with an error for a target of another one.
- A site that adds extensions cannot use a macOS or Windows target. The published runtimes there have only the extensions from the engine list.
- `check-extensions.py` checks the lock against the merged list.

### Bundled Node

- `node` takes `true`, a major such as `24`, or an exact `MAJOR.MINOR.PATCH`. With the field absent or `false`, the site has no Node.
- `true` takes the newest LTS in nodejs.org's release index. A major takes that line's newest release. An exact version must appear in the index.
- The build records the exact version in `site.json`.

### Node verification and delivery

- The build verifies the OpenPGP signature on the release's `SHASUMS256.txt` against `launcher/internal/node/release-keys.asc`. It then checks each archive's SHA-256 against that file. Any failure stops the build.
- A signature by an unknown releaser stops the build with a message naming the keyring file. A fresh export overwrites it.
- A glibc Linux, macOS or Windows file contains the release beside its runtime. A musl file contains none, because Node publishes no official musl build for arm64.
- The launcher unpacks the release into the cache once per version and puts its directory first on `PATH` for the server and Drush. `clean` removes it.
- `node`, `npm` and `npx` are commands of a site that contains Node. On a musl file they exit 1 and print the name of the glibc file.
- The engine executable contains no Node.

## Reason

A `docroot` field in `drupack.yml` would repeat `composer.json`, and the two could drift. Loading the site's own `settings.php` would run the host's includes and each developer's `settings.local.php`. A named `settings` file is the one input that the site author controls.

Node comes with the file because a download at first start fails offline and breaks the single-download rule. Trusting the HTTPS download alone passes a tampered mirror. Signed checksums against a stored keyring stop it. Fetching the keyring during the build would trust whatever key that the network returns.
