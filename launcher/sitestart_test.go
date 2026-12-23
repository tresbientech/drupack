package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net"
	"os"
	"testing"

	"git.tresbien.tech/tresbientech/drupack/launcher/internal/payload"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/siteconfig"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state/statetest"
)

func TestCheckDatabase(t *testing.T) {
	for _, row := range []struct {
		name, option, inherited string
		refused                 bool
	}{
		{"no choice", "", "", false},
		{"sqlite", "sqlite", "", false},
		{"mysql", "mysql", "", false},
		{"pgsql", "pgsql", "", false},
		{"a typed driver nobody ships", "oracle", "", true},
		{"an inherited driver nobody ships", "", "oracle", true},
		{"a typed driver over an inherited one", "pgsql", "oracle", false},
	} {
		words := []string{"--foreground"}
		if row.option != "" {
			words = append(words, "--database", row.option)
		}
		f := Facts{}
		if row.inherited != "" {
			f.Parent = []string{"DRUPACK_DATABASE=" + row.inherited}
		}
		err := checkDatabase(parseLine(t, false, words...), f)
		if row.refused && (err == nil || err.Error() != "--database requires sqlite, mysql, or pgsql") || !row.refused && err != nil {
			t.Errorf("%s: checkDatabase = %v", row.name, err)
		}
	}
}

// A second start nobody watches hands nothing over: it names the start that still prepares,
// then the server that answers.
func TestHeld(t *testing.T) {
	if payload.Terminal(os.Stdin) {
		t.Skip("a terminal on stdin makes the start hand over")
	}
	f := newSite(t, siteconfig.Site{Port: 7225})
	f.record(t, `{"listen":"127.0.0.1:9000","host":"localhost","scheme":"https"}`)
	entry := state.At(t.TempDir())
	for _, row := range []struct {
		dir                state.Dir
		mode               startMode
		preparing, serving string
	}{
		{state.At(f.data), &packagedStart{Facts: Facts{Launch: f.launch(), Data: f.data}},
			"A fixture-site start is still preparing this Site data: " + f.data, "fixture-site already serves this Site data at https://localhost:9000/: " + f.data},
		{entry, &engineStart{Facts: Facts{Launch: Launch{Name: "drupack", Engine: true}}, engineProject: engineProject{project: "/work/site", entry: entry}},
			"A drupack start is still preparing this folder: /work/site", "drupack already serves /work/site"},
	} {
		statetest.HoldLease(t, row.dir.Path())
		for _, want := range []string{row.preparing, row.serving} {
			if _, _, err := row.mode.held(startPlan{Bind: "127.0.0.1", Port: 7225, Host: "localhost"}); err == nil || err.Error() != want {
				t.Errorf("held = %v, want %q", err, want)
			}
			put(t, row.dir.StopRecordPath(), `{"port":1,"token":"x"}`)
		}
	}
}

func TestSiteToken(t *testing.T) {
	sum := sha256.Sum256([]byte("/Users/Ann/Site Data"))
	if got := siteToken("/Users/Ann/Site Data", false); got != hex.EncodeToString(sum[:]) {
		t.Errorf("unfolded token = %s", got)
	}
	// Windows spells one path in several casings, so the hash reads one.
	if siteToken("/a/B", true) != siteToken("/a/b", true) || siteToken("/a/B", false) == siteToken("/a/b", false) {
		t.Error("folding decides whether casings share a token")
	}
}

func TestPortHeldProbesAWildcardOnItsOwnLoopback(t *testing.T) {
	for _, row := range []struct{ listen, wildcard string }{{"127.0.0.1:0", "0.0.0.0"}, {"[::1]:0", "::"}} {
		listener, err := net.Listen("tcp", row.listen)
		if err != nil {
			t.Skipf("%s: %v", row.listen, err)
		}
		port := listener.Addr().(*net.TCPAddr).Port
		if err := portHeld(row.wildcard, port); !errors.Is(err, errListening) {
			t.Errorf("%s:%d: %v, want a listening server", row.wildcard, port, err)
		}
		listener.Close()
		if err := portHeld(row.wildcard, port); err != nil {
			t.Errorf("%s:%d once closed: %v", row.wildcard, port, err)
		}
	}
}

// 192.0.2.1 is TEST-NET-1, which no host carries, so the connect fails and the bind refuses.
func TestPortHeldReturnsARefusedBind(t *testing.T) {
	if err := portHeld("192.0.2.1", 8080); err == nil || errors.Is(err, errListening) {
		t.Errorf("portHeld = %v, want the bind's error", err)
	}
}
