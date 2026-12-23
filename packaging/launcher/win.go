//go:build windows

package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"syscall"
	"unsafe"

	webview2 "github.com/jchv/go-webview2"
	"github.com/jchv/go-webview2/pkg/edge"
	"github.com/jchv/go-webview2/webviewloader"
)

var pythons = []string{`python\python.exe`, `.venv\Scripts\python.exe`}

var extra []string

func dataDir() string { return filepath.Join(os.Getenv("LOCALAPPDATA"), "Satyapath") }

func hide(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
}

func message(s string) {
	t, _ := syscall.UTF16PtrFromString(s)
	h, _ := syscall.UTF16PtrFromString("Satyapath")
	syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(t)), uintptr(unsafe.Pointer(h)), 0x40)
}

// Only the server this program started, with its child process.
func stop(c *exec.Cmd) {
	if c == nil || c.Process == nil {
		return
	}
	k := exec.Command("taskkill", "/T", "/F", "/PID", strconv.Itoa(c.Process.Pid))
	hide(k)
	k.Run()
}

func browser() string {
	for _, e := range []string{"ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"} {
		for _, p := range []string{`Microsoft\Edge\Application\msedge.exe`, `Google\Chrome\Application\chrome.exe`} {
			if f := filepath.Join(os.Getenv(e), p); os.Getenv(e) != "" && exists(f) {
				return f
			}
		}
	}
	return ""
}

func ask(s string) int { // 6 yes, 7 no, 2 cancel
	t, _ := syscall.UTF16PtrFromString(s)
	h, _ := syscall.UTF16PtrFromString("Satyapath")
	r, _, _ := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(t)), uintptr(unsafe.Pointer(h)), 0x23|0x200)
	return int(r)
}

func installDir() string { return filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs", "Satyapath") }

func freeBytes(dir string) uint64 {
	for !exists(dir) && filepath.Dir(dir) != dir {
		dir = filepath.Dir(dir)
	}
	p, _ := syscall.UTF16PtrFromString(dir)
	var free uint64
	syscall.NewLazyDLL("kernel32.dll").NewProc("GetDiskFreeSpaceExW").Call(uintptr(unsafe.Pointer(p)), uintptr(unsafe.Pointer(&free)), 0, 0)
	return free
}

const linkScript = `$s=New-Object -ComObject WScript.Shell
foreach($d in $env:SP_LINKS.Split('|')){$l=$s.CreateShortcut((Join-Path ([Environment]::GetFolderPath($d)) 'Satyapath.lnk'));$l.TargetPath=$env:SP_EXE;$l.WorkingDirectory=$env:SP_DIR;$l.Description='Digital evidence triage';$l.Save()}`

func powershell(script string, env ...string) error {
	c := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script)
	c.Env = append(os.Environ(), env...)
	hide(c)
	return c.Run()
}

func shortcuts(dir string, desktop bool) error {
	where := "Programs"
	if desktop {
		where += "|Desktop"
	}
	return powershell(linkScript, "SP_LINKS="+where, "SP_EXE="+filepath.Join(dir, exeName), "SP_DIR="+dir)
}

const exeName = "Satyapath.exe"
const regKey = `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Satyapath`

func register(dir string, kb int64) {
	exe := filepath.Join(dir, exeName)
	for _, v := range [][3]string{{"DisplayName", "REG_SZ", "Satyapath"}, {"DisplayVersion", "REG_SZ", version}, {"Publisher", "REG_SZ", "Team Quoders"}, {"DisplayIcon", "REG_SZ", exe}, {"InstallLocation", "REG_SZ", dir},
		{"UninstallString", "REG_SZ", `"` + exe + `" --uninstall`}, {"EstimatedSize", "REG_DWORD", strconv.FormatInt(kb, 10)}, {"NoModify", "REG_DWORD", "1"}, {"NoRepair", "REG_DWORD", "1"}} {
		c := exec.Command("reg", "add", regKey, "/v", v[0], "/t", v[1], "/d", v[2], "/f")
		hide(c)
		c.Run()
	}
}

func unregister() {
	c := exec.Command("reg", "delete", regKey, "/f")
	hide(c)
	c.Run()
	powershell(`foreach($d in 'Programs','Desktop'){Remove-Item -LiteralPath (Join-Path ([Environment]::GetFolderPath($d)) 'Satyapath.lnk') -ErrorAction SilentlyContinue}`)
}

// A running program cannot delete itself: a hidden command removes the last file a moment later, and the folder only if it is empty.
func removeSelf(dir string) {
	powershell(`$e=$env:SP_EXE;$d=$env:SP_DIR;Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile','-Command','Start-Sleep 3;Remove-Item -LiteralPath $env:SP_EXE -Force;if(-not (Get-ChildItem -LiteralPath $env:SP_DIR -Force)){Remove-Item -LiteralPath $env:SP_DIR}'`, "SP_EXE="+filepath.Join(dir, exeName), "SP_DIR="+dir)
}

func start(exe string) {
	c := exec.Command(exe)
	c.Dir = filepath.Dir(exe)
	c.Start()
}

func init() { runtime.LockOSThread() }

var view webview2.WebView

var user32 = syscall.NewLazyDLL("user32.dll")

// A normal Windows window that belongs to this program. Waits until it is closed. False: this computer has no WebView2, the part of Windows that draws the page.
func show(url, profile, title string, width, height int, max bool, fatal func(string)) bool {
	if len(os.Args) > 1 && os.Args[1] == "--edge" {
		return false
	}
	if v, err := webviewloader.GetInstalledVersion(); err != nil || v == "" {
		return false
	}
	edge.OnFatal = fatal
	if d, _, _ := user32.NewProc("GetDpiForSystem").Call(); d > 96 {
		width, height = width*int(d)/96, height*int(d)/96
	}
	if h, _, _ := user32.NewProc("GetSystemMetrics").Call(1); int(h) > 100 && height > int(h)-80 {
		height = int(h) - 80
	}
	if w, _, _ := user32.NewProc("GetSystemMetrics").Call(0); int(w) > 100 && width > int(w)-40 {
		width = int(w) - 40
	}
	view = webview2.NewWithOptions(webview2.WebViewOptions{DataPath: filepath.Join(dataDir(), profile), AutoFocus: true,
		WindowOptions: webview2.WindowOptions{Title: title, Width: uint(width), Height: uint(height), IconId: 1, Center: true}})
	if view == nil {
		return false
	}
	if max {
		user32.NewProc("ShowWindow").Call(uintptr(view.Window()), 3)
	}
	view.Navigate(url)
	view.Run()
	return true
}

func closeWindow() {
	if view != nil {
		view.Dispatch(func() { view.Destroy() })
	}
}

// Opened a second time: bring the window that is already open to the front.
func alreadyOpen() bool {
	n, _ := syscall.UTF16PtrFromString("Local\\SatyapathApp")
	_, _, err := syscall.NewLazyDLL("kernel32.dll").NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(n)))
	if err != syscall.ERROR_ALREADY_EXISTS {
		return false
	}
	c, _ := syscall.UTF16PtrFromString("webview")
	t, _ := syscall.UTF16PtrFromString("Satyapath")
	if h, _, _ := user32.NewProc("FindWindowW").Call(uintptr(unsafe.Pointer(c)), uintptr(unsafe.Pointer(t))); h != 0 {
		if m, _, _ := user32.NewProc("IsIconic").Call(h); m != 0 {
			user32.NewProc("ShowWindow").Call(h, 9)
		}
		user32.NewProc("SetForegroundWindow").Call(h)
	} else {
		message("Satyapath is already open.")
	}
	return true
}
