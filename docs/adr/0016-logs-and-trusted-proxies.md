# On request, a start writes logs and sets trusted proxies

## Context

Caddy's global `log` block configures the process log, and an access log needs a `log` directive in a site block. Caddy rejects that directive inside `route`, where a project's `.drupack/route.caddy` is imported. The process log of an engine server goes to standard error at `ERROR`, which drops most PHP messages. A server behind a reverse proxy receives the address of the proxy as the client address.

## Decision

### Logs

- `--access-log[=FILE]` writes each request of the site port and of the static port to one JSON file. The named loggers `http.log.access.site` and `http.log.access.static` tag its lines. The 421 that a listener returns for an unknown name is logged under the logger of its port.
- `--error-log[=FILE]` writes PHP and Caddy messages at `WARN` and up to one JSON file. The access loggers stay out of it.
- Both options are off by default. The bare option writes a default file, and `--option=FILE` selects another. `--option FILE` is refused, because the next word of an engine start can be its folder.

### Default files

These rules cover the default file of each log and which starts take the options.

- The default files of a Packaged site are `logs/access.log` and `logs/error.log` in Site data. The default files of the engine are `access.log` and `error.log` in the cache entry of the folder.
- The engine start and the start of a Packaged site both take both options. The `drush` of a Packaged site reads the options of the start. It accepts them and ignores them.
- Both options add a file and change no other output. The engine's process log goes to standard error at `ERROR`, or to `caddy.log` in the cache entry for a detached start. A Packaged site writes `logs/caddy.log` and `logs/server.log`.

### Log files

- Caddy creates each file with mode 0600.
- A FILE resolves against the working directory. The start rejects a FILE that contains a brace. It also rejects a FILE inside a directory from which the server answers requests. It rejects one file named by both options too.

### Trusted proxies

- `--trusted-proxies CIDR[,CIDR]` sets the proxies in front of a server. It applies to the engine start and to the start of a Packaged site.
- The Caddyfile lists them as `trusted_proxies static` in the global `servers` block, so both ports read them.
- `trusted_proxies_strict` reads `X-Forwarded-For` from the right and takes the first address that is not a listed proxy. A client can write the left end of the header. Every proxy in a chain is listed, and a listed range has no clients.
- An entry is an address or a CIDR range. The start rejects other text and rejects `0.0.0.0/0` and `::/0`.
- No proxy is trusted without the option.

### What a trusted proxy changes

These rules cover the effects of the option on logs, PHP and settings.

- In the access log, `client_ip` is the client for a request that a trusted proxy sent. `remote_ip` is the proxy.
- PHP's `REMOTE_ADDR` stays the proxy's address. The server receives the checked list as `DRUPACK_RUNTIME_TRUSTED_PROXIES`.
- The generated settings of a Packaged site set that list as the trusted proxies for `X-Forwarded-For` and `X-Forwarded-Proto`. The host stays the request's own, which `trusted_host_patterns` checks.
- The `settings.php` of an engine project reads the same variable, since the engine writes nothing into a project.
- The option is a start option, not a `composer.json` setting, as [0009](0009-the-engine-executable.md) sorts them. The proxy belongs to the machine, and the same project runs with none in development.

## Reason

One file has both ports, so one `tail` or one shipper reads a site's whole traffic. A reader who wants one port filters on `logger`. Logs are off by default so that no start records client addresses unasked and no upgrade fills a disk. The access log has request paths, including a login link that works once when a reader follows one. The mode of the file restricts it to its owner.

The level of the error log is fixed at `WARN`. FrankenPHP logs a fatal at `ERROR` and a warning at `WARN`. Notices, deprecations and `error_log()` calls go to `INFO`, and no option reaches them.

Trusting a forwarded header from an unnamed sender allows a client to choose its own address. The option lists the senders. The option rejects a range that covers every address, so the option cannot disable that check.
