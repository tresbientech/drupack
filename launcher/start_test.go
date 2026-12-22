package main

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"slices"
	"strings"
	"testing"

	"git.tresbien.tech/tresbientech/drupack/launcher/internal/cache"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/caddyfile"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/localtls"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/payload"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state"
)

func TestPlanStart(t *testing.T) {
	for _, row := range []struct {
		name         string
		bind         string
		port         int
		staticListen string
		hasStatic    bool
		host, scheme string
		want         startPlan
		err          string
	}{
		{"http on loopback", "127.0.0.1", 3787, "", false, "127.0.0.1", "http",
			startPlan{Bind: "127.0.0.1", Port: 3787, Host: "127.0.0.1", Scheme: "http", URL: "http://127.0.0.1:3787/"}, ""},
		{"https on a drupack.site name", "127.0.0.1", 3787, "", false, "shop.drupack.site", "https",
			startPlan{Bind: "127.0.0.1", Port: 3787, Host: "shop.drupack.site", Scheme: "https", URL: "https://shop.drupack.site:3787/"}, ""},
		{"a wildcard probes its own loopback", "::", 8080, "", false, "::", "http",
			startPlan{Bind: "::", Port: 8080, Host: "::", Scheme: "http", URL: "http://[::]:8080/"}, ""},
		{"static on the next port", "127.0.0.1", 3787, "", true, "localhost", "http",
			startPlan{Bind: "127.0.0.1", Port: 3787, Host: "localhost", Scheme: "http", URL: "http://localhost:3787/",
				Static: &staticPlan{Bind: "127.0.0.1", Port: 3788, URL: "http://localhost:3788/"}}, ""},
		{"static on the site address of an IPv6 bind", "::1", 3787, "", true, "::1", "http",
			startPlan{Bind: "::1", Port: 3787, Host: "::1", Scheme: "http", URL: "http://[::1]:3787/",
				Static: &staticPlan{Bind: "::1", Port: 3788, URL: "http://[::1]:3788/"}}, ""},
		{"static typed", "127.0.0.1", 3787, "0.0.0.0:9000", true, "localhost", "https",
			startPlan{Bind: "127.0.0.1", Port: 3787, Host: "localhost", Scheme: "https", URL: "https://localhost:3787/",
				Static: &staticPlan{Bind: "0.0.0.0", Port: 9000, URL: "https://localhost:9000/"}}, ""},
		{"static on the site's port", "127.0.0.1", 3787, "127.0.0.1:3787", true, "localhost", "http", startPlan{}, "--static-listen must name a port other than the site's 3787"},
		{"static past the last port", "127.0.0.1", 65535, "", true, "localhost", "http", startPlan{}, "Invalid --static-listen address or port"},
		{"static malformed", "127.0.0.1", 3787, "nine", true, "localhost", "http", startPlan{}, "--static-listen requires IP:PORT, with IPv6 enclosed in brackets"},
		{"static typed for a project with none", "127.0.0.1", 3787, "127.0.0.1:9", false, "localhost", "http", startPlan{}, "--static-listen needs a project whose composer.json sets extra.drupack.static"},
	} {
		got, err := planStart(row.bind, row.port, row.staticListen, row.hasStatic, "project", row.host, row.scheme)
		message := ""
		if err != nil {
			message = err.Error()
		}
		if !reflect.DeepEqual(got, row.want) || message != row.err {
			t.Errorf("%s: planStart = %+v, %q, want %+v, %q", row.name, got, message, row.want, row.err)
		}
	}
}

func TestRecordKeepsTheStaticListener(t *testing.T) {
	for _, row := range []struct {
		bind      string
		hasStatic bool
		want      string
	}{
		{"127.0.0.1", true, "127.0.0.1:3788"},
		{"::1", true, "[::1]:3788"},
		{"127.0.0.1", false, ""},
	} {
		plan, err := planStart(row.bind, 3787, "", row.hasStatic, "site", "localhost", "http")
		if err != nil {
			t.Fatal(err)
		}
		if got := plan.record().StaticListen; got != row.want {
			t.Errorf("%s, static %v: StaticListen = %q, want %q", row.bind, row.hasStatic, got, row.want)
		}
	}
}

