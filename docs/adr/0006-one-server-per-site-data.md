# One server runs per Site data, claimed by a lease and stopped through a token channel

## Context

Two FrankenPHP processes over one database and one runtime directory corrupt both. A background site needs a stop that works on Windows, where a process with no console receives no Ctrl+C. A `drush` call needs the address that its site serves on.

## Decision

### The Serving lease

- A start takes an exclusive lock in its state directory: Site data, or a folder's cache entry. The lock lasts until the server exits.
- On Unix the lock is on an open descriptor that survives the exec into the server. The kernel releases it on a kill. On Windows the launcher waits for the runtime, so the lock stays on its handle.
- The same lease covers initialization. No separate startup lock exists.
- A start that cannot take the lease stops. While the start with the lease still prepares, it prints that state and exits 1. When a server answers and a person watches, it hands over. It prints the URL and a login link when one is minted. It opens a browser on the link or else the URL, and exits 0. A project folder hands over the same way, with `/core/install.php` in place of the link when it has no installed site.
- A site with writable directories can have a server from another release. Its handover prints the URL, no login link and the command that stops the server. This release's Drush would run on the other release's application.
- A browser that the server opens has no lease.
- No route answers a readiness probe. A port probe checks one thing: whether another program uses the address.

### The Listener record

- Every start writes `listener` in its state directory: the addresses, the permitted host and the scheme.
- `drush` and `export` read the record as their default. `--listen` and `--host` typed on the command line take precedence.
- A start writes its CA bundle, its hub secrets and a site's own application, then reads them back. `drush`, `export`, `status`, every login link and both handovers read them through the same function.
- A handover reads the record alone and ignores a typed `--listen` and `--host`. With no record it uses its own plan.
- A site start does not use the record's addresses, so `--listen` does not stick. It reads the files folder that is named in a record from an earlier release, and exits with an error until `files` leads there.
- A site serves on `127.0.0.1:7225` by default, or the `port` set in its contract. The engine serves on `127.0.0.1:3787`.
- The server exports `DRUSH_OPTIONS_URI`, so every Drush child builds URLs from the address that a reader types.
- A record that is not a JSON object fails the start with an error that contains the name of the file.

### Detach and stop

- `SITE` and `SITE start` are one command. It detaches; `--foreground` serves in the terminal. A double-clicked Windows start runs with its own console and serves in the foreground.
- The child writes `server.log`, truncated per start. The parent relays it until the ready line, then prints the stop command.
- Once the site answers, the runtime binds `127.0.0.1` on a random port and writes `stop.json`: the port, a 32-byte token and its PID. The file is owner-only on Unix.
- The channel serves `POST /stop` with the token as a bearer value, compared in constant time. A valid stop ends the server the same way that Ctrl+C ends it.
- On Windows the server arms its stop guard, calls `caddy.Stop()` and exits.
- `SITE stop` tests the lease before it reads the record, so a record that a killed server left behind never counts.
- A container or a systemd unit passes `--foreground`.

### Status and restart

- A start that claims the lease writes `start.json`: its working directory, its words, and whether it detached. The words do not include the `--foreground` that a detaching parent appends or the passwords.
- `status` exits 0 while a server answers, 3 with none and 4 while a start prepares, as an LSB status does.
- `status`, `stop` and a second start read the state in one place. A free lease is no server. A held lease with no `stop.json` is a start that prepares, and one with the record is a server.
- A server that answers also gets the project's `drush status`. Its failure prints one line and leaves the exit code unchanged.
- `restart` replays the record of a detached start. It enters the recorded directory, stops the server and starts again in the background. Because of this, a relative path refers to the same file as in the first start.
- `restart` exits with an error when there is no record, and on a foreground start, which its terminal or its service manager restarts.
- The engine exits with an error on `logs` as `DIR`. Because of this, a later release can add the command without changing what an existing line does.

## Reason

A probe over HTTP for ownership accepts any local program that answers it. A second start on another port finds that the port is free. A lock on a file in Site data depends on filesystem permissions, and the kernel releases it on a kill.

A command that gets no `--uri` prints `http://default/...` links. Because the address is recorded once, every command can build a working URL with the site stopped.

A restart needs the start's whole line again. The Listener record has addresses that `drush`, `export` and the handover read on every call, so the line gets a record of its own.

Caddy's admin API on TCP has no authentication. On a Unix socket it grants full admin, and a socket path is capped at 104 to 108 bytes. With a bearer token on a loopback port, a client can reach only `/stop`.

Ports 7225 and 3787 spell PACK and DRUP on a phone keypad. Both are above 1024, so no start needs root. Both are below 32768, where the range of ephemeral ports on Linux begins.
