# A site serves its Tome export on a second port

## Context

One executable can create a site, export it to HTML and run only to edit it. Tome's `tome_static` renders every page through Drupal's kernel and writes files into `tome_static_directory`. Some site owners want a purely static site. Others want a form or an API on it.

## Decision

### The setting

- `composer.json` `extra.drupack.static` is an object. When set, the static listener is on for a Packaged site and for a project that the engine serves.
- `dynamic` is an optional list of path patterns. The patterns select the paths that the listener hands to Drupal. Each pattern starts with `/` and has no whitespace, control character, double quote or brace. Without `dynamic` the listener runs no PHP.
- A `static` field in `drupack.yml` is rejected. The build writes the value to `site.json`.
- A build and an engine start reject the setting when `composer.lock` lists no `drupal/tome` release.

### The static listener

- The listener binds the address of `--listen` on the site's port plus one. `--static-listen IP:PORT` overrides it, and its port must differ from the port of the site.
- The Listener record has the address for `export`.
- It takes the site's TLS source on its own port.
- A `dynamic` path reaches `php_server` on the Drupal docroot, any method, inside the same Caddy process, after the request guards of [0014](0014-request-guards-and-caddy-rules.md). Every other path is a file from the export, else the export's 404 page.
- A file path meets `refusals.caddy`, and any `.php` path answers 403. The static port runs no PHP, so a script would return its source. The site port's redirects and one-year cache stay off it.
- A Markdown request gets the Markdown copy of the page when the export has one. The copy of `/a/b/` and `/a/b` is `/a/b.md`, then `index.md` in the path's directory. A Markdown request lists `text/markdown` first in `Accept`, in any case. A request for a `.md` path is no Markdown request.
- A `.md` file answers with `Content-Type: text/markdown; charset=utf-8` and `X-Robots-Tag: noindex`. A page that has a copy answers with `Vary: Accept`. The rule has no setting, so an export without `.md` files gets the same answers as before.

### The location of the export

- On a Packaged site the export is in `static` in Site data, and the generated `settings.php` sets `tome_static_directory` to it.
- On the engine the launcher reads the project's `tome_static_directory` through the `static-directory` operation of `application/operate.php`, which loads `settings.php` alone. Without a setting it serves `html` beside the docroot, Tome's default.
- A start rejects a static directory of the engine that is, or contains, the docroot or the cache entry of the folder, compared through symlinks. It also rejects a path that contains a brace, `[`, `]`, `*` or `?`.

### The export

- The word `export` runs `drush tome:static --yes --uri URL`. The URL is the static listener's scheme, host and port. A `--uri` after `export` overrides it. Every other word reaches Drush unchanged.
- A probe first checks that the project's Drupal has the `tome_static` module.
- `drush` and `export` launch Drush through Drupack's own entry with the runtime's `php` shim first on `PATH`. Tome's child processes then start from a command line that refers to that entry. On Windows they start through the `drush.cmd` twin.
- The server runs no export of its own.
- On a Packaged site, `ExportedUploadSubscriber` answers a public file to a request that Tome makes in process. Tome copies the file into the export, so the export has each upload that its pages show as it stood at that export. The engine needs none, because a project's uploads sit under its docroot.

## Reason

`drush tome:static` is the export command, because the Tome form exports in one process and Drupack uses Drush's parallel path. Drush's children find `php` only when the shim leads `PATH`.

A method rule that sends every POST to Drupal fails. Forms in exported pages would post to their own URL, and the backend's login, password and register forms would answer on the static port. Path patterns select what stays dynamic.

`dynamic` does not map to `tome_static_path_exclude`, which matches exact paths while the patterns are prefixes. A route that serves `/sites/default/files/*` from the Files directory would change an upload on the static port before the next export. An export sent to another host would contain none.

Markdownify negotiates Markdown through Symfony, which sorts the types of `Accept` by their weight. A Caddy matcher cannot sort them, so the static port reads the first type. For a list without weights, both return the same format. Tome saves the body of a page alone, so the static port sets the headers that Markdownify sends: its default `noindex` and `Vary: Accept`. Go has no built-in MIME type for `.md`, and the host's table would decide it. The refusals run after the rewrite to a copy, so that a request gets a copy only when a request for the copy's own path would get it.
