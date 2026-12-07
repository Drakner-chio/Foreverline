package wow

import (
	"strings"
	"unsafe"

	"golang.org/x/sys/windows"
)

// Running tells whether a WoW client process is running.
func Running() bool {
	snap, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return false
	}
	defer windows.CloseHandle(snap)
	var e windows.ProcessEntry32
	e.Size = uint32(unsafe.Sizeof(e))
	for err = windows.Process32First(snap, &e); err == nil; err = windows.Process32Next(snap, &e) {
		name := strings.ToLower(windows.UTF16ToString(e.ExeFile[:]))
		if strings.HasPrefix(name, "wow") && strings.HasSuffix(name, ".exe") && !strings.Contains(name, "launcher") {
			return true
		}
	}
	return false
}
