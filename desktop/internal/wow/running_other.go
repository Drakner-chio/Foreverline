//go:build !windows && !darwin

package wow

// Running is only implemented on Windows.
func Running() bool { return false }
