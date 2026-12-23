# Drupack command line

The commands, options and environment variables of `drupack`, the engine
executable, then those of the executable of a packaged site.

## Stability

From 1.0.0, no 1.x release changes these parts of `drupack`, the engine
executable:

- its commands and their options
- the variables under [Environment](#environment), and the three that a
  start exports for a [Mercure hub](#mercure-hub)
- the `extra.drupack` keys that an engine start reads from `composer.json`
- exit 0 for a success and another code for a failure
- the exit codes of `status`: 0 while a server answers, 3 with none, 4 while a
  start prepares
- the default listener, `127.0.0.1:3787`
- refusals on standard error
- the plugin `drupal/drupack` for Composer and `vendor/bin/drupack-install`
- the names of the release files and the fields of `release.json`
- the install addresses, `https://drupack.tresbien.tech/install.sh` and
  `install.ps1`

A minor release adds to that list. A removal, a rename or a changed default
waits for 2.0.0.

Any release may change:

- the wording of a message
- the layout of [the cache](#the-cache)
- the format of a log line
- the versions of FrankenPHP, Caddy and Composer that a release contains
- the image optimizers `oxipng` and `jpegtran`, an internal interface: their
  versions, their options, their place on `PATH` and the commands
  `drupack oxipng` and `drupack jpegtran`

A patch release stays on the PHP minor that it contains, such as 8.5. A minor
release may move to the next one, and its release notes state the move.

Packaged sites are experimental. A minor release may change the build,
`drupack.yml`, the commands and options of a site, and Site data. Its release
notes list each change. A patch release changes none of them. The sections
from [A packaged site](#a-packaged-site) on describe them.

## The engine executable

```
drupack [start] [DIR] [--listen IP:PORT] [--static-listen IP:PORT] [--host HOST] [--foreground] [--yes] [--access-log[=FILE]] [--error-log[=FILE]] [--trusted-proxies CIDR[,CIDR]]
drupack stop [DIR]
drupack status [DIR]
drupack restart [DIR]
drupack drush DRUSH_COMMAND
drupack dr DRUPAL_COMMAND
drupack composer COMPOSER_COMMAND
drupack export [DRUSH_OPTIONS]
drupack php [-d KEY[=VALUE]]... SCRIPT [ARGUMENTS]
drupack php [-d KEY[=VALUE]]... -r CODE [ARGUMENTS]
drupack oxipng|jpegtran [ARGUMENTS]
drupack clean [--dry-run]
drupack self-update [--check]
drupack trust [--uninstall]
drupack --help
drupack --version
```

`drupack` serves the folder of a Drupal project with the settings of that
folder. It has no Site data and takes none of the site options. Its state is
stored in the cache, keyed by the folder, so serving adds no file to the
folder. `drupack --version` prints the versions of FrankenPHP, PHP, Caddy,
SQLite, oxipng and the Composer that it contains.

An option takes `--name value` or `--name=value`. A rejected value prints its
reason on standard error and exits 1.

### Serving

`drupack` and `drupack start` serve `DIR`, the working directory by default, in
the background. `--foreground` serves in the terminal. `drupack stop [DIR]`
stops the server.

A background start prints the line that stops it, quoted for `sh` on Unix and
for PowerShell on Windows. `status` quotes its words the same way. After a
stop, Ctrl+C or SIGTERM, a server has 10 seconds to finish its running
requests. Past that it ends them, prints a message on standard error and exits
0.

A second start on a folder that a server already serves hands over. It prints
the served URL with the login link, the command that mints one or the install
address. It then opens the browser and exits 0. With no terminal it exits 1.
While another start still prepares, a second start prints that state, opens
no browser and exits 1.

A first word that is no command is taken as `DIR`, so a folder named `start`,
`stop`, `oxipng` or `jpegtran` takes `./start`. `logs` is no command and is refused as `DIR`, so a
folder named `logs` takes `./logs`.

`drupack status [DIR]` prints whether a server serves `DIR`, with its URL and
static URL. For a server that this release started, it also prints:

- whether the server runs in the background or the foreground
- its Logs folder
- the working directory and the words of its start

For a server that answers, it also prints the `drush status` of the project, or
one line with the reason why Drush printed none. Drush has 10 seconds. The exit
code is 0 while a server answers, 3 with no server, and 4 while a start still
prepares, whatever Drush returns.

`drupack restart [DIR]` stops the background server of `DIR` and starts it
again in the background, with the words that its start recorded. The words
resolve from the directory in which that start ran, so a relative path points to
the same file. The `DRUPACK_` variables come from the environment in which
`restart` runs. With no server running, `restart` starts from the record. It
exits 1 when no start of this release is recorded. It also exits 1 on a
`--foreground` start, which its terminal or service manager restarts.

The start follows these rules:

- `--listen` defaults to `127.0.0.1:3787`. It takes IP:PORT, with IPv6 in
  brackets, and exits with an error for a hostname, as the option of a site
  does. The URL uses the [Site host](#site-hosts) of the folder when it
  resolves.
- `--host` adds one more request host that a loopback listener accepts, such as
  the public name that a proxy on the same machine forwards. The URL uses that
  host. [HTTPS](#https) states which hosts serve HTTPS.
- The docroot is the web root of the scaffold that `composer.json` sets, `web`
  when it sets none.
- The start exits with an error for a docroot without Drupal core.
- A folder with no Drupal core, a `composer.json` and no `vendor/` is a fresh
  clone. On a terminal, the start prompts to run `drupack composer install`, and
  serves the folder once it succeeds. Without a terminal, or after a no, the
  start exits with an error that prints that command.
- `--yes` runs the install without prompting, with or without a terminal. The
  fresh-clone check comes before the `composer.lock` checks.

The start also follows these rules:

- The start exits with an error for a folder with a PHP version or
  `composer.lock` extensions that the bundled PHP does not meet. It prints what
  is missing.
- A start that a person watches prints a login link for one use through the
  Drush of the folder and opens the browser on it. A folder without Drush serves
  with no link and opens the URL.
- For a folder whose settings set no database, or whose database contains no
  installed site, the start prints `Install:` with `/core/install.php` and
  opens it instead.
- [HTTPS](#https), [Mercure hub](#mercure-hub), [Logs](#logs) and [Trusted
  proxies](#trusted-proxies) each have a section below. `DIR` goes before
  `--access-log` or `--error-log` written bare.
- The engine runs no Drupal cron. [Run the engine as a service](run-as-a-service.md)
  describes how to schedule it, with a systemd unit, an OpenRC service and a
  proxy in front.
- With `extra.drupack.static`, the start serves the `tome_static_directory` of
  the project on `--static-listen`, or `html` beside the docroot when
  `settings.php` sets none.

For a DDEV project, point `settings.local.php` at the published port of the
database on `127.0.0.1`. The host name `db` of DDEV resolves only inside DDEV.
[DDEV's router](run-as-a-service.md#ddevs-router) serves a start at a
`ddev.site` name with no port.

### Commands

`drupack drush` runs the Drush of the nearest directory at or above the working
directory that has `vendor/autoload.php`, on the bundled PHP. The child
processes of Drush run on that PHP too. It exits with an error for a project
that belongs to another account.

`drupack dr` runs `vendor/bin/dr`, the command line of Drupal core, the same
way. Drupal 11.4 and later include it.

`drupack composer` runs the Composer that the engine contains, on the bundled
PHP, in the working directory. The working directory has a `composer.json`, and:

- its `composer.lock` lists a `drupal/core` release
- with no lock, its `type` identifies no Drupal package, as `drupal-core` or
  `drupal-module` do

It exits with an error for `-d`, `--working-dir` and a non-blank `COMPOSER`,
which point Composer at another project. `-d` also counts inside a cluster of
short options, such as `-nd`. A short option that takes a value in any Composer
command reads the rest of its word, as `-s` does in `-sdev`. No option is
checked after `--`.

The command is the first word with no leading dash, also after `--`. It exits
with an error for `global` and `self-update`, under any prefix, in any case. A
Drupack release moves the Composer that it contains.

`drupack composer create-project PACKAGE [DIRECTORY [VERSION]]` creates a
project in a new directory, from any working directory. It takes
`--repository`, `--repository-url` and `--add-repository` as Composer does.

```sh
./drupack composer create-project drupal/cms my-site
cd my-site
../drupack
```

`drupack export` runs Tome at the static URL that the last start served. A
project that no start has served needs `--uri`.

On Windows, Drupal core stores the directory of a component as an absolute
path. The export therefore copies the assets of that component under a `C:/`
folder.
[Issue 3638151 of Drupal core](https://www.drupal.org/project/drupal/issues/3638151)
tracks the fix. A packaged site corrects the path itself.

`drupack php` runs the bundled PHP, as [`php`](#php-node-npm-and-npx)
describes.

`drupack oxipng` and `drupack jpegtran` run the image optimizers, as
[Image optimizers](#image-optimizers) describes.

`drupack clean` removes the unpacked engine files, and the state of each folder
where no server is running.

`drupack trust` installs the local root, as [HTTPS](#https) describes.

### Updates

`drupack self-update` installs the newest release over the file, after checking
its size and SHA-256. `--check` prints the newest release and changes nothing.
On a site, `self-update` exits 1 and prints that the publisher of the site ships
its releases.

- A file in a directory that you cannot write is refused before any download.
- A copy installed through Composer updates with
  `composer update drupal/drupack`, which has a plugin that installs the new
  release.
  With the plugins or scripts of Composer turned off, run
  `vendor/bin/drupack-install` after it.
- A release older than the file is never installed.

Once a day, a run checks for a newer release in the background. While one
exists, each run prints one line with its name. `DRUPACK_NO_UPDATE_CHECK=1`
turns the check off. It stays off under `CI`, without a terminal, and for a
Composer copy.

A release follows its upstreams. It contains the release of each C library that
PHP links, such as OpenSSL, curl and SQLite, which its approved bump recorded.
On Windows, ICU comes from a prebuilt archive and moves when that archive does.
The release notes list each move under "Upgraded packages".

## `php`, `node`, `npm` and `npx`

`drupack php` and `SITE php` run the bundled PHP from the working directory,
in one of two forms:

- `SCRIPT [ARGUMENTS]` runs the script and exits with its status.
- `-r CODE [ARGUMENTS]` runs the code, with the arguments in `$argv`.

`-d KEY=VALUE` before either form sets a PHP setting for that run, as `-d` of
PHP does. `-d KEY` sets it to `1`. Any other PHP option stops with a message
that shows its name.

A `php` line, `drush`, `export` and the server find the same PHP as the `php`
on their `PATH`, so a script with `#!/usr/bin/env php` runs it. `PHP_BINARY` is
set to its path for every process that Drupack starts, and Composer runs its
`@php` scripts with it. On Windows `PHP_BINARY` is the path of `php.exe` beside
the runtime.

Two limits apply to `-d`:

- `max_execution_time`, `output_buffering`, `html_errors`, `implicit_flush`
  and `max_input_time` stay at the values that FrankenPHP sets.
- A PHP outside Drupack, started while the script runs, reads its `-d`
  settings. A PHP that Drupack runs reads none of them.

A packaged site that contains Bundled Node runs it as `node`, `npm` and `npx`,
in the working directory. The server and `drush` find that Node first on
`PATH`. A musl file contains no Node: each word exits 1 and prints the name of
the glibc file. A site without Node reports each word as an unknown command.

## Image optimizers

Every runtime contains two optimizers that shrink a file with no loss:

- `oxipng` for PNG files
- `jpegtran` from libjpeg-turbo for JPEG files, the release that GD links

Both are an internal interface, outside the [stability](#stability) promise.

`drupack oxipng`, `drupack jpegtran`, `SITE oxipng` and `SITE jpegtran` run
them with their arguments unchanged, from the working directory. A `php` line,
`drush`, `export` and the server find both on `PATH`, before a copy that the
host has. An absolute path runs the copy of the host.

jpegtran writes to standard output by default. Windows PowerShell 5.1 turns
the output of `>` into text, which breaks the JPEG, so pass `-outfile FILE`
there.

The module Image Optimize Binaries (`imageapi_optimize_binaries`) runs them by
their bare names:

- The OptiPng processor runs `oxipng`: set its path to `oxipng`. oxipng takes
  the levels 0 to 6, and level 7 exits with status 2.
- The JpegTran processor runs `jpegtran`: set its path to `jpegtran`.

A site that uses the bare names needs no change after an upgrade. The path of a
runtime in the cache changes with each release, and Windows has no `which`.

A WebP or AVIF derivative saves more than either optimizer. A measurement on
2026-12-04 compared the output of GD at equal PSNR. AVIF was 44 to 54% smaller
than JPEG, and WebP was 37% smaller. The Convert effect of an image style
writes those formats. oxipng cut a share card in PNG by 21% below GD's level 9.
jpegtran cut a GD JPEG at quality 80 by 8.7%.

## Site hosts

The public DNS of `drupack.site` resolves every name to `127.0.0.1`. Each site
has a Site host under it. Separate names separate the cookies of each site, which
`localhost` cannot do, because browsers ignore the port.

- `extra.drupack.subdomain` in `composer.json` sets the label:
  `"subdomain": "demo"` produces `demo.drupack.site`. It must be one DNS label.
- Without it, the label of a Packaged site is the `name` in `drupack.yml`.
- Without it, the label of an engine start is the name of the folder:
  `~/DEV/My Shop` produces `my-shop.drupack.site`.

A start on `127.0.0.1` without `--host` looks the name up and waits at most one
second. When the answer contains `127.0.0.1`, the URL and the login link use the
name. Otherwise they use `localhost`, or the bind address for the engine, and
the start prints the answer:

```
Name: demo.drupack.site did not resolve to 127.0.0.1 (no answer), so the URL uses localhost.
```

An offline machine gets no answer, and a DNS filter may return another address.

A loopback start serves requests for the name, `localhost`, `127.0.0.1`,
`[::1]`, its bind address and its `--host`. Over plain HTTP, a request for any
other name gets status 421 and one sentence that mentions `--host`, and nothing
of the site. That stops DNS rebinding, in which a web page points its own name at
your computer and reads the site. A name of your own in `/etc/hosts` needs
`--host`. A start on any other address serves requests for every name.

A Project folder uses its own settings. When they set `trusted_host_patterns`,
add `'^.+\.drupack\.site$'` so that Drupal accepts the name.

## HTTPS

Run `drupack trust` or `SITE trust` once, and every engine start and Drupack
site of your account serves HTTPS on loopback. `trust` creates a local root
and installs it in the trust store of the system and in the trust store of
Firefox:

- Linux prompts for your password through `sudo`. Firefox gets the root only
  when `certutil` is installed.
- macOS prompts for your password and writes the System keychain.
- Windows writes the root store of your account after one confirmation dialog.

The root is valid only for servers named `localhost`, `drupack.site`, their
subdomains, `127.0.0.0/8` or `::1`. Chromium and Firefox enforce that limit;
Safari and Edge do not check it. `trust --uninstall` removes the root and
deletes it.

A machine where [mkcert](https://github.com/FiloSottile/mkcert) is installed
and trusted, as DDEV sets it up, serves HTTPS with no `trust`. A start uses the
root of mkcert before the root of Drupack.

A start serves HTTPS when all of these hold:

- its bind is loopback
- its host is `localhost`, `127.0.0.1`, `::1` or the Site host
- one of the two roots is trusted on the machine

Any other start serves HTTP, and a loopback start on HTTP prints a line that
mentions `trust`. The login link, `drush` and the address of the Mercure hub use
the scheme that the start served.

## Static site

A site or project with `extra.drupack.static` in its `composer.json` serves its
Tome export on a second listener. That listener serves the files of the export
and passes the paths that `dynamic` lists to Drupal.
[The build guide](build-your-site.md#a-static-site) describes the key.

`--static-listen IP:PORT` sets the listener. Its default is the address of the
site listener on the next port. The two ports differ, and a start exits with an
error for a static port that another program uses. On a site without the key
the option exits 1.

- A request gets the file of the path, or `index.html` under it.
- A miss gets the `404/index.html` of the export with status 404.
- A path that `dynamic` matches reaches Drupal, even when the export has a page
  under it.
- A `.php` path gets status 403.
- A Markdown request gets the Markdown copy of the page, when the export has
  one: `/about.md` for `/about/` or `/about`, else `index.md` under the path. A
  Markdown request lists `text/markdown` first in `Accept`, in any case. A
  request for a `.md` path is no Markdown request.
- A `.md` file gets `Content-Type: text/markdown; charset=utf-8` and
  `X-Robots-Tag: noindex`. A page that has a copy gets `Vary: Accept`.

`SITE export` writes the export into `static` in Site data. It runs `tome:static`
of Drush with the static URL that the start printed as `Static:`, then every
word after `export` unchanged. A `--uri` or `-l` among those words replaces the
URL. The exit code is the one from Drush. `export` takes the options that
`drush` takes and needs an installed site. Without the key it exits 1. With
`tome_static` not enabled it exits 1 and prints the `drush pm:install` command
that enables it.

## Mercure hub

A site or project with `extra.drupack.mercure` set to `true` in its
`composer.json` serves a Mercure hub at `/.well-known/mercure`. A start creates the two secrets
of the hub, and the hub retains its last 1000 updates. For the engine, both are
stored in the cache entry of the folder, so a moved folder gets new secrets. For
a packaged site, both are stored in Site data.

A start exports three variables to the server, to the PHP that it runs and to
`drush`:

| Variable | Value |
|---|---|
| `DRUPACK_MERCURE_URL` | the address of the hub, and the `iss` and `aud` of every token |
| `DRUPACK_MERCURE_PUBLISHER_SECRET` | the HS256 key that signs a publisher token |
| `DRUPACK_MERCURE_SUBSCRIBER_SECRET` | the HS256 key that signs a subscriber token |

[The build guide](build-your-site.md#a-site-that-pushes-live-updates) describes
how a site publishes and how it subscribes.

## Logs

A background start writes two logs in a folder that it prints as `Logs:`. For
the engine, the folder is the cache entry of the Project folder. For a packaged
site, it is `logs` in Site data.

- `server.log`: what a background server prints. Each start empties it.
- `caddy.log`: the errors of Caddy and the fatal errors of PHP.

`--access-log` logs each request of the site port and of the static port, as
one JSON line. Its `logger` field has `http.log.access.site` or
`http.log.access.static`. `--error-log` logs the warnings and errors of PHP and
Caddy. A PHP notice, a deprecation and an `error_log()` call write no line.

Both options take their file the same way:

- `--access-log` alone writes `access.log` in that folder, and `--error-log`
  alone `error.log`.
- `--access-log=FILE` writes FILE, relative to the working directory.
- `--access-log FILE` is refused, since the file takes the `=`.

A start exits with an error for:

- one FILE for both options
- a FILE that contains `{` or `}`
- a FILE inside a directory that the server serves requests from

`caddy.log` and both optional logs roll at 100 MiB, and 10 rolled files remain.

## Trusted proxies

A server behind a reverse proxy takes the proxy for the sender of every
request. `--trusted-proxies` lists the proxies, as addresses or CIDR ranges with
commas between them:

```
drupack --trusted-proxies 192.168.0.58,10.0.0.5
```

For a request that one of them sent, the server reads `X-Forwarded-For` from
the right. It takes the first address that is not a listed proxy. In the access
log, `client_ip` is then the client, and `remote_ip` is the proxy.

- List every proxy in a chain, since an unlisted one is taken for the client.
- A listed range contains proxies alone. A client inside it is skipped as a
  proxy, so the address that it forged is taken for its own.
- No proxy is trusted without the option.
- The start exits with an error for `0.0.0.0/0` and `::/0`, which would allow any
  client to set its own address.
- The `REMOTE_ADDR` of PHP stays the address of the proxy, and the server passes
  the list to PHP as `DRUPACK_RUNTIME_TRUSTED_PROXIES`.
- The `settings.php` of a project passes that list to Drupal, as
  [Run as a service](run-as-a-service.md#the-projects-settings) shows.
- The settings of a packaged site use the list as the trusted proxies for
  `X-Forwarded-For` and `X-Forwarded-Proto`.

## The cache

An executable contains PHP and Caddy compressed, and a packaged site contains
Drupal too. The first start of a release unpacks them into a cache directory,
which takes about a second. Later starts of that release use what is there.

- Linux: `~/.cache/NAME/runtime`
- macOS: `~/Library/Caches/NAME/runtime`
- Windows: `%LOCALAPPDATA%\NAME\runtime`

`NAME` is the name of the executable, such as `drupack`. A start retains the
runtime that it runs and removes the others. An application goes once no start
has used it for 30 days.

`clean` removes the unpacked runtimes, applications and Node releases. An entry
that a running site uses is listed and left in place. `--dry-run` lists every
entry with its size and removes none.

`DRUPACK_CACHE_DIR` moves the cache. A start runs the PHP and Caddy that it
unpacked, so it exits with an error for a cache folder that fails this rule:

- Unix: the folder is yours, and readable and writable by you alone.
- Windows: the folder belongs to you, to SYSTEM or to Administrators.

A cache folder that a start creates passes. The check reads no parent folder,
so point `DRUPACK_CACHE_DIR` at a folder under your home. A home directory that
rejects writes moves the cache to the temporary directory. So does a cache root
on Windows that PHP cannot read, and the start prints why.

## Environment

Five variables have no option:

| Variable | Selects |
|---|---|
| `DRUPACK_CACHE_DIR` | where a release unpacks |
| `DRUPACK_CA_FILE` | the CA bundle that PHP and `self-update` verify HTTPS against |
| `DRUPACK_TLS_DIR` | the folder that contains the local root, `drupack/tls` in your config folder by default |
| `DRUPACK_DNS_ANSWER` | a fixed answer for the [Site host](#site-hosts) lookup: a comma list of addresses, or `none` |
| `DRUPACK_NO_UPDATE_CHECK` | `1` turns off the daily release check of the engine executable |

Drupack contains a copy of `cacert.pem` from curl, and PHP verifies HTTPS
against it, whatever the trust store of the machine contains. Behind a proxy
that re-signs TLS, set `DRUPACK_CA_FILE` to a bundle that contains the root
certificate of the proxy.

Drupack sets `DRUPACK_VERSION` for every PHP process that it starts: a request,
`php`, `composer`, `drush` and `export`. Its value is the release of the engine,
such as `1.0.0`. A module tests the name to learn that Drupack runs it:

```php
$drupack = getenv('DRUPACK_VERSION') !== FALSE;
```

Ten options of a packaged site read a variable when the option is absent. Its
[options table](#options) lists each one.

## A packaged site

A build packs a Composer project into an executable of its own, `SITE` below.
This part of Drupack is experimental, as [Stability](#stability) states.

## Synopsis

```
SITE [start] [OPTIONS]
SITE stop [--data-dir PATH]
SITE status [--data-dir PATH]
SITE restart [--data-dir PATH]
SITE trust [--uninstall]
SITE drush [OPTIONS] DRUSH_COMMAND
SITE export [OPTIONS] [DRUSH_OPTIONS]
SITE php [-d KEY[=VALUE]]... SCRIPT [ARGUMENTS]
SITE php [-d KEY[=VALUE]]... -r CODE [ARGUMENTS]
SITE node|npm|npx [ARGUMENTS]
SITE oxipng|jpegtran [ARGUMENTS]
SITE clean [--dry-run]
SITE --help
SITE --version
```

`SITE` is the executable of a site that a build packed, as named in its
`drupack.yml`.

Any word that Drupack does not handle makes it print `Unknown command`.

`--version` prints the release on its first line, with the C library on Linux.
One line per component follows: FrankenPHP, PHP, Caddy, SQLite, oxipng, Node
when the file contains it, Drupal core and Drush.

## Options

| Option | Value | Default | Environment | Applies |
|---|---|---|---|---|
| `--data-dir` | PATH | `./data` | `DRUPACK_DATA_DIR` | every start, `drush` |
| `--listen` | IP:PORT | `127.0.0.1` on the port that `drupack.yml` sets, `7225` by default | none | every start, `drush` |
| `--static-listen` | IP:PORT | the address of the site listener on its port plus one | none | every start, `drush` and `export` of a site with a static export |
| `--host` | HOST | the [Site host](#site-hosts) when it resolves to 127.0.0.1, `localhost` otherwise | none | every start, `drush` |
| `--database` | `sqlite`, `mysql`, `pgsql` | `sqlite` | `DRUPACK_DATABASE` | every start |
| `--db-host` | HOST | none | `DRUPACK_DB_HOST` | every start |
| `--db-port` | PORT | `3306` or `5432` | `DRUPACK_DB_PORT` | every start |
| `--db-name` | NAME | none | `DRUPACK_DB_NAME` | every start |
| `--db-user` | NAME | none | `DRUPACK_DB_USER` | every start |
| `--db-password` | PASSWORD | none | `DRUPACK_DB_PASSWORD` | every start |
| `--admin-user` | NAME | `admin` | `DRUPACK_ADMIN_USER` | first start |
| `--admin-password` | PASSWORD | generated | `DRUPACK_ADMIN_PASSWORD` | first start |
| `--site-name` | NAME | the `site_name` in `drupack.yml` | `DRUPACK_SITE_NAME` | first start |
| `--no-browser` | none | off | none | every start |
| `--foreground` | none | off | none | every start |
| `--access-log` | FILE, optional | off | none | every start |
| `--error-log` | FILE, optional | off | none | every start |
| `--trusted-proxies` | CIDR[,CIDR] | none | none | every start |

## `start`, `stop`, `status` and `restart`

`SITE` and `SITE start` are one command. A start prints its progress, the
address of the site and a login link. A path that it prints shows the home
directory as `~`. It returns once the site answers, and the site continues to
serve in the background. A server that exits before it answers makes the start
exit with its code.

`--foreground` serves in the terminal until Ctrl+C or a signal, as a container
or a systemd unit needs. A Windows start from a file manager has its own window,
so it serves in the foreground too.

One server at a time serves the directory of the Site data, whatever port a
second start requests. A second start of a site that already serves opens the
browser on it, under the rules of [A first start](#a-first-start), and exits.
With no terminal it exits 1 and prints the URL. While another start still
prepares, it prints that state, opens no browser and exits 1. A start for a port
that another program uses exits 1 and prints the port.

A site with `writable` directories gets no login link when the running server is
from another release. The start then prints the URL and the `SITE stop` command
to run first.

`SITE stop` stops the server of the directory of the Site data. It waits 15
seconds at most and exits 1 past that. With no server running it prints that and
exits 0. It takes `--data-dir` and no other option, and works on a foreground
site too.

`SITE status` prints what `drupack status` prints, for the server of the
directory of the Site data, with the same exit codes. It takes `--data-dir` and
no other option. The words that it prints leave out `--db-password` and
`--admin-password`.

`SITE restart` restarts the server of the directory of the Site data as
`drupack restart` does. It takes `--data-dir` and no other option. The record
stores no password, so a MySQL or PostgreSQL site started with `--db-password`
restarts with `DRUPACK_DB_PASSWORD` set.

## A first start

A first start turns an empty directory of the Site data into an installed site.
It reads the three options marked `first start`, and no later start reads them.
An interrupted first start resumes at the step that it stopped on.

`--database` selects the backend. SQLite needs nothing further. MySQL and
PostgreSQL require `--db-host`, `--db-name`, `--db-user` and `--db-password`:

```sh
SITE --database mysql --db-host 127.0.0.1 --db-name drupal \
  --db-user drupal --db-password 'database-password'
```

SQLite takes one write at a time. On one 32-thread machine, logged-in pages
of Drupacked Demo topped out near 130 per second on SQLite. MariaDB served 357
at 16 concurrent users and 443 at 64. A site with several editors at once
passes `--database mysql` or `pgsql`.

Site data stores the connection. A later start uses each `--db-*` option that
it receives in place of the recorded value, and records it once the server
accepts the connection. It exits with an error for a `--database` other than
the recorded one. A start whose MySQL or PostgreSQL server rejects the
connection exits 1 with the reason of the server, before it serves.

`--admin-user` and `--admin-password` set the administrator account. Without
them a first start creates `admin` with a generated password, which is never
shown. `--site-name` sets the name of the site, and a later start never renames
it.

A start that a person watches prints a login link for one use and opens the
browser on it. When the mint fails, the start prints `No login link:` with the
reason from Drush. It also prints the command that mints a link as its `Login:`
line, and opens the site URL. When Drush rejects uid 1 as blocked, the start
prints no reason, and the command has `--name=NAME`: replace `NAME` with an
active account. `--no-browser` prints the link alone.

A start with no terminal, such as a systemd unit or a container, prints the
command that mints a link, so no log contains one:

    Login:     run demo drush --data-dir /var/lib/demo user:login /admin/dashboard

A start never installs Drupal over a database that already contains a site. It
stops without serving in four cases, and prints the directory and the command
to run:

- an interrupted setup left the administrator account unset
- a site exists that Drupal cannot start
- the database contains a site that Drupack did not install
- a setup cut off while installing into an empty database finds tables there

## Site data

`--data-dir` selects the directory of the Site data. A relative path resolves
against the directory where you started Drupack. Site data contains the
SQLite database, the uploads, the private files, the configuration exports, the
generated settings and the logs.

To back up a site, stop it and copy the directory. Keep the copy private, since
it contains the secrets of the site. The backup also needs what is stored
outside the directory:

- the server database, when the site uses MySQL or PostgreSQL
- the folder that `files` leads to, when `files` is a link or a mount

A start creates a missing directory of the Site data, readable and writable by
you alone. Every start, `drush` and `export` warn when Site data belongs to another
account or another account can write to it, and go on. The warning shows the folder and a fix:

- a folder open on Unix: `chmod -R go-w FOLDER`
- a folder that belongs to another account: move Site data into a folder that you own

The check reads the folder alone, and no parent. On Windows, keep Site data out
of a folder that other accounts can write to, such as a
new folder under `C:\`.

A site with `writable` directories in its `drupack.yml` has its own copy of the
application in `app` in Site data. A start lays it there once per release.
`drush` exits with an error for an `app` that another release laid, until a
start lays this one.

## Public files

A site stores its public files in `files` in Site data, and serves them at
`/sites/default/files`. To keep them elsewhere, turn `files` into a link or a mount
before the start:

- Linux and macOS: `ln -s /srv/public DATA/files`
- Windows, in Command Prompt: `mklink /J DATA\files C:\srv\public`

The server publishes this folder. It does not publish `private` and `config_*`
folders at the top of the folder, or the names that its request guards reject. A
link placed inside the folder publishes its target, so keep links to private
data out of it.

A start, `drush` and `export` exit with an error for a `files` that leads to Site
data or to a folder above it. They also exit with an error for one that overlaps
`private`, `runtime`, `tmp`, `config`, `logs`, `static` or the application
folders in Site data. The check follows links and junctions. It does not detect
a mount of a subfolder.

Earlier releases had a `--files-dir` option, and Site data may still record its
folder. A start, `drush` and `export` then exit with an error until `files`
leads to that folder, and print the link command. They go on when that folder is
gone and `files` exists. The next start drops the record. A recorded folder that
overlaps private Site data cannot be linked. Move the uploads into `files`, then
delete the `listener` file in Site data.

`--data-dir` exits with an error for a path that contains `{` or `}`. A start
exits with an error for the same characters in the folder that `files` leads
to.

## The listener

`--listen` takes IP:PORT. An IPv6 address needs brackets, and a hostname is
rejected. Each start records its address in Site data, so `drush` and `export`
reach the site without the option. A later start does not read it back.

`--host` adds a request host that the site accepts, as a hostname or an IP
address, beside `localhost`, `127.0.0.1`, `[::1]` and the Site host. A request
with any other Host header gets the 421 that [Site hosts](#site-hosts)
describes. Without `--host`, the start picks the host as [Site hosts](#site-hosts)
describes.

A listener beyond loopback, such as `--listen 0.0.0.0:7225`, serves plain HTTP.
The login link, the password and the session cookie cross the network
unencrypted. Put a TLS proxy in front of the site before anyone signs in from
another computer. Such a start prints the login link and opens no browser. It
prints the reason when a person watches it.

## `drush`

`SITE drush` runs the bundled Drush against the site. The options of Drupack
itself precede the Drush command, and everything after the command reaches Drush
unchanged:

```sh
SITE drush status
SITE drush --data-dir ./data user:login
```

`drush` acts on `--data-dir`, `--listen`, `--static-listen` and `--host`, and
exits with an error for the other 14 before the Drush command. It works
while the site serves, and needs an installed site.

## Cron and updates

A packaged site runs the cron of Drupal in a separate process, two minutes after
the site answers and every three hours after that. No page request runs cron.

A packaged executable cannot update its own Drupal in place. A security fix in
Drupal core reaches a site through a new release of its executable. Install it
over the old file and start it on the same Site data.
