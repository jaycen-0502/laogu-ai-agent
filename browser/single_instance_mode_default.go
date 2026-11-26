//go:build !bindings

package main

func acquireAppSingleInstance(appRoot string) (*singleInstanceGuard, bool, error) {
	return acquireSingleInstance(appRoot)
}
