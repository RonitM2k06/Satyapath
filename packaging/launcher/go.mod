module satyapath

go 1.21

// Changed copies of jchv/go-webview2 (MIT) and its dependencies are expected in dep/: dark window colour, copy and paste menu, error messages.
require (
	github.com/jchv/go-webview2 v0.0.0
	golang.org/x/sys v0.30.0
)

require github.com/jchv/go-winloader v0.0.0 // indirect

replace (
	github.com/jchv/go-webview2 => ./dep/go-webview2
	github.com/jchv/go-winloader => ./dep/go-winloader
	golang.org/x/sys => ./dep/sys
)
