//go:build !windows

package wow

// Running is only implemented on Windows.
func Running() bool { return false }
