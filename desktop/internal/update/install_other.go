//go:build !windows && !darwin

package update

func Install(r *Release) error { return ErrManual }

// CanInstall: only the Windows and Mac builds install themselves.
func CanInstall(r *Release) bool { return false }

func Cleanup() {}
