//go:build windows

package browser

import (
	"strings"

	"golang.org/x/sys/windows"
)

func preferShortCoreExecutablePath(path string) string {
	path = strings.TrimSpace(path)
	if path == "" {
		return path
	}

	longPath, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return path
	}
	buffer := make([]uint16, 512)
	length, err := windows.GetShortPathName(longPath, &buffer[0], uint32(len(buffer)))
	if err != nil || length == 0 {
		return path
	}
	if length >= uint32(len(buffer)) {
		buffer = make([]uint16, length+1)
		length, err = windows.GetShortPathName(longPath, &buffer[0], uint32(len(buffer)))
		if err != nil || length == 0 || length >= uint32(len(buffer)) {
			return path
		}
	}

	shortPath := strings.TrimSpace(windows.UTF16ToString(buffer[:length]))
	if shortPath == "" || len(shortPath) >= len(path) {
		return path
	}
	return shortPath
}
