package main

import (
	"net/http"
)

// Proxy forwards requests.
type Proxy struct {
	target string
}

type Handler interface {
	Handle(w http.ResponseWriter, r *http.Request)
}

// Handle sends a request on.
func (p *Proxy) Handle(w http.ResponseWriter, r *http.Request) {
	forward(p.target, w, r)
}

func forward(target string, w http.ResponseWriter, r *http.Request) {
	http.Redirect(w, r, target, http.StatusFound)
}

func main() {
	proxy := &Proxy{target: "http://api"}
	http.HandleFunc("/", proxy.Handle)
}
