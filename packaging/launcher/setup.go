package main

import (
	"archive/zip"
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const version = "1.0.0"
const marker = "installed-by-setup" // only a folder with this file may be removed by the uninstaller

//go:embed setup.html
var setupPage string

type progress struct {
	mu                  sync.Mutex
	Step, Error, Folder string
	Need, Free          int64
	Done, Total         int64
	Finished, Update    bool
}

func (p *progress) set(step string) { p.mu.Lock(); p.Step = step; p.mu.Unlock() }

// The parts of the program are a zip file at the end of this setup program itself.
func openPack() (*zip.ReadCloser, error) {
	e, err := os.Executable()
	if err != nil {
		return nil, err
	}
	z, err := zip.OpenReader(e)
	if err != nil {
		return nil, err
	}
	if len(z.File) == 0 {
		z.Close()
		return nil, fmt.Errorf("empty")
	}
	return z, nil
}

func setup() {
	z, err := openPack()
	if err != nil {
		message("This setup file is incomplete or damaged. Copy or download it again, and check that it has the same size as the original.")
		return
	}
	defer z.Close()
	p := &progress{Step: "welcome", Folder: installDir()}
	for _, f := range z.File {
		p.Total += int64(f.UncompressedSize64)
	}
	p.Need, p.Free, p.Update = p.Total+600<<20, int64(freeBytes(p.Folder)), exists(filepath.Join(p.Folder, marker))
	b := make([]byte, 16)
	rand.Read(b)
	key := "/" + hex.EncodeToString(b) + "/"
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		message(err.Error())
		return
	}
	var once sync.Once
	busy := make(chan struct{})
	closed := false
	go http.Serve(l, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.HasPrefix(r.URL.Path, key) { // other pages on this computer must not be able to start anything
			http.NotFound(w, r)
			return
		}
		switch strings.TrimPrefix(r.URL.Path, key) {
		case "":
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			io.WriteString(w, setupPage)
		case "state":
			p.mu.Lock()
			d := map[string]any{"step": p.Step, "error": p.Error, "folder": p.Folder, "need": p.Need, "free": p.Free, "done": atomic.LoadInt64(&p.Done), "total": p.Total, "finished": p.Finished, "update": p.Update}
			p.mu.Unlock()
			json.NewEncoder(w).Encode(d)
		case "install":
			if r.Method == "POST" {
				q := r.URL.Query()
				once.Do(func() {
					closed = true
					go func() { install(z, p, q.Get("desktop") == "1", q.Get("demo") == "1"); close(busy) }()
				})
			}
		case "open":
			if r.Method == "POST" {
				start(filepath.Join(p.Folder, exeName))
				closeWindow()
			}
		}
	}))
	url := "http://" + l.Addr().String() + key
	if !show(url, "setup-webview", "Satyapath Setup", 900, 720, false, func(e string) {
		message("The setup window could not be opened: " + e)
		os.Exit(1)
	}) {
		win, err := window(url, "setup-window", "--window-size=860,680")
		if err != nil {
			message("The setup window could not be opened: " + err.Error())
			return
		}
		win.Wait()
	}
	if closed { // the window was closed during the installation: finish the work and say so
		select {
		case <-busy:
		default:
			<-busy
			if p.Error != "" {
				message("Satyapath was not installed. " + p.Error)
			} else {
				message("Satyapath is installed. You can open it from the Start menu.")
			}
		}
	}
	os.RemoveAll(filepath.Join(dataDir(), "setup-window"))
	os.RemoveAll(filepath.Join(dataDir(), "setup-webview"))
}

