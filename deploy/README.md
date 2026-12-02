# Production gateway — single trusted operator

This is a deployment **template**, not a provisioned public service. The chosen architecture serves the compiled React application and API at one HTTPS origin. Harbor and Docker remain on a dedicated Linux execution host; never expose the Docker socket or the API directly to the internet.

## Prerequisites

- Dedicated Linux host with Git, Python 3.12, Node 22.12+, Docker and the locked Harbor dependencies.
- Nginx and a valid TLS certificate for your own DNS name.
- Private backend operator token (32–256 URL-safe characters) and separate gateway login password.
- Persistent storage for the database and competition artifacts.

## Gateway configuration

1. Build the frontend with `cd frontend && npm ci && npm run build`. Publish **only** the contents of `dist/` into `/srv/codeforge/web`, readable by nginx and not writable by its workers.
2. Copy `nginx/codeforge.conf.example` to `/etc/nginx/conf.d/codeforge.conf`. Replace the example hostname everywhere with your DNS name. Install the TLS certificate and private key at the configured paths (or adjust those paths). Use a dedicated nginx instance; remove conflicting default servers. Do not expose a plaintext login endpoint.
3. Create a password file outside the web root with `htpasswd -cB /etc/codeforge/operators.htpasswd operator`. Enter a strong password interactively. Keep the file root-owned and readable only by the nginx worker group (typically `www-data`, mode 0640). Do not use `-b` or put credentials in shell arguments.
4. Set `CODEFORGE_OPERATOR_TOKEN` in the backend service's private environment. As root, create `/etc/codeforge/backend-authorization.conf` (mode 0600) containing only `proxy_set_header Authorization "Bearer YOUR_BACKEND_OPERATOR_TOKEN";`, using the exact token from the backend service. Replace the placeholder privately; never commit the token. The nginx master must be able to read this file. Do not publish output of `nginx -T`, which expands the secret include.
5. Set `CODEFORGE_PUBLIC_ORIGIN=https://your-domain` on the backend. Run the backend with one worker on `127.0.0.1:8000` and disable raw Uvicorn access logs. Keep provider keys in the backend environment only.
6. Validate `sudo nginx -t` and reload nginx. Use the HTTPS URL; the browser prompts for gateway credentials. Confirm authenticated health and readiness, then test the complete user workflow. Share gateway credentials privately with authorized judges if needed.

## Boundaries

All static assets and API calls require gateway authentication. Nginx replaces incoming Basic credentials with the server-side Bearer token; POST requests require the exact HTTPS Origin. The template applies request limits, TLS, security headers, and a restricted API proxy. It deliberately uses browser-managed HTTP Basic authentication for a single trusted operator; it is not multi-user accounts, RBAC, or a custom session/logout system. Rotate gateway credentials when access is no longer needed. Disable password reuse. Host firewall, certificate renewal, encrypted off-host backups, rate-limit tuning and log retention remain deployment operations. Nginx error logs may contain request paths or usernames; restrict access and never put secrets in URLs.

Run `python deploy/test_gateway.py` from the repository root after installing backend dependencies and nginx/openssl. The test uses a disposable certificate, credentials, static fixture and actual FastAPI backend. It does not perform any model calls or prove production-host security.

## Linux service and release layout
Use the dedicated-VM systemd template at `systemd/codeforge.service`. Provision a service account named `codeforge` with a private state directory, and give it Docker access **only on a disposable, isolated execution VM**. Membership in the Docker group is effectively root-equivalent; the systemd restrictions are defense in depth, not a security boundary against a compromised Docker daemon or hostile host code. Keep unrelated workloads and secrets off that VM.

- `/opt/codeforge/releases/<commit>/`: immutable, root-owned checkout with its own backend virtual environment; build with Python 3.12 and the locked Harbor requirements in the README. Link `/opt/codeforge/current` to the chosen release. Do not move an installed virtual environment after creation.
- `/srv/codeforge/web/`: frontend build contents, root-owned; publish matching assets from the same revision. Keep old hashed assets during an upgrade until clients have reloaded.
- `/var/lib/codeforge/`: mode 0700, owned by the service account, persistent SQLite database and competition-runs. Do not store releases or credentials here.
- `/etc/codeforge/backend.env`: copy `backend.env.example`, set the actual HTTPS origin and token privately, root-owned mode 0600. The provider configuration can be absent for credential-free readiness and UI testing. The service refuses to start without the operator boundary configured. The launcher binds to loopback, enforces a single worker, locks the state directory and disables proxy trust and raw access logs.

Install the unit in `/etc/systemd/system/codeforge.service`, run `sudo systemctl daemon-reload` and `sudo systemctl enable --now codeforge`. Review `sudo systemctl status codeforge` and the restricted journal. Check the gateway using the authenticated browser; readiness reports missing provider configuration without calling a model.

Before upgrading, drain or cancel active runs, stop the service, snapshot the SQLite database and artifact tree together, then switch the release symlink and web build. Restart and verify. For rollback, stop the service before restoring a matching database/artifact snapshot and release; never run two releases against the same state. Set explicit VM resource quotas and disk monitoring. The systemd template, service permissions and actual recovery must still be verified on the chosen host. The CI launcher test uses a temporary state directory and tests fail-closed settings, duplicate-worker rejection, and compiled frontend delivery over HTTPS; it does not install a system service or launch live Harbor tasks.

The frontend's public source explorer uses the GitHub API directly. The gateway CSP permits connections to the same origin and https://api.github.com only; provider endpoints and private backend tokens remain server-side.