func TestNameHint(t *testing.T) {
	if got := nameHint(localtls.Choice{Host: "shop.drupack.site", Alias: "shop.drupack.site"}); got != "" {
		t.Errorf("a resolved name prints %q", got)
	}
	choice := localtls.Choice{Host: "localhost", Alias: "shop.drupack.site", Reason: "answered 0.0.0.0"}
	if got, want := nameHint(choice), "Name: shop.drupack.site did not resolve to 127.0.0.1 (answered 0.0.0.0), so the URL uses localhost.\n"; got != want {
		t.Errorf("nameHint = %q, want %q", got, want)
	}
	unnamed := localtls.Choice{Host: "127.0.0.1", Alias: "project.drupack.site", Reason: "no answer"}
	if got, want := nameHint(unnamed), "Name: project.drupack.site did not resolve to 127.0.0.1 (no answer), so the URL uses 127.0.0.1.\n"; got != want {
		t.Errorf("nameHint on the bind address = %q, want %q", got, want)
	}
}

func TestExecServerRefusesAHubFileWithoutTheMercureKey(t *testing.T) {
	rules := t.TempDir()
	writeProjectFile(t, rules, hubFile)
	err := execServer(Facts{}, state.Dir{}, nil, caddyfile.Config{}, localtls.Choice{}, startPlan{}, rules, "drupack", rules)
	want := rules + "/.drupack/mercure.caddy holds Mercure hub directives, and " + rules + "/composer.json does not set extra.drupack.mercure to true"
	if err == nil || err.Error() != want {
		t.Errorf("execServer = %v, want %q", err, want)
	}
}