func install(z *zip.ReadCloser, p *progress, desktop, demo bool) {
	fail := func(s string) { p.mu.Lock(); p.Error = s; p.mu.Unlock() }
	dir := p.Folder
	if healthy() {
		fail("Satyapath is open. Close it and start this setup again.")
		return
	}
	if p.Free > 0 && p.Free < p.Need && !p.Update {
		fail(fmt.Sprintf("There is not enough free space. It needs %.1f GB, and %.1f GB is free.", float64(p.Need)/1e9, float64(p.Free)/1e9))
		return
	}
	p.set("copy")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		fail(err.Error())
		return
	}
	if err := os.WriteFile(filepath.Join(dir, marker), []byte(version), 0o644); err != nil {
		fail(err.Error())
		return
	}
	jobs, errs := make(chan *zip.File), make(chan error, 8)
	var wg sync.WaitGroup
	var bad atomic.Bool
	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for f := range jobs {
				if bad.Load() {
					continue
				}
				if err := extract(f, dir, &p.Done); err != nil {
					bad.Store(true)
					errs <- fmt.Errorf("%s: %w", f.Name, err)
				}
			}
		}()
	}
	for _, f := range z.File {
		jobs <- f
	}
	close(jobs)
	wg.Wait()
	if bad.Load() {
		fail("A file could not be copied. " + (<-errs).Error())
		return
	}
	p.set("prepare")
	c := run(dir, "-m", "compileall", "-q", "-j", "0", "python/Lib/site-packages", "app", "core", "db")
	c.Run() // only makes the first start faster
	p.set("check")
	if out, err := run(dir, "scripts/check_install.py").CombinedOutput(); err != nil {
		s := strings.TrimSpace(string(out))
		if n := len(s); n > 500 {
			s = s[n-500:]
		}
		fail("The self-check did not pass. " + s + " " + err.Error())
		return
	}
	if demo && !exists(filepath.Join(dir, "data", "satyapath.db")) {
		p.set("demo")
		for _, s := range []string{"scripts/make_linked_cases.py", "scripts/make_story_case.py"} {
			if out, err := run(dir, s).CombinedOutput(); err != nil {
				os.WriteFile(filepath.Join(dataDir(), "setup.log"), out, 0o644)
				fail("The program is installed, but the example cases could not be made. See setup.log in " + dataDir() + ".")
				break
			}
		}
	}
	p.set("finish")
	if err := shortcuts(dir, desktop); err != nil && p.Error == "" {
		fail("The program is installed in " + dir + ", but its shortcut could not be made. Open Satyapath.exe there.")
	}
	register(dir, p.Total/1024)
	p.mu.Lock()
	p.Finished, p.Step = p.Error == "", "done"
	p.mu.Unlock()
}

type counter struct {
	w io.Writer
	n *int64
}

func (c counter) Write(b []byte) (int, error) {
	n, err := c.w.Write(b)
	atomic.AddInt64(c.n, int64(n))
	return n, err
}

func extract(f *zip.File, dir string, n *int64) error {
	if !filepath.IsLocal(f.Name) {
		return fmt.Errorf("unsafe name")
	}
	to := filepath.Join(dir, filepath.FromSlash(f.Name))
	if strings.HasSuffix(f.Name, "/") {
		return os.MkdirAll(to, 0o755)
	}
	if err := os.MkdirAll(filepath.Dir(to), 0o755); err != nil {
		return err
	}
	r, err := f.Open()
	if err != nil {
		return err
	}
	defer r.Close()
	o, err := os.OpenFile(to, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o755)
	if err != nil {
		return err
	}
	_, err = io.CopyBuffer(counter{o, n}, r, make([]byte, 1<<20)) // the zip reader checks the checksum at the end
	if e := o.Close(); err == nil {
		err = e
	}
	return err
}

func uninstall() {
	dir := root()
	if !exists(filepath.Join(dir, marker)) {
		message("This copy was not installed by the setup program, so it will not be removed.")
		return
	}
	if healthy() {
		message("Satyapath is open. Close it first, then uninstall again.")
		return
	}
	a := ask("Remove Satyapath from this computer.\n\nAlso delete all saved cases and evidence copies?\n\nYes: delete everything\nNo: remove the program, keep the cases\nCancel: change nothing")
	if a != 6 && a != 7 {
		return
	}
	left := 0
	d, _ := os.ReadDir(dir)
	for _, e := range d {
		n := e.Name()
		if strings.EqualFold(n, exeName) || a == 7 && (n == "data" || n == "workspace") {
			continue
		}
		if os.RemoveAll(filepath.Join(dir, n)) != nil {
			left++
		}
	}
	unregister()
	time.Sleep(200 * time.Millisecond)
	s := "Satyapath was removed."
	if a == 7 {
		s += " Your cases are kept in " + dir + "."
	}
	if left > 0 {
		s += " Some files were in use and are still in that folder."
	}
	removeSelf(dir)
	message(s)
}
