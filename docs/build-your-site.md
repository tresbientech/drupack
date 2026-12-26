# Build your own site

Drupack builds an executable of any Drupal site from its Composer project, for
Linux, macOS on Apple silicon and Windows. A Linux build runs `drupack-build` inside the engine's
job image, `ghcr.io/tresbientech/drupack-build:VERSION`. The image contains the
engine, PHP, Composer, Go, Python and all four Linux runtimes. It needs no
Docker daemon.

Packaged sites are experimental. A minor release may change the build,
`drupack.yml`, the reusable workflow, a site's commands and Site data. Each
change appears in the release notes. A patch release changes none of them.

The site repository can be private. The examples use a site named `acme`.

## What the site repository contains

- `composer.json` and `composer.lock`, the site's Composer project. Its
  `extra.drupal-scaffold.locations.web-root` contains the docroot, such as
  `web/` or `docroot/`. The build exits with an error on a project that leaves
  it unset. The build also exits with an error on a lock without `drupal/core`
  and `drush/drush`. `--version` prints the releases of both.
- `drupack.yml`, the site contract. It contains what packing alone needs. A key
  that the engine's start reads too, such as the Mercure hub, is in
  `composer.json` under `extra.drupack`.
- `.drupack/route.caddy`, optional Caddy rules of the site's own, which
  are described in [a later section](#a-sites-own-caddy-rules).
- `.drupack/mercure.caddy`, optional directives for the site's Mercure hub,
  which are described in [Hub settings of your own](#hub-settings-of-your-own).
- `tests/`, optional conformance cases that the suite runs after the engine's own.

[drupacked-demo](https://github.com/tresbientech/drupacked-demo) is a complete site repository.

The build copies into the executable every file that git tracks or would track,
except its own output and work directories. A site outside any git checkout
is copied whole. In a checkout that git cannot read, the build stops with the
error of git. A link is copied as the file or directory that it points to when
the target is inside the site. A link that points elsewhere is left out, and
the build writes the link to its log.

The build stops when a copied file contains a credential. It prints every such file:

- `auth.json`, `secrets.json`, and any name ending in `credentials.json`
- `.env`, any name starting or ending with `.env`, apart from the templates
  `.env.example`, `.env.dist`, `.env.defaults`, `.env.sample` and
  `.env.template`, with `.` or `-` after `.env`
- `.git-credentials`, `.netrc`, `.npmrc`, `.pypirc`, `.s3cfg` and `.boto`
- the SSH private keys `id_rsa`, `id_dsa`, `id_ecdsa` and `id_ed25519`
- any file under `.aws/`, plus `.docker/config.json`, `.kube/config`,
  `.claude/settings.local.json` and `.vscode/sftp.json`
- a `.key` or `.pem` file holding a private key

Add each to `.gitignore`, or delete it. The `vendor/` directory at the top level is not checked,
because the build installs it from `composer.lock`.

`drupack.yml` fields:

```yaml
name: acme                 # executable name and cache directory, required
recipe: recipes/acme_site  # the recipe the build seeds and a first start installs
site_name: Acme            # the site name the install sets, required
settings: acme.php         # PHP the generated settings.php requires last
port: 7225                 # the port the site listens on
languages: [fr, de]        # translations the build fetches
smoke_paths: [/, /about]   # paths the suite expects a 200 from, / by default
platforms: [linux-amd64]   # targets: linux-amd64, linux-arm64,
                           # macos-arm64, windows-amd64
libc: both                 # Linux files, one per C library: both, glibc or musl
extensions: [gmp]          # PHP extensions the site adds to the engine's
writable: [recipes]        # directories the site writes at runtime
node: true                 # the Node release in the site, none by default
```

The value of `settings` is the name of a PHP file in the site. The build stops
when the file is absent or git ignores it.

`platforms` defaults to `[linux-amd64]` and `libc` to `both`. `both` packs two
files per platform: `acme-linux-amd64` with a glibc runtime and
`acme-linux-amd64-musl` with a musl one. The install script of the release installs
the one that matches the host. The
`drupack-build` flags `--platform` and `--libc` override the file. The inputs of
the GitHub workflow override it too.

`macos-arm64` and `windows-amd64` build in the GitHub workflow
alone. `drupack-build`, the Gitea and GitLab examples and a local build exit
with an error on them. The error text contains the name of that workflow. A
site that adds PHP extensions cannot list them. The build stops and prints the
extensions and the targets. See the section on the GitHub workflow for how the
native targets build.

`writable` is a list of directories relative to the project root, such as
`web/themes/custom`. Each is a clean relative path with no `..` segment, and no two
overlap. See the section on directories that a site writes for what a start does
with them.

A build writes `acme-linux-amd64`, `acme-linux-amd64-musl` and `site.json` to
its output directory. The conformance suite runs on the glibc file.

## A site without a recipe

A site that leaves `recipe` out builds no seed. Its executable serves a MySQL
or PostgreSQL database that already contains the site:

```sh
./acme-linux-amd64 --database mysql --db-host 127.0.0.1 --db-port 3306 \
    --db-name acme --db-user acme --db-password PASSWORD
```

The first start leaves that site unchanged, enables nothing and leaves its
administrator account unchanged. A SQLite start exits with an error, and so
does a start on a database that contains no site.

## An existing site on DDEV

A site that runs on DDEV can serve its DDEV database and files from an
executable. The two share the database as peers: both run cron, and a cache
clear on one side empties the other's caches.

1. Pin the port that DDEV publishes the database on, in `.ddev/config.local.yaml`,
   then run `ddev restart`:

   ```yaml
   host_db_port: "33306"
   ```

2. Write a `drupack.yml` with no `recipe`. List the extensions that the build
   reports as missing in `extensions`. Keep the file out of commits with
   `.git/info/exclude` when the site's repository should not contain it.
3. Compile the runtimes when the site adds extensions, then build, as the
   section on PHP extensions shows.
4. Link Site data's `files` to DDEV's files directory before the first start:

   ```sh
   mkdir -m 700 data
   ln -s "$PWD/../acme/docroot/sites/default/files" data/files
   ```

5. Start the executable on DDEV's database:

   ```sh
   ./acme-linux-amd64 --data-dir data --database mysql --db-host 127.0.0.1 \
       --db-port 33306 --db-name db --db-user db --db-password db
   ```

The files directory has the files that the database refers to, such as Site
Studio's compiled templates and styles. Because of this, both sides serve the
same pages. Later starts need only `--data-dir`.

## PHP extensions a site adds

`runtime/extensions/php-extensions.txt` is the list of the extensions that every
runtime contains. A site that needs another one lists it in `extensions`. The
build stops when the lock declares an extension that neither list contains. The
build prints the packages behind it.

The published runtimes contain the engine list alone. A site with additions
builds Linux targets only. It compiles its own runtimes on a Docker host from
an engine checkout:

```sh
bash build/pack/site-runtimes.sh ../acme runtimes
```

The script compiles the targets in `drupack.yml`, for this host's
architecture only. The first run builds one builder image per C library, which
takes 18 to 25 minutes each. A rerun with the same list reuses it. The build
then takes the runtimes directory. The compile takes the libraries that
`runtime/builder/library-versions.txt` records, from the source archive of the
engine checkout. It downloads the sources of your extra extensions, and prints
each one that the file lacks, without stopping.

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/site" -v "$PWD/../runtimes:/runtimes" \
    -w /site ghcr.io/tresbientech/drupack-build:1.0.4 \
    drupack-build --site . --runtimes /runtimes --output dist
```

A CI host with no Docker daemon, such as a GitLab runner on drupal.org, cannot
compile these runtimes.

## Directories a site writes

A site that writes files at runtime, such as a Drush command that generates a
theme, lists the directories in `writable`:

```yaml
writable: [web/themes/custom, recipes]
```

Each directory of Site data then has its own copy of the application, in `app`.
The first start lays it, about the size of the unpacked application, and
creates each listed directory. Drupal, Drush and the web server all read that
copy, so a theme written there is found and served.

A newer release lays its application beside the old copy. It copies each entry
of a listed directory that it does not ship itself, then replaces the old
copy. An entry that the release ships takes the version of the release. A write outside
the listed directories is lost.

`drush` runs with the environment that it was started in, so a command uses the tools
on the reader's `PATH`. A site that contains Node puts its release first there.

## A site that runs Node

Set `node` to a release when the Drush commands of a site run Node programs:

- `node: true` takes the newest LTS release when the site is built.
- `node: 24` takes the newest 24.x release.
- `node: 24.21.0` takes that release.

With `node` absent or `false`, the site has no Node. The build exits with an
error on any other value and prints the accepted forms.

The build reads nodejs.org's release index and prints the exact version. It
writes that version to `site.json` as `node`. A version with no build for one
of the targets stops the build and prints the target.

The build checks the signature on the release's `SHASUMS256.txt` against
Node's release keys, which Drupack contains. It then checks each archive's
SHA-256. Any failure stops the build.

Each glibc Linux, macOS and Windows file contains the release. A musl file
contains none. The site's server and `drush` find the release first on `PATH`.
A reader runs it as `SITE node`, `SITE npm` and `SITE npx`, which
are described in [the CLI reference](cli.md).

## A site that pushes live updates

`extra.drupack.mercure` in the site's `composer.json` turns on a
[Mercure](https://mercure.rocks/) hub at `/.well-known/mercure` on the site's
own port. With the key absent or `false`, the site serves no hub. The engine executable reads the same
key, so a project serves the hub in development and once packed.

```json
{"extra": {"drupack": {"mercure": true}}}
```

Composer hashes `extra` into the lock, so run `composer update --lock` after
the change.

Each Site data, or each project folder that the engine serves, has its own
publisher and subscriber secrets. The site's PHP
reads the hub's address and both secrets from three variables, which
are listed in [the CLI reference](cli.md#mercure-hub). Map them to the module that you use
in the `settings` file of the site.

PHP in a request publishes with FrankenPHP's `mercure_publish()`, which needs
no token. Drush commands and cron post to the hub with a token signed by the
publisher secret. A browser subscribes with a token signed by the subscriber
secret, which the site sends in the `mercure_access_token` cookie. An
`EventSource` sends cookies and no `Authorization` header. The hub does not
accept a subscriber without a token. On a site served over [HTTPS](cli.md#https), set the
cookie with `Secure`. Drush and cron verify the site's own certificate through
the bundle that the start writes, so they publish over HTTPS too.

The hub uses Mercure protocol 1.0. Each token is an access token signed with HS256, with:

- the header `typ: at+jwt`
- `iss` and `aud` both set to `DRUPACK_MERCURE_URL`
- an `exp`
- an `authorization_details` claim that grants the topics

symfony/mercure 0.9 and later creates this shape by default. A subscriber lists
its topics with `?match=`.

### Who is subscribed

The hub publishes its
[subscriptions](https://mercure.rocks/docs/concepts/active-subscriptions), so a
collaboration screen can list who else has a page open:

- Each stream that opens or closes sends a private event on
  `/.well-known/mercure/subscriptions/{match_type}/{match}/{subscriber}`.
- `GET /.well-known/mercure/subscriptions` returns the list of open streams.

A token reads the events with a `subscribe` grant on the pattern
`/.well-known/mercure/subscriptions/:match_type/:match/:subscriber` for URLs, with
`match_type` set to `urlpattern`. The list takes an exact grant on
`/.well-known/mercure/subscriptions`, and a token without it gets 403. A
`payload` in a subscriber's grant is included in its events, so peers see a name
without a request to Drupal.

These events count toward the hub's last 1000 updates. A tab adds one when it
opens and one when it closes, for each topic that it matches.

### Hub settings of your own

A `mercure.caddy` in the `.drupack` folder, beside `composer.json`, contains
[Mercure directives](https://mercure.rocks/docs/deployment/configuration) for the hub. The
engine executable reads it from the folder that it serves, and a packaged site
reads the copy that its build packed. A change takes a restart.

```caddyfile
anonymous
debugger
write_timeout 0s
```

- `anonymous` allows a subscriber with no token to receive public updates, which a
  page from Drupal's page cache needs.
- `debugger` serves a UI at `/.well-known/mercure/debug/` that takes a token
  that you paste.
- `write_timeout 0s` leaves a stream open past the default 10 minutes.

Drupack's own address, cookie name, secrets and history file stay in force
over the file. An `issuer` block of yours joins Drupack's. A start exits
with an error on the file in a project that leaves `extra.drupack.mercure` off.

Drupack checks no directive in the file. `playground` issues every visitor an
all-access token, so keep it out of a site that you ship.

## A static site

`extra.drupack.static` in the site's `composer.json` makes the site serve its Tome
export on a second port and adds the `export` word:

```json
{"extra": {"drupack": {"static": {"dynamic": ["/search*"]}}}}
```

`dynamic` is the list of the patterns of paths for Caddy that the static port passes
to Drupal. Each pattern opens with `/` and contains no whitespace, control character,
double quote or brace. An empty object serves files alone.

The site requires `drupal/tome` and enables `tome_static`, through its recipe
or its configuration. A lock without `drupal/tome` stops the build.

`SITE export` writes the export; [the CLI reference](cli.md#static-site) has
the words and the listener. Tome writes the files that the rendered pages
reference, so a file that the browser fetches on its own, such as a search index
on the client side, needs a copy step after the export. Tome rewrites the pages
whose cache tags changed since the last export; `drush cr` before `export`
rewrites every page.

The Markdownify module serves a page as Markdown at its path with `.md`
appended. Tome exports such a path only when the export lists it, for example
through a subscriber to its `CollectPathsEvent`. The static port then answers
the copy of the page to a request that lists `text/markdown` first in `Accept`,
as [the CLI reference](cli.md#static-site) describes.

## A site's own Caddy rules

A `route.caddy` in the `.drupack` folder, beside `composer.json`, contains
Caddyfile directives of your own. The engine executable reads it from the
folder that it serves, and a packaged site reads the copy that its build packed. A start
reads the file once, so a change takes a restart.

A start stops when `drupack.caddy` or `drupack.mercure.caddy` sits beside
`composer.json`, and prints the place in `.drupack/` for the file.

```caddyfile
header /reports/* X-Robots-Tag noindex
redir /old-path /new-path 301
respond /status "ok" 200
```

The snippet runs inside the request route after Drupack's own guards, which
reproduce Drupal's `.htaccess` family, and before Drupal. It adds headers,
redirects, rewrites, refusals and proxies. A rule on a path that the guards block
is dead text, because the guard answers first. Examples are `settings.php` and a
PHP file below the docroot root. A rewrite that the snippet makes is not checked
again. The guards also block every path under `/.drupack/`.

The guards allow one script of a contrib module, as the module's own
`.htaccess` does on Apache: `statistics.php` of Statistics. The module sits
below `modules/` or `profiles/`, at the root or in a folder of `sites/`.

A `mercure` block in this file fails the start, or under a `name` splits the
hub from `mercure_publish()`. Hub directives go in
[`.drupack/mercure.caddy`](#hub-settings-of-your-own).

A header that Drupal also sends, such as `X-Frame-Options`, needs Caddy's `defer`
block. Otherwise the response contains both values. A matcher name that Drupack's own rules
define, such as `@staticFile`, fails the start with Caddy's message. Pick
another name.

A snippet that the Caddyfile adapter rejects stops the start. The output contains
the error of Caddy, then a line with the path of the snippet.

## A site's own Site host

A loopback start serves the site on `NAME.drupack.site`, which
is described in [the CLI reference](cli.md#site-hosts). `extra.drupack.subdomain`
in the site's `composer.json` replaces `NAME` with one DNS label of your
choice. The engine executable reads the same key.

```json
{"extra": {"drupack": {"subdomain": "demo"}}}
```

A value that is not one DNS label stops the build and an engine start. A DNS
label has `a-z`, `0-9` and `-`, 1 to 63 characters, and no dash at either end.

## Private Composer packages

`composer install` reads the environment variable `COMPOSER_AUTH`. The variable contains the
content of an `auth.json`:

```json
{"http-basic": {"git.example.com": {"username": "ci", "password": "TOKEN"}}}
```

Store it as a CI secret named `COMPOSER_AUTH`. Each section below passes it to the
build. A site with public packages only leaves the secret unset.

## GitHub

A job calls the engine's reusable workflow at an engine tag:

```yaml
on:
  push:
    tags: ['*']

jobs:
  build:
    permissions:
      contents: write
      id-token: write
      attestations: write
    uses: tresbientech/drupack/.github/workflows/build.yml@1.0.4
    with:
      publish: true
    secrets:
      COMPOSER_AUTH: ${{ secrets.COMPOSER_AUTH }}
```

The workflow reads the engine commit from the ref after `@`, so an engine
upgrade changes that one line. It needs `id-token: write` to read that ref.

Each target in `platforms` builds and runs the conformance suite, with the
site's tests, in a job of its own. Windows on Arm runs the `windows-amd64`
executable under emulation, and a failure there blocks the release too.

The Linux build runs in a container that mounts the checkout of the repository
as read-only.
Composer runs on a copy in the build's work folder. A site test that writes a
file beside itself fails there, so it writes to a temporary folder.

A caller pinned to a tag packs the runtimes of that tag. A caller pinned to a
branch or a commit sets `runtime-release` to the engine release whose runtimes
it packs. Without it, the workflow exits with an error on the macOS and Windows targets before
it builds:

```yaml
    uses: tresbientech/drupack/.github/workflows/build.yml@main
    with:
      runtime-release: 1.0.4
```

Inputs:

- `repository` and `ref`: the site repository and the ref to build, the
  calling run's when unset.
- `site`: the site's directory, `.` by default.
- `platforms`: comma-separated targets, `drupack.yml`'s `platforms` when unset.
  It overrides the native targets too, so that one run can build a subset.
- `libc`: `both`, `glibc` or `musl`, `drupack.yml`'s `libc` when unset.
- `runtime-release`: the engine release whose macOS and Windows runtime files
  the native targets pack. A tag pin uses its own tag.
- `run-runtimes`: the engine's own release run sets it, to pack the macOS and
  Windows targets from the runtimes that it built. A site leaves it unset.
- `suite`: the cases that each executable runs after its build. `full`, the default, runs
  every case; `smoke` runs the start cases.
- `publish`: on a tag run, create a release.

Every run uploads the executables as the `executables` artifact. With `publish`,
a tag run creates a release in the site repository. The release has:

- each executable as `NAME-VERSION-TARGET`
- `install-NAME.sh`, which installs the build for the reader's system into the
  current directory, and `install-NAME.ps1` when the site has a Windows build
- `checksums.txt` and `release.json`
- `sbom.cdx.json`, a CycloneDX SBOM, and build provenance. The SBOM has the
  site's Composer packages, Node and the launcher's Go modules. It also has
  the FrankenPHP, PHP, Caddy and SQLite releases of each runtime. It has the PHP extensions
  and the C libraries of each runtime, such as OpenSSL, curl and libavif. For a Linux or macOS
  runtime, it has the libraries that the runtime links and that record a version. For a Windows runtime,
  it has the ones that PHP lists. Each of these entries has a `drupack:target` property
  with the targets that ship it.

A reader installs the latest release with one line:

```sh
curl -fsSL https://github.com/OWNER/REPO/releases/latest/download/install-NAME.sh | sh
```

On Windows, a reader runs the PowerShell script:

```powershell
irm https://github.com/OWNER/REPO/releases/latest/download/install-NAME.ps1 | iex
```

A build without `publish` needs `contents: read` and `id-token: write` only.

## Gitea

Gitea Actions provides no OIDC token to a job, so a Gitea site runs `drupack-build`
in a job of its own. The image line contains the engine version.

`.gitea/workflows/build.yml`:

```yaml
name: Build

on:
  push:
    branches: [main]
    tags: ['*']

jobs:
  build:
    runs-on: ubuntu-latest
    container:
      image: ghcr.io/tresbientech/drupack-build:1.0.4
    defaults:
      run:
        shell: bash
    steps:
      - uses: actions/checkout@v4

      - name: Build the executables
        env:
          COMPOSER_AUTH: ${{ secrets.COMPOSER_AUTH }}
        run: |
          version=dev-${GITHUB_SHA:0:12}
          if [ "$GITHUB_REF_TYPE" = tag ]; then version=$GITHUB_REF_NAME; fi
          git config --global --add safe.directory "$GITHUB_WORKSPACE"
          drupack-build --site . --site-version "$version" \
            --output /tmp/drupack/dist --work /tmp/drupack/work

      - uses: actions/upload-artifact@v3
        with:
          name: executables
          path: /tmp/drupack/dist

      - name: Publish a release
        if: github.ref_type == 'tag'
        env:
          TOKEN: ${{ secrets.GITEA_TOKEN }}
        working-directory: /tmp/drupack/dist
        run: |
          sha256sum -- *-linux-* >checksums.txt
          api=$GITHUB_SERVER_URL/api/v1/repos/$GITHUB_REPOSITORY
          id=$(curl -fsS -X POST -H "Authorization: token $TOKEN" -H 'Content-Type: application/json' \
            -d "{\"tag_name\": \"$GITHUB_REF_NAME\", \"name\": \"$GITHUB_REF_NAME\"}" "$api/releases" \
            | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')
          for file in *-linux-* checksums.txt; do
            curl -fsS -H "Authorization: token $TOKEN" -F "attachment=@$file" \
              "$api/releases/$id/assets?name=$file" >/dev/null
          done
```

Notes on the job:

- The runner must start job containers, which the default configuration of
  `act_runner` does. `act_runner` starts JavaScript actions with the image's
  own `node`, which the job image contains.
- A container job runs steps with `sh` unless `shell: bash` is set.
- The job uploads with `upload-artifact@v3`, which Gitea's artifact storage accepts.
- The checkout belongs to another user than the container's root, and git
  cannot list its files until `safe.directory` includes the checkout.
- The release step uses the job's automatic `GITEA_TOKEN`. A release has the
  executables and `checksums.txt`, with no SBOM or provenance.

Tested on Gitea 1.27.

## drupal.org GitLab

A project on git.drupalcode.org, or any GitLab project, includes the engine's
template from the `project/drupack` repository at an engine tag. `version` repeats
that tag, because GitLab does not pass its ref to an included file.

`.gitlab-ci.yml`:

```yaml
include:
  - project: project/drupack
    ref: 1.0.4
    file: ci/drupack.gitlab-ci.yml
    inputs:
      version: 1.0.4
      publish: true
```

Inputs:

- `version`: the engine tag, required.
- `site`: the site's directory, `.` by default.
- `platforms` and `libc`: override `drupack.yml`'s values when set.
- `publish`: on a tag pipeline, upload the executables and `checksums.txt` to
  the project's package registry, and create a release linking them.

The `drupack-build` job runs the build in the job image, with MySQL and
PostgreSQL services for the cases that use a database server. It saves `.drupack/dist/`
and the suite's results as job artifacts.

## Any other CI

The build is one command in the job image, from the site repository's root:

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/site" -w /site -e COMPOSER_AUTH \
    ghcr.io/tresbientech/drupack-build:1.0.4 \
    drupack-build --site . --output dist
```

A CI that runs jobs in a container image uses the image and runs the
`drupack-build` line alone. `drupack-build -help` prints every option.

The build runs the conformance suite on the executable for its own platform. The
cases that need a Docker daemon skip inside the job image.

## Keeping the pins current

A site repository pins three things:

- the engine version, in its workflow
- its Composer packages, in `composer.json` and `composer.lock`
- its Node release, when `drupack.yml` sets an exact version

[Renovate](https://docs.renovatebot.com/) bumps all three. It opens a pull
request per bump and pushes no tag, so a release stays a tag push. On GitHub
the app called Mend Renovate runs it. A Gitea site
[runs it self-hosted](https://docs.renovatebot.com/getting-started/running/).

`renovate.json`, at the repository root:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["config:recommended"],
  "customManagers": [
    {
      "customType": "regex",
      "managerFilePatterns": ["/^drupack\\.yml$/"],
      "matchStrings": ["node: (?<currentValue>\\d+\\.\\d+\\.\\d+)\\n"],
      "depNameTemplate": "node",
      "datasourceTemplate": "node-version"
    }
  ],
  "packageRules": [
    {
      "matchPackageNames": ["tresbientech/drupack", "ghcr.io/tresbientech/drupack-build"],
      "versioning": "composer"
    }
  ]
}
```

The custom manager matches an exact Node version. `node: true` and a major line
such as `node: 24` match nothing.

The package rule orders the tags of Drupack as Composer does. Under that order, `rc10` follows
`rc9`. Semver ordering places `rc10` before `rc9`.

Two kinds of pin need more:

- A pin to a commit on a branch, such as `2.0.x-dev#b55538e`, is left alone. It moves by
  hand.
- A package held below a version takes a rule of its own in `packageRules`:

  ```json
  {"matchPackageNames": ["drupal/example"], "allowedVersions": "<2.3"}
  ```
