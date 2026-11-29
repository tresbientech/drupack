# A site serves a Mercure hub when its composer.json turns it on

## Context

FrankenPHP links the Mercure hub into every runtime. A site with live updates in the browser needs the hub to be mounted without a second server. A project that develops with the engine needs the same hub as the packed site.

## Decision

### Turning the hub on

- `composer.json` `extra.drupack.mercure` is a boolean. When true, the hub is on for a Packaged site and for a project that the engine serves. It is false when absent.
- A `mercure` field in `drupack.yml` is rejected, and the message points to the `composer.json` one. The build writes the value to `site.json`.
- The hub is at `/.well-known/mercure`, inside the route block of `php_server`. `mercure_publish()` reaches it there.
- `mercure.caddy` is the one fragment that mounts it, for a Packaged site and for the engine.

### Secrets, history and tokens

- Site data has `mercure_publisher_secret` and `mercure_subscriber_secret`. The engine stores them in the cache entry of the folder. A start creates each missing one. `drush` creates none.
- A start and `drush` export `DRUPACK_MERCURE_URL` and both secrets. A site's `settings.php` maps them to the modules that it uses.
- Subscribers and HTTP publishers sign HS256 tokens with the address of the hub as `iss` and `aud`. A request publishes with `mercure_publish()` and no token. Drush and cron publish over HTTP.
- The hub stores its update history in `mercure.db`, in Site data or the folder's cache entry.
- Every hub turns on `subscriptions`. Subscription events and the subscription API are private. They are read with a token, through a grant that the site signs. Drupack mints no token.
- The site's `encode` leaves out `/.well-known/mercure` and every path below it. Private updates share no compression context, and a subscriber has no compressor.

### The project's hub file

- A project has its extra hub directives in `.drupack/mercure.caddy`. The engine reads the folder's file. A Packaged site reads the copy in its payload.
- Drupack's `mercure.caddy` fragment imports the file as the first line of the `mercure` block. Mercure uses the last value of a repeated setting, so the values of Drupack for `resource_identifier`, `cookie_name` and `transport` take effect. An `issuer` block from the project joins the one from Drupack.
- A start fails when it finds the file while it serves no hub. It prints a message with the file and `extra.drupack.mercure`.
- When the Caddyfile fails to adapt, the start prints one line per project file.
- Drupack checks no directive in the file. Its author is the project's author, as with `.drupack/route.caddy` in [0014](0014-request-guards-and-caddy-rules.md).
- A change to the file takes a restart.

## Reason

The setting is in `composer.json` because the engine never reads `drupack.yml`, and a plain Composer project has none. Composer hashes `extra` into the lock, so the setting travels with the project. The engine stores secrets in the cache entry and adds no file to the project folder. A moved folder has new secrets and an empty history.

Drupack fixes the core directives of the hub so that `mercure_publish()` still reaches the hub that Drupack serves. One field per option under `extra.drupack.mercure` would cross the composer reader, `site.json`, the template and the tests for each option. A file takes every directive at once.

A second hub declared in `.drupack/route.caddy` fails. An unnamed block fails the start. A named block serves requests while `mercure_publish()` still publishes to Drupack's hub.
