package main

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

const allowedHost = "www.dtek-dnem.com.ua"
const allowedPort = "443"

var tunnels = make(chan struct{}, 24)

func main() {
	port := strings.TrimSpace(os.Getenv("PORT"))
	if port == "" {
		port = "3128"
	}
	if _, err := strconv.Atoi(port); err != nil {
		log.Fatalf("invalid PORT: %v", err)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(http.StatusOK)
		_, _ = io.WriteString(w, "ok\n")
	})
	mux.HandleFunc("/", handleProxy)

	server := &http.Server{
		Addr:              net.JoinHostPort("0.0.0.0", port),
		Handler:           mux,
		ReadHeaderTimeout: 8 * time.Second,
		IdleTimeout:       30 * time.Second,
		MaxHeaderBytes:    16 << 10,
	}
	log.Printf("DTEK-only egress proxy listening on %s; destination restricted to %s:%s", server.Addr, allowedHost, allowedPort)
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatal(err)
	}
}

func handleProxy(w http.ResponseWriter, r *http.Request) {
	log.Printf("proxy request method=%s host=%q remote=%s", r.Method, r.Host, r.RemoteAddr)
	if r.Method != http.MethodConnect {
		log.Printf("rejecting non-CONNECT request method=%s path=%q", r.Method, r.URL.Path)
		http.Error(w, "only CONNECT to the DTEK DNEM HTTPS origin is permitted", http.StatusMethodNotAllowed)
		return
	}

	host, port, err := net.SplitHostPort(strings.TrimSpace(r.Host))
	if err != nil || !strings.EqualFold(strings.TrimSuffix(host, "."), allowedHost) || port != allowedPort {
		log.Printf("rejecting CONNECT destination host=%q port=%q", host, port)
		http.Error(w, "destination is not allowed", http.StatusForbidden)
		return
	}

	select {
	case tunnels <- struct{}{}:
		defer func() { <-tunnels }()
	default:
		http.Error(w, "proxy is at capacity", http.StatusServiceUnavailable)
		return
	}

	upstream, err := net.DialTimeout("tcp", net.JoinHostPort(allowedHost, allowedPort), 10*time.Second)
	if err != nil {
		http.Error(w, "upstream connection failed", http.StatusBadGateway)
		log.Printf("DTEK upstream connect failed: %v", err)
		return
	}
	log.Printf("DTEK CONNECT tunnel established to %s", net.JoinHostPort(allowedHost, allowedPort))
	defer upstream.Close()

	hijacker, ok := w.(http.Hijacker)
	if !ok {
		http.Error(w, "connection hijacking is not supported", http.StatusInternalServerError)
		return
	}
	client, rw, err := hijacker.Hijack()
	if err != nil {
		log.Printf("CONNECT hijack failed: %v", err)
		return
	}
	defer client.Close()

	if _, err := rw.WriteString("HTTP/1.1 200 Connection Established\r\nProxy-Agent: KR-Alerts-DTEK-Egress\r\n\r\n"); err != nil {
		return
	}
	if err := rw.Flush(); err != nil {
		return
	}

	// A client may send TLS bytes in the same packet as CONNECT. Forward anything
	// already buffered by net/http before starting the two-way tunnel.
	if buffered := rw.Reader.Buffered(); buffered > 0 {
		pending := make([]byte, buffered)
		if _, err := io.ReadFull(rw.Reader, pending); err != nil {
			return
		}
		if _, err := upstream.Write(pending); err != nil {
			return
		}
	}

	var once sync.Once
	closeBoth := func() {
		once.Do(func() {
			_ = client.Close()
			_ = upstream.Close()
		})
	}
	done := make(chan struct{}, 2)
	go func() {
		_, _ = io.Copy(upstream, client)
		closeBoth()
		done <- struct{}{}
	}()
	go func() {
		_, _ = io.Copy(client, upstream)
		closeBoth()
		done <- struct{}{}
	}()
	<-done
	<-done
}

func healthProbe(ctx context.Context, endpoint string) error {
	dialer := net.Dialer{Timeout: 3 * time.Second}
	conn, err := dialer.DialContext(ctx, "tcp", endpoint)
	if err != nil {
		return err
	}
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(3 * time.Second))
	_, err = fmt.Fprintf(conn, "GET /healthz HTTP/1.1\r\nHost: proxy\r\nConnection: close\r\n\r\n")
	if err != nil {
		return err
	}
	reader := bufio.NewReader(conn)
	line, err := reader.ReadString('\n')
	if err != nil {
		return err
	}
	if !strings.Contains(line, "200") {
		return fmt.Errorf("unexpected health response: %s", strings.TrimSpace(line))
	}
	return nil
}
