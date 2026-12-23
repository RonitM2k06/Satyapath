//go:build linux

// Only for testing the logic without Windows.
package main

import (
	"fmt"
	"os"
	"os/exec"
)

var pythons = []string{"python/python.exe", "py"}
var extra = []string{"--no-sandbox", "--remote-debugging-port=9333"}

const exeName = "Satyapath.exe"

func dataDir() string                  { return "/tmp/satya_ld" }
func hide(c *exec.Cmd)                 {}
func message(s string)                 { fmt.Println("MESSAGE:", s) }
func ask(s string) int                 { fmt.Println("ASK:", s); return 7 }
func browser() string                  { return os.Getenv("BR") }
func installDir() string               { return "/tmp/inst/Satyapath" }
func freeBytes(string) uint64          { return 50e9 }
func shortcuts(d string, k bool) error { fmt.Println("shortcuts", d, k); return nil }
func register(d string, kb int64)      { fmt.Println("register", d, kb) }
func unregister()                      { fmt.Println("unregister") }
func removeSelf(d string)              { fmt.Println("removeself", d) }
func stop(c *exec.Cmd) {
	if c != nil && c.Process != nil {
		c.Process.Kill()
	}
}

func start(exe string) { fmt.Println("start", exe) }

func show(string, string, string, int, int, bool, func(string)) bool { return false }
func closeWindow()                                                   {}
func alreadyOpen() bool                                              { return false }
