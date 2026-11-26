//go:build !windows

package browser

func preferShortCoreExecutablePath(path string) string {
	return path
}
