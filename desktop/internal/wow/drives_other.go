//go:build !windows && !darwin

package wow

func drives() []string { return nil }