// writeProjectFile writes a file holding one directive to name under rules.
func writeProjectFile(t *testing.T, rules, name string) {
	t.Helper()
	file := filepath.Join(rules, filepath.FromSlash(name))
	if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(file, []byte("anonymous\n"), 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestExecServerRefusesARootFileAndNamesItsStartFile(t *testing.T) {
	route := "Drupack reads %[1]s/.drupack/route.caddy, and found %[1]s/drupack.caddy. Move the file."
	hub := "Drupack reads %[1]s/.drupack/mercure.caddy, and found %[1]s/drupack.mercure.caddy. Move the file."
	for _, row := range []struct {
		name  string
		files []string
		want  string
	}{
		{"the route file", []string{"drupack.caddy"}, route},
		{"the hub file", []string{"drupack.mercure.caddy"}, hub},
		{"both, with the start files present", []string{"drupack.caddy", "drupack.mercure.caddy", routeFile, hubFile}, route + "\n" + hub},
	} {
		t.Run(row.name, func(t *testing.T) {
			rules := t.TempDir()
			for _, file := range row.files {
				writeProjectFile(t, rules, file)
			}
			err := execServer(Facts{}, state.Dir{}, nil, caddyfile.Config{}, localtls.Choice{}, startPlan{}, rules, "drupack", rules)
			if want := strings.ReplaceAll(row.want, "%[1]s", rules); err == nil || err.Error() != want {
				t.Errorf("execServer = %v, want %q", err, want)
			}
		})
	}
}

func TestServeArgumentsNameTheCommandTheFileAndEachProjectFile(t *testing.T) {
	config := caddyfile.Config{ProjectRules: "/p/.drupack/route.caddy", Mercure: &caddyfile.Mercure{ProjectRules: "/p/.drupack/mercure.caddy"}}
	got := serveArguments("demo", "/state/Caddyfile", config)
	want := []string{"demo", "drupack-serve", "/state/Caddyfile", "/p/.drupack/route.caddy", "/p/.drupack/mercure.caddy"}
	if !slices.Equal(got, want) {
		t.Errorf("serveArguments = %q, want %q", got, want)
	}
	if got := serveArguments("demo", "/state/Caddyfile", caddyfile.Config{}); !slices.Equal(got, want[:3]) {
		t.Errorf("serveArguments with no project file = %q, want %q", got, want[:3])
	}
}

func TestTrustHint(t *testing.T) {
	hint := "HTTPS: run \"./demo trust\" once to serve this site over HTTPS.\n"
	for _, row := range []struct {
		name   string
		dir    string
		choice localtls.Choice
		want   string
	}{
		{"a loopback start with no root", "/tls", localtls.Choice{Source: "none", Eligible: true}, hint},
		{"a start that serves HTTPS", "/tls", localtls.Choice{Source: "drupack", Eligible: true}, ""},
		{"a start another computer reaches", "/tls", localtls.Choice{Source: "none"}, ""},
		{"an account with no config folder", "", localtls.Choice{Source: "none", Eligible: true}, ""},
	} {
		if got := trustHint(Launch{TLSDir: row.dir, Name: "demo", Invoked: "./demo"}, row.choice); got != row.want {
			t.Errorf("%s: trustHint = %q, want %q", row.name, got, row.want)
		}
	}
}

func TestDrupalDocroot(t *testing.T) {
	packedAs(t, "fixture-site", "dev", false)
	project := t.TempDir()
	write := func(relative string) {
		t.Helper()
		file := filepath.Join(project, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(file), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(file, nil, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	fixture := Launch{Name: "fixture-site", Invoked: "./fixture-site"}
	if _, err := drupalDocroot(fixture, project, "web"); err == nil ||
		err.Error() != project+" is not a Drupal project: "+project+"/web/index.php does not exist. fixture-site serves Drupal alone." {
		t.Errorf("an empty project: %v", err)
	}
	write("web/index.php")
	if _, err := drupalDocroot(fixture, project, "web"); err == nil || !strings.HasSuffix(err.Error(), "web/core/lib/Drupal.php does not exist. fixture-site serves Drupal alone.") {
		t.Errorf("a docroot without core: %v", err)
	}
	write("web/core/lib/Drupal.php")
	if got, err := drupalDocroot(fixture, project, "web"); err != nil || got != project+"/web" {
		t.Errorf("drupalDocroot(web) = %q, %v", got, err)
	}
	write("index.php")
	write("core/lib/Drupal.php")
	if got, err := drupalDocroot(fixture, project, "."); err != nil || got != project {
		t.Errorf("drupalDocroot(.) = %q, %v", got, err)
	}
}

// The fake stands in for the connect, so no row needs a listening port.
func TestPortRefusal(t *testing.T) {
	static := startPlan{Bind: "0.0.0.0", Port: 8080, Static: &staticPlan{Bind: "0.0.0.0", Port: 8081}}
	for _, row := range []struct {
		name, listen string
		plan         startPlan
		taken        []int
		want         string
	}{
		{"free ports", "127.0.0.1:8080", startPlan{Bind: "127.0.0.1", Port: 8080}, nil, ""},
		{"a taken site port", "127.0.0.1:8080", startPlan{Bind: "127.0.0.1", Port: 8080}, []int{8080}, "Another program is listening on 127.0.0.1:8080. Stop it, or start on a free port: demo --listen 127.0.0.1:8081"},
		{"a taken static port", "0.0.0.0:8080", static, []int{8081}, "Another program is listening on 0.0.0.0:8081. Stop it, or move the static listener to a free port: demo --static-listen 0.0.0.0:8082"},
		{"both taken names the site port", "0.0.0.0:8080", static, []int{8080, 8081}, "Another program is listening on 0.0.0.0:8080. Stop it, or start on a free port: demo --listen 0.0.0.0:8081"},
		{"a static port nobody probes without a static listener", "127.0.0.1:8080", startPlan{Bind: "127.0.0.1", Port: 8080}, []int{8081}, ""},
		{"an IPv6 site port", "[::1]:8080", startPlan{Bind: "::1", Port: 8080}, []int{8080}, "Another program is listening on [::1]:8080. Stop it, or start on a free port: demo --listen [::1]:8081"},
		{"the highest port", "127.0.0.1:65535", startPlan{Bind: "127.0.0.1", Port: 65535}, []int{65535}, "Another program is listening on 127.0.0.1:65535. Stop it, or start on a free port: demo --listen 127.0.0.1:65534"},
	} {
		err := portRefusal("demo", row.listen, row.plan, func(_ string, port int) error {
			if slices.Contains(row.taken, port) {
				return errListening
			}
			return nil
		})
		if got := fmt.Sprint(err); row.want == "" && err != nil || row.want != "" && got != row.want {
			t.Errorf("%s: portRefusal = %v, want %q", row.name, err, row.want)
		}
	}
}

func TestPortRefusalQuotesARefusedBind(t *testing.T) {
	refused := errors.New("bind: address already in use")
	err := portRefusal("demo", "127.0.0.1:8080", startPlan{Bind: "127.0.0.1", Port: 8080}, func(string, int) error { return refused })
	if want := "Cannot listen on 127.0.0.1:8080: bind: address already in use. Check the address, or try another port: demo --listen 127.0.0.1:8081"; fmt.Sprint(err) != want {
		t.Errorf("portRefusal = %v, want %q", err, want)
	}
}

func TestFolderHeldRefusesWhenNobodyWatches(t *testing.T) {
	if payload.Terminal(os.Stdin) {
		t.Skip("a terminal on stdin makes the start hand over")
	}
	e := engineStart{Facts: Facts{Launch: Launch{Name: "drupack", Engine: true}}, engineProject: engineProject{project: "/work/site"}}
	_, _, err := e.held(startPlan{})
	if want := "drupack already serves /work/site"; err == nil || err.Error() != want {
		t.Errorf("an unwatched second start: %v, want %q", err, want)
	}
}

func TestAnEngineStartNamesComposerInstallForAFreshClone(t *testing.T) {
	project := t.TempDir()
	// extra.drupack.static makes the lock's check refuse a folder with no lock.
	put(t, filepath.Join(project, "composer.json"), `{"extra": {"drupack": {"static": {}}}}`)
	e := engineStart{Facts: Facts{Launch: Launch{Name: "drupack", Invoked: "./drupack", Engine: true}}, c: command{target: project}}
	if _, err := e.check(); err == nil || !strings.HasSuffix(err.Error(), " has no vendor/. Run ./drupack composer install in it first.") {
		t.Errorf("a fresh clone: error = %v, want the composer install hint", err)
	}
	// An installed docroot serves with its vendor/ elsewhere, as config.vendor-dir allows.
	put(t, filepath.Join(project, "web", "index.php"), "<?php")
	put(t, filepath.Join(project, "web", "core", "lib", "Drupal.php"), "<?php")
	if _, err := e.check(); err == nil || !strings.Contains(err.Error(), "composer.lock") {
		t.Errorf("an installed docroot: error = %v, want the lock's refusal", err)
	}
}

func TestAStartOffersComposerInstallForAFreshClone(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("the runtime stand-in is a shell script")
	}
	const question = "No vendor/. Run ./drupack composer install now? [Y/n] "
	installed := map[string]string{"web/index.php": "<?php", "web/core/lib/Drupal.php": "<?php"}
	for _, row := range []struct {
		name     string
		answer   string
		terminal bool
		yes      bool
		files    map[string]string
		exit     int
		asked    bool
		ran      bool
		err      string
	}{
		{name: "Enter accepts", answer: "\n", terminal: true, asked: true, ran: true},
		{name: "y accepts", answer: "y\n", terminal: true, asked: true, ran: true},
		{name: "YES accepts", answer: "YES\n", terminal: true, asked: true, ran: true},
		{name: "n declines", answer: "n\n", terminal: true, asked: true},
		{name: "another word declines", answer: "x\n", terminal: true, asked: true},
		{name: "end of input declines", answer: "", terminal: true, asked: true},
		{name: "a yes cut off before its newline declines", answer: "yes", terminal: true, asked: true},
		{name: "no terminal asks nothing", answer: "y\n"},
		{name: "an installed docroot asks nothing", answer: "y\n", terminal: true, files: installed},
		{name: "Composer's refusal comes before the question", answer: "y\n", terminal: true,
			files: map[string]string{"composer.lock": `{"packages": []}`}, err: "names no drupal/core release"},
		{name: "a failed install returns its exit code", answer: "y\n", terminal: true, exit: 3, asked: true, ran: true},
		{name: "--yes installs with no terminal and no question", yes: true, ran: true},
		{name: "--yes installs on a terminal with no question", answer: "n\n", terminal: true, yes: true, ran: true},
		{name: "--yes leaves a project with a vendor/ alone", yes: true, files: map[string]string{"vendor/autoload.php": "<?php"}},
	} {
		t.Run(row.name, func(t *testing.T) {
			project := realDir(t)
			put(t, filepath.Join(project, "composer.json"), `{}`)
			for name, content := range row.files {
				put(t, filepath.Join(project, name), content)
			}
			// The stand-in records its arguments in its working directory.
			entry := filepath.Join(t.TempDir(), "frankenphp")
			put(t, entry, fmt.Sprintf("#!/bin/sh\necho \"$@\" >> ran\nexit %d\n", row.exit))
			if err := os.Chmod(entry, 0o755); err != nil {
				t.Fatal(err)
			}
			e := engineStart{Facts: Facts{Launch: Launch{Args: []string{"./drupack"}, Name: "drupack", Invoked: "./drupack", Engine: true,
				Entry: entry, Application: t.TempDir()}}, c: command{target: project, options: options{Yes: row.yes}}}
			var out bytes.Buffer
			err := e.offerInstall(strings.NewReader(row.answer), &out, row.terminal)
			switch {
			case row.err != "":
				if err == nil || !strings.Contains(err.Error(), row.err) {
					t.Errorf("error = %v, want %q", err, row.err)
				}
			case row.exit != 0:
				if err != exitError(row.exit) {
					t.Errorf("error = %v, want exitError(%d)", err, row.exit)
				}
			case err != nil:
				t.Errorf("error = %v", err)
			}
			if asked := out.String() == question; asked != row.asked {
				t.Errorf("printed %q, asked = %v, want %v", out.String(), asked, row.asked)
			}
			ran, _ := os.ReadFile(filepath.Join(project, "ran"))
			if want := map[bool]string{true: "php-cli " + filepath.Join(e.Application, cache.ComposerPhar) + " install\n"}[row.ran]; string(ran) != want {
				t.Errorf("runtime ran with %q, want %q", ran, want)
			}
		})
	}
}
