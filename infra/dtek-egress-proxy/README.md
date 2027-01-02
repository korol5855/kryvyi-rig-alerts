# KR Alerts — DTEK-only egress proxy

This small HTTP CONNECT proxy is intended only for the official DTEK Dnipro HTTPS origin.

- Permits CONNECT to `www.dtek-dnem.com.ua:443` and rejects every other destination.
- Exposes `/healthz` for a TCP-level liveness check.
- Does not decrypt HTTPS, store traffic, or log request contents.
- Enforces a small concurrent-tunnel limit.

It must be exposed through Railway's raw TCP proxy, not an HTTP application domain. The schedule collector performs the end-to-end health check by fetching the DTEK schedule through each configured proxy and automatically switches to the backup when the primary is unavailable or receives an error response.
