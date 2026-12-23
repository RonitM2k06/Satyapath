// Satyapath.exe: starts the local Satyapath server without a console, shows it in its own window and stops it when that window is closed.
// Everything stays on this computer. It uses the Python and the models in its own folder.
// The same source also builds the setup program (role=setup, see setup.go).
package main

import (
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const port = "8503"

// Set when building: launcher or setup.
var role = "launcher"

const app = "http://localhost:" + port

const page = `<!doctype html><html><head><meta charset="utf-8"><title>Satyapath</title><style>
body{margin:0;height:100vh;display:grid;place-items:center;background:#080F1F;color:#DDE3EA;font:16px 'Segoe UI',sans-serif;text-align:center}
h1{font-size:30px;letter-spacing:.12em;margin:18px 0 6px}p{color:#9FB0C8;margin:0}.b{width:220px;height:3px;margin:26px auto 0;background:#1B2B4D;overflow:hidden}
.b i{display:block;width:40%;height:100%;background:#3B7CFF;animation:m 1.2s ease-in-out infinite alternate}@keyframes m{to{transform:translateX(150%)}}</style></head>
<body><div><svg width="70" height="78" viewBox="0 0 64 72" fill="none" stroke="#fff" stroke-width="3"><path d="M32 3 6 13v22c0 17 11 29 26 34 15-5 26-17 26-34V13z"/><path d="m20 36 9 9 16-18"/></svg>
<h1>SATYAPATH</h1><p id="t">Starting on this computer…</p><div class="b"><i></i></div></div>
<script>async function f(){try{const s=await(await fetch('/state',{cache:'no-store'})).text();if(s==='ready'){location.replace('` + app + `');return}
if(s==='failed'){document.getElementById('t').textContent='Satyapath could not start. See satyapath.log.';document.querySelector('.b').remove();return}}catch(e){}setTimeout(f,400)}f()</script></body></html>`

func healthy() bool {
	c := http.Client{Timeout: time.Second}
	r, err := c.Get(app + "/_stcore/health")
	if err != nil {
		return false
	}
	defer r.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(r.Body, 64))
	return r.StatusCode == 200 && strings.Contains(string(b), "ok")
}

func exists(p string) bool { _, err := os.Stat(p); return err == nil }

// The folder of this program.
func root() string {
	e, err := os.Executable()
	if err != nil {
		return ""
	}
	if r, err := filepath.EvalSymlinks(e); err == nil {
		e = r
	}
	return filepath.Dir(e)
}

// The bundled Python of an installed copy, or the .venv of the project folder.
func pythonIn(dir string) string {
	for _, p := range pythons {
		if f := filepath.Join(dir, p); exists(f) {
			return f
		}
	}
	return ""
}

// A Python command that sees only the bundled tools, not another Python or its settings on this computer.
func run(dir string, args ...string) *exec.Cmd {
	c := exec.Command(pythonIn(dir), args...)
	c.Dir = dir
	path := os.Getenv("PATH")
	for _, e := range os.Environ() {
		k := strings.ToUpper(strings.SplitN(e, "=", 2)[0])
		if k == "PATH" || strings.HasPrefix(k, "PYTHON") || k == "TESSDATA_PREFIX" || k == "SATYAPATH_DB" && role == "setup" {
			continue
		}
		c.Env = append(c.Env, e)
	}
	for _, t := range []string{"exiftool", "tesseract"} {
		if d := filepath.Join(dir, t); exists(d) {
			path = d + string(os.PathListSeparator) + path
		}
	}
	if d := filepath.Join(dir, "tesseract", "tessdata"); exists(d) {
		c.Env = append(c.Env, "TESSDATA_PREFIX="+d)
	}
	c.Env = append(c.Env, "PATH="+path, "PYTHONUTF8=1", "PYTHONNOUSERSITE=1")
	hide(c)
	return c
}

func window(url, profile string, args ...string) (*exec.Cmd, error) {
	b := browser()
	if b == "" {
		return nil, fmt.Errorf("Microsoft Edge or Google Chrome is needed to show this window.")
	}
	a := append([]string{}, extra...)
	a = append(a, "--app="+url, "--user-data-dir="+filepath.Join(dataDir(), profile), "--no-first-run", "--no-default-browser-check", "--disable-background-mode")
	w := exec.Command(b, append(a, args...)...)
	return w, w.Start()
}

func main() {
	os.MkdirAll(dataDir(), 0o755)
	if role == "setup" {
		setup()
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "--uninstall" {
		uninstall()
		return
	}
	launch()
}

func launch() {
	dir := root()
	if !exists(filepath.Join(dir, "app", "Home.py")) || pythonIn(dir) == "" {
		message("Part of Satyapath is missing in " + dir + ". Please run the setup again.")
		return
	}
	if alreadyOpen() {
		return
	}
	state := "starting"
	var server *exec.Cmd
	dead := make(chan struct{})
	logPath := filepath.Join(dataDir(), "satyapath.log")
	if healthy() {
		state = "ready" // already running, for example from a terminal: only open a window and leave that server alone
	} else {
		if l, err := net.Listen("tcp", "127.0.0.1:"+port); err != nil {
			message("Another program is using port " + port + ". Close it and start Satyapath again.")
			return
		} else {
			l.Close()
		}
		out, _ := os.Create(logPath)
		server = run(dir, "-m", "streamlit", "run", filepath.Join("app", "Home.py"), "--server.port", port, "--server.address", "localhost", "--server.headless", "true")
		server.Stdout, server.Stderr = out, out
		if err := server.Start(); err != nil {
			message("Satyapath could not start: " + err.Error())
			return
		}
		go func() { server.Wait(); close(dead) }()
	}
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		stop(server)
		message(err.Error())
		return
	}
	go http.Serve(l, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/state" {
			s := state
			if s != "ready" {
				select {
				case <-dead:
					s = "failed"
				default:
					if healthy() {
						s = "ready"
					}
				}
			}
			fmt.Fprint(w, s)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		io.WriteString(w, page)
	}))
	if show("http://"+l.Addr().String()+"/", "webview", "Satyapath", 1280, 820, true, func(e string) {
		stop(server)
		message("The window could not be opened: " + e)
		os.Exit(1)
	}) {
		stop(server)
		return
	}
	t := time.Now()
	win, err := window("http://"+l.Addr().String()+"/", "window", "--start-maximized")
	if err != nil {
		stop(server)
		message("The window could not be opened: " + err.Error())
		return
	}
	win.Wait()
	if time.Since(t) < 5*time.Second && server != nil {
		// The browser handed the window to a copy that was already open, so its closing cannot be seen: keep the server until the person says so.
		message("Satyapath is running. Press OK here when you want to close it.")
	}
	stop(server)
}
