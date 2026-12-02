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
