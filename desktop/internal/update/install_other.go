//go:build !windows && !darwin

package update

func Install(r *Release) error { return ErrManual }

func Cleanup() {}
