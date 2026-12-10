//go:build darwin

package config

import (
	"bytes"
	"os/exec"
	"strings"
	"sync"
)

// the keychain is asked once; after that the key is kept in memory
var (
	kcMu     sync.Mutex
	kcCached []byte
)

// On the Mac the key lives in the user's login keychain; the settings file only
// keeps a marker.
const (
	kcService = "Foreverline upload key"
	kcAccount = "foreverline"
	kcMarker  = "keychain"
)

func protect(b []byte) ([]byte, error) {
	cmd := exec.Command("/usr/bin/security", "add-generic-password", "-U",
		"-a", kcAccount, "-s", kcService, "-w", string(b))
	if out, err := cmd.CombinedOutput(); err != nil {
		return nil, &kcError{strings.TrimSpace(string(out)), err}
	}
	kcMu.Lock()
	kcCached = append([]byte(nil), b...)
	kcMu.Unlock()
	return []byte(kcMarker), nil
}

func unprotect(b []byte) ([]byte, error) {
	if string(b) != kcMarker {
		return b, nil
	}
	kcMu.Lock()
	defer kcMu.Unlock()
	if kcCached != nil {
		return kcCached, nil
	}
	out, err := exec.Command("/usr/bin/security", "find-generic-password",
		"-a", kcAccount, "-s", kcService, "-w").Output()
	if err != nil {
		return nil, err
	}
	kcCached = bytes.TrimRight(out, "\r\n")
	return kcCached, nil
}

type kcError struct {
	msg string
	err error
}

func (e *kcError) Error() string { return "keychain: " + e.msg + ": " + e.err.Error() }
