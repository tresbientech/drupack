// Package state owns a state directory: Site data, or a folder's entry in the
// engine's cache. It holds the Serving lease and the stop record.
package state

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

// FoldersName is the cache directory holding one entry per folder the engine serves.
const FoldersName = "folders"

// LeaseName is the lock a server holds for as long as it runs. The previous
// release's PHP takes it with flock.
const LeaseName = "serving.lock"

// stopRecordName is the record a server writes once it answers.
const stopRecordName = "stop.json"

const pollInterval = 200 * time.Millisecond

type Dir struct {
	path string
}

func At(path string) Dir {
	return Dir{path: path}
}

// FolderEntry is the entry of project, a canonical path, under root. Windows
// spells one path in several casings, so fold lowercases ASCII letters first.
// The key lowers ASCII letters alone and keeps every other byte.
func FolderEntry(root, project string, fold bool) Dir {
	key := []byte(project)
	if fold {
		for i, b := range key {
			if 'A' <= b && b <= 'Z' {
				key[i] = b + 'a' - 'A'
			}
		}
	}
	sum := sha256.Sum256(key)
	return At(filepath.Join(root, FoldersName, "f"+hex.EncodeToString(sum[:])[:16]))
}

func (d Dir) Path() string {
	return d.path
}

func (d Dir) lease() string {
	return filepath.Join(d.path, LeaseName)
}

// OpenFile opens path as os.OpenFile does, and refuses a path that holds a link
// or anything else other than a regular file.
func OpenFile(path string, flag int, perm os.FileMode) (*os.File, error) {
	info, err := os.Lstat(path)
	switch {
	case err == nil && !info.Mode().IsRegular():
		return nil, &os.PathError{Op: "open", Path: path, Err: errors.New("not a regular file")}
	case err != nil && !errors.Is(err, fs.ErrNotExist):
		return nil, err
	}
	return os.OpenFile(path, flag|noFollow, perm)
}

// leaseRefusal is the error for a lease this process cannot open. cause names
// no path.
func leaseRefusal(path string, cause error) error {
	return fmt.Errorf("Cannot open the serving lease: %s: %w", filepath.ToSlash(path), cause)
}

// Channel is the stop channel a running server's stop record names.
type Channel struct {
	Port  int    `json:"port"`
	Token string `json:"token"`
}

// Phase is no server, a start that has not answered yet, or a server.
type Phase int

const Stopped, Preparing, Serving Phase = 0, 1, 2

// Phase reads the lease, then the stop record. A free lease is Stopped whatever
// record an earlier server left. channel is the stop channel of a server.
func (d Dir) Phase() (phase Phase, channel Channel, err error) {
	if held, err := d.Lease(); err != nil || !held {
		return Stopped, channel, err
	}
	content, err := os.ReadFile(d.StopRecordPath())
	if errors.Is(err, fs.ErrNotExist) {
		return Preparing, channel, nil
	}
	if err == nil {
		err = json.Unmarshal(content, &channel)
	}
	return Serving, channel, err
}

// Stop asks the server to stop the way Ctrl+C stops it. It returns "" when the
// channel accepts, otherwise the status line it answered, or "no answer".
func (c Channel) Stop() string {
	request, err := http.NewRequest(http.MethodPost, fmt.Sprintf("http://127.0.0.1:%d/stop", c.Port), nil)
	if err != nil {
		return err.Error()
	}
	request.Header.Set("Authorization", "Bearer "+c.Token)
	response, err := (&http.Client{Timeout: 10 * time.Second}).Do(request)
	if err != nil {
		return "no answer"
	}
	response.Body.Close()
	if response.StatusCode == http.StatusNoContent {
		return ""
	}
	return response.Proto + " " + response.Status
}

// WaitFree polls the lease until no server holds it, for limit at most.
func (d Dir) WaitFree(limit time.Duration) (bool, error) {
	deadline := time.Now().Add(limit)
	for {
		held, err := d.Lease()
		if err != nil {
			return false, err
		}
		if !held {
			return true, nil
		}
		if !time.Now().Before(deadline) {
			return false, nil
		}
		time.Sleep(pollInterval)
	}
}
