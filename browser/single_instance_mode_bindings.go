//go:build bindings

package main

// Binding generation runs the application binary as a build-time helper. It
// must not compete with the installed GUI for the user's single-instance lock.
func acquireAppSingleInstance(_ string) (*singleInstanceGuard, bool, error) {
	return &singleInstanceGuard{activation: make(chan singleInstanceActivationRequest)}, true, nil
}
