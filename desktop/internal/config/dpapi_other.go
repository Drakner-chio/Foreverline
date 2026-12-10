//go:build !windows && !darwin

package config

// Without DPAPI (only for development on other systems) the key is kept as is.
func protect(b []byte) ([]byte, error)   { return b, nil }
func unprotect(b []byte) ([]byte, error) { return b, nil }
