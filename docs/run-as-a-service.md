# Run the engine as a service

`drupack` serves a Composer project on a server, under systemd or OpenRC. The
engine leaves three jobs to the server:

- It runs no Drupal cron.
- It serves plain HTTP on any address other than loopback.
- It reads no proxy settings for Drupal. The `settings.php` file of the project
  contains them.

The examples serve a project in `/srv/site` as the account `drupack`.

## The account and the project

Create an account with a home directory, and give it the project:

```sh
useradd --system --create-home --home-dir /var/lib/drupack drupack
chown -R drupack: /srv/site
```

On Alpine, `adduser -S -D -h /var/lib/drupack drupack` creates it.

`drupack` unpacks its runtime into the cache of the account, `~/.cache/drupack`.
For an account without a home, set `XDG_CACHE_HOME` and `XDG_DATA_HOME` to a
folder that only that account can read and write. Do so for the service and
for every `drupack` command.

[Install `drupack`](../README.md#serve-a-drupal-project-you-already-have) in
the project as that account. With the two Composer scripts, `composer install
--no-dev` leaves the release that the lock lists in `/srv/site/drupack`.

## systemd

`/etc/systemd/system/drupack.service`:

```ini
[Unit]
Description=Drupack serving /srv/site
After=network-online.target
Wants=network-online.target

[Service]
User=drupack
WorkingDirectory=/srv/site
ExecStart=/srv/site/drupack --foreground --listen 127.0.0.1:3787 --trusted-proxies 127.0.0.1
Restart=on-failure
RestartSec=3
TimeoutStopSec=15
PrivateTmp=true
ProtectSystem=full
ProtectHome=true

[Install]
WantedBy=multi-user.target
```

- `--foreground` runs the server as the main process of the unit. Its lines reach
  the journal.
- A stop sends SIGTERM. The server exits 0 within 10 seconds, so
  `TimeoutStopSec=15` never kills it.
- systemd stops restarting a unit that starts more than 5 times in 10 seconds.
  With `RestartSec=3`, a server that fails at each start is retried without end.
- `PrivateTmp=true` sets up a separate `/tmp` for the server.
- `ProtectSystem=full` mounts `/usr`, `/boot` and `/etc` read-only for it.
- `ProtectHome=true` hides `/home`, `/root` and `/run/user` from it. Leave the
  line out for a project under `/home`.
- `systemctl enable --now drupack` starts it, now and at each boot.

Drupal's cron runs from a timer. `/etc/systemd/system/drupack-cron.service`:

```ini
[Unit]
Description=Drupal cron of /srv/site
JoinsNamespaceOf=drupack.service

[Service]
Type=oneshot
User=drupack
WorkingDirectory=/srv/site
ExecStart=/srv/site/drupack drush cron
PrivateTmp=true
```

Drupal's cron deletes the temporary files that a request left in `/tmp`.
`JoinsNamespaceOf` and `PrivateTmp=true` share the `/tmp` of the server with
the cron run. A `drupack drush` command that you type in a shell uses the `/tmp` of
the host.

`/etc/systemd/system/drupack-cron.timer`:

```ini
[Unit]
Description=Drupal cron of /srv/site, every three hours

[Timer]
OnCalendar=0/3:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

`systemctl enable --now drupack-cron.timer` starts the timer. Turn off Automated Cron,
the Drupal module that runs cron inside a request of a visitor.

## Alpine and OpenRC

Alpine takes the musl build, which the install script picks. `/etc/init.d/drupack`,
mode 755:

```sh
#!/sbin/openrc-run

description="Drupack serving /srv/site"
command=/srv/site/drupack
command_args="--foreground --listen 127.0.0.1:3787 --trusted-proxies 127.0.0.1 /srv/site"
command_user="drupack:drupack"
command_background=yes
pidfile=/run/drupack.pid
output_log=/var/log/drupack.log
error_log=/var/log/drupack.log
# A stop takes 10 seconds at most.
retry="SIGTERM/15"

depend() {
	need net
	after firewall
}

start_pre() {
	checkpath -f -o drupack:drupack -m 0640 /var/log/drupack.log
}
```

`rc-update add drupack default` starts it at boot, and `rc-service drupack
start` starts it now.

Cron runs from busybox `crond`. `/etc/crontabs/drupack`, owned by root, mode
600:

```
0 */3 * * * cd /srv/site && ./drupack drush cron 2>&1 | logger -t drupack-cron
```

## A project two accounts share

On many servers one account deploys the project and another serves it. Drupal
writes configuration exports and uploaded files into the project as the service
account. Under the usual umask, `022`, the deploy account cannot rewrite them,
and the next deploy fails on a file that belongs to another account.

Put both accounts in one group, make the files of the project group-writable,
and start the server with umask `002`. The engine uses the umask that it starts
with.

- systemd: `UMask=0002` in the `[Service]` section.
- OpenRC: `start_stop_daemon_args="--umask 002"` in the service file.

## HTTPS through a proxy

A proxy in front has the certificate and forwards plain HTTP to `drupack`.

### A proxy on the same machine

`drupack` listens on `127.0.0.1:3787`, as in the examples above. A loopback
listener serves requests for `localhost`, its own address and the Site host. For
any other name, it returns status 421 with the reason. `--host` adds the public name, which the
proxy forwards as `Host`:

```
/srv/site/drupack --foreground --listen 127.0.0.1:3787 --host www.example.org --trusted-proxies 127.0.0.1
```

Caddy then needs one line:

```
www.example.org {
	reverse_proxy 127.0.0.1:3787
}
```

`--host` takes one name. For a site with several public names, leave it out and
have the proxy send the address of the listener as `Host`. In Caddy that is `header_up
Host {upstream_hostport}` inside the `reverse_proxy` block.

The start prints its URL with that name and the port of the listener, over HTTP.
`drupack export` uses the same address, so an export for the public site takes
`--uri https://www.example.org`.

### A proxy on another machine

`drupack` listens on the own address of the server and takes the address of the
proxy as its trusted proxy:

```
/srv/site/drupack --foreground --listen 192.0.2.10:3787 --trusted-proxies 192.0.2.5
```

Such a listener serves requests for every name, so the proxy forwards `Host`
unchanged. The port serves plain HTTP, so allow only the proxy through the
firewall.

### DDEV's router

On a machine that runs DDEV, the router of DDEV can serve a project at
`https://shop.ddev.site`, with no port. The router runs in a container. It
reaches `drupack` only on the address of the host in the `ddev_default` network:

```
docker network inspect ddev_default --format '{{(index .IPAM.Config 0).Gateway}}'
```

`drupack` listens on that address, here `172.16.1.1`, and trusts the network as
its proxy:

```
drupack --listen 172.16.1.1:3787 --host shop.ddev.site --trusted-proxies 172.16.1.0/24
```

The route goes in a file of its own, such as
`~/.ddev/traefik/custom-global-config/drupack-shop.yaml`:

```yaml
http:
  routers:
    drupack-shop:
      entrypoints:
        - http-443
      rule: Host(`shop.ddev.site`)
      service: drupack-shop
      tls: true
  services:
    drupack-shop:
      loadbalancer:
        servers:
          - url: http://172.16.1.1:3787
```

DDEV copies that folder into the router at each `ddev start`. Start any DDEV
project once after you add or change the file. The certificate of the router
covers `*.ddev.site`, so the name needs no certificate of its own.

- Choose a label that no DDEV project uses, since a project takes the same name.
- The steps need Docker Engine on the same Linux system as `drupack`, as on
  Linux or in WSL2. Docker Desktop runs that network inside its own virtual
  machine.
- The listener serves plain HTTP for every name. Every container on the
  `ddev_default` network reaches it, and the LAN does not.
- A firewall on the host must allow the port from that network.
- The start prints its URL with `http` and the port. The site answers at
  `https://shop.ddev.site`.
- Drupal builds `https` links and accepts the name once the settings of the
  project read the proxies and list the host, as [The project's
  settings](#the-projects-settings) shows.
- The site goes off-line at `ddev poweroff`, which stops the router.

### The project's settings

`--trusted-proxies` puts the address of the visitor in the access log. The server
passes the list to PHP as `DRUPACK_RUNTIME_TRUSTED_PROXIES`, with commas between
the entries. The `settings.php` file of the project passes it to Drupal:

```php
use Symfony\Component\HttpFoundation\Request;

$proxies = getenv('DRUPACK_RUNTIME_TRUSTED_PROXIES');
if ($proxies !== false) {
  $settings['reverse_proxy'] = TRUE;
  $settings['reverse_proxy_addresses'] = explode(',', $proxies);
  $settings['reverse_proxy_trusted_headers'] = Request::HEADER_X_FORWARDED_FOR | Request::HEADER_X_FORWARDED_PROTO;
}
$settings['trusted_host_patterns'] = ['^www\.example\.org$'];
```

Drupal then reads the address of the visitor and the `https` scheme from the
headers of the proxy. The host stays the `Host` of the request, which
`trusted_host_patterns` checks.

## Logs

`--access-log=FILE` and `--error-log=FILE` write the request lines of Caddy and
the errors of PHP to files, which roll at 100 MiB. The service account must be
able to create them. [Logs](cli.md#logs) describes both options.

## Deploying a new version

`drupack` has no reload. After `composer install` has changed the project or the
engine, restart the service: `systemctl restart drupack` or `rc-service drupack
restart`. Requests that arrive during the restart fail.
