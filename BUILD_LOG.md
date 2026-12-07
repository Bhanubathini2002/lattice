# Lattice — Build Log (SLRB Labs)

- **Started:** 01:36 CST Dec 7 2026. **Deadline (9 hours):** ~10:38 AM CST Dec 7 2026.
- **Product:** Lattice v0.1.0 — contract-first programming language, `.lat`, `lat` CLI, by SLRB Labs. Build 1, the company's first deep-technical IP.
- **Repo:** https://github.com/Bhanubathini2002/lattice (public, main). Implementation: Python 3.10+ stdlib-only, optional z3. Venv at `.venv` (Python 3.12.3, z3 5.5.0, pytest).
- **VPS (verified by parent 2026-12-07 ~01:39 CST):** srv2237250, /opt/lattice exists, ports 18090 (web) + 18770 (API) free/reserved. Live target https://lattice.187-4-213-4.sslip.io/ via Caddy. Caddy also serves slrblabs.com + www.slrblabs.com from /var/www/slrblabs (file_server, currently 404) — DO NOT touch that block or directory; append Lattice block only, backup Caddyfile first, validate, reload.
- **SSH:** `env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u all_proxy ssh -6 -o BatchMode=yes -o UserKnownHostsFile=/home/hatch/.ssh/known_hosts -i /home/hatch/.ssh/id_ed25519 root@2a02:4780:95:2c9::1` (IPv6 primary; IPv4 root@187.4.213.4 fallback). Never touch ports 18080/18081/18765/18766/8080/8765/5432/9999/8317/3001 or apply-agent/job-automation sites.
- **IP pack:** new top-level `ip/` (design, language spec, contract/proof design, architecture, originality statement) + `ip/README.md` index. All Lattice code is original SLRB Labs work; Truss concepts only, no Truss code copied.

## 2026-12-07 ~01:40 CST — Phase 0: spec + fan-out
- Wrote `SPEC.md` (binding v0.1 spec: syntax, types, checkers, verifier, proofs, serve API, deploy).
- Spawned 2 parallel workstreams: (A) core front-end — lexer/parser/AST/diagnostics/formatter/minimal interpreter/CLI skeleton/pyproject/hello-world/tests; (E) IP pack + docs + README + site skeleton + agent skill.
- Next: integrate A+E, push Phase 1, then spawn checkers/interpreter, verifier/proofs, stdlib/examples/tests, then docs/site polish + VPS deploy + live verification.
- Test counts / live URLs: none yet — nothing claimed until run.
