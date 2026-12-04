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

## Verified deployment bundle and host preflight

Production gateway CI now builds and checks the same-revision frontend and backend release archive. Download the `production-release-<commit>` artifact from the successful gateway run on main. The inner ZIP contains the compiled frontend, committed backend source and Harbor lock, launcher, gateway/service templates, preflight and release verifier. It contains no credentials or generated competition evidence. Verify the downloaded archive with the adjacent checksum (`sha256sum -c *.sha256`) and inspect the manifest before extracting into an empty staging directory. From a trusted copy of this repository, `python deploy/release_bundle.py verify /path/to/codeforge-<commit>.zip` additionally checks file inventory and hashes. Checksums detect corruption, not a malicious replacement of both archive and checksum; obtain them from the trusted CI run.

On a dedicated Linux VM, install Python 3.12, Git, Docker Engine with Compose, nginx, openssl and htpasswd using the OS/vendor instructions. Prefer x86_64 (the existing Linux integration CI architecture). ARM64 may be usable but the pinned base-image digest and full Harbor execution must be tested on that host. Recommended starting capacity: at least 2 CPUs, 4 GiB memory and 20 GiB free state/disk space; monitor Docker image storage separately. These are operational recommendations, not measured minimum capacity for every run. Both preflight scripts admit a dedicated nominal 4 GiB instance reporting at least 3584 MiB usable RAM (to account for kernel and firmware reservations). This is a capacity admission floor for serial execution, not proof of adequate memory under load. Keep other workloads off the VM; run the full credential-free Harbor smoke suite on the chosen host before deploying. If memory pressure, OOM or timeouts occur, stop and resize; never bypass isolation, change reward criteria or count a failed run as passed. The VM must not share unrelated workloads or secrets.

Copy the verified extracted backend/deploy release under `/opt/codeforge/releases/<commit>`, root-owned, and install its venv **at the final path** using Python 3.12 and the locked Harbor install commands from the README. Publish the extracted `frontend/dist` files as described above. Run the read-only preflight using the service account and its venv PATH, e.g.:

```sh
sudo -u codeforge env PATH=/opt/codeforge/current/backend/.venv/bin:/usr/local/bin:/usr/bin:/bin \
  /opt/codeforge/current/backend/.venv/bin/python /opt/codeforge/current/deploy/host_preflight.py
```

The preflight checks Linux, architecture, Python, CPU, memory, writable persistent state and available space, Git, Docker, Compose and Harbor version. It checks free-model configuration only if available in its environment, never calls an AI model, and emits no secrets. Credentials are not needed for the first host preflight. The authenticated readiness endpoint separately checks the environment of the running worker. Successful preflight does not replace actual Harbor smoke execution, host TLS validation, firewall and backup/restore verification.

Do not use a serverless function or an ephemeral free web service as the Harbor worker. An existing dedicated Linux VM is preferred; cloud free-tier VM capacity, hardware architecture, billing terms and availability must be confirmed before provisioning. No host has been created by this CI change.

## macOS local verification (separate from public deployment)

Harbor 0.25.0 intentionally rejects Docker engines that cannot support its no-network policy; Docker Desktop on macOS may fail the nftables kernel probe even when ordinary Linux containers work. See https://github.com/harbor-framework/harbor/issues/2593 and the pinned Harbor network-policy matrix README. Do not modify installed Harbor, change task network_mode to public, or bypass its capability validation. A dedicated compatible Docker runtime such as OrbStack, or a separate Linux Docker host, is required if the current engine fails.

On macOS with Python 3.12 and the locked backend environment already installed, set up OrbStack using its official installer (personal-use eligibility applies), then select the new empty context only for this invocation:

```sh
cd backend
.venv/bin/python scripts/local_verify.py --context orbstack
```

The runner checks the selected daemon, Linux containers, CPU/memory, Compose, Harbor 0.25.0's own egress-control kernel probe, and the exact pinned offline container before starting the real Harbor smoke fixture. It does not change the global Docker context, stop existing projects, prune volumes, or transmit any AI credentials. It rejects active unrelated containers on an explicitly selected context. Each full attempt uses a fresh work/local-verification/run-* directory; previous failures are never overwritten. Send only the printed result and smoke.log if a run fails. Do not migrate unrelated Docker Desktop projects into the dedicated verification runtime. The probe is only a prerequisite; full NOP/Oracle, repeatability, mutation and solver fixtures must pass before claiming local execution success.

Native Linux CI executes the runner's regression tests and its real host probes before the full Harbor fixture. macOS runtime compatibility must still be demonstrated on the actual laptop; neither native Linux CI nor the host probes alone establish a successful Mac run. Local verification is not public production deployment.

## Additional privacy and abuse controls

The production launcher refuses a state directory that is not service-owned mode 0700, unsafe database sidecars, or a nonprivate artifact root. Use a dedicated account and encrypted storage at the host level. The private API limits repeated invalid bearer credentials (12 per rolling 60 seconds, globally per process); valid credentials are never locked out. The internet-facing gateway still rate-limits requests by client address; enforce external firewall and authentication monitoring separately. Docker subprocesses use an explicit environment allowlist rather than inheriting provider and operator credentials. Artifact reads reject symlinked run/output/manifest paths.

For retention, stop the worker and run as the service account: `python deploy/purge_run.py --run-id RUN_ID` (dry run), then repeat with `--apply` only after confirming the selected terminal run can be discarded. The tool locks the same worker lock and deletes only that run's local artifacts and SQLite row, with secure_delete and WAL checkpoint. Do not purge competition evidence required for submission or an unresolved provider-account investigation. This is not physical secure erasure; encrypted storage, backup expiration and provider-side retention/deletion are separate obligations. It does not delete external copies. A partially interrupted deletion may be repeated while the database row remains. Keep backups private and use an explicit retention schedule.

## Encrypted database backup and recovery

Install the distribution's age CLI. Keep an age X25519 identity offline in a mode 0600 file inside a private directory; deploy only the public recipient to the backup operator. Stop the worker for a full consistent state backup. The database-only helper `python deploy/secure_backup.py backup /var/lib/codeforge/runs.sqlite3 /private/backups/db.age --recipient age1...` creates an authenticated encrypted snapshot and never overwrites existing output. To restore on a trusted recovery host use `python deploy/secure_backup.py restore /private/backups/db.age /private/recovery/new.sqlite3 --identity /private/keys/identity`. The helper verifies SQLite integrity before publication, does not print provider secrets, and refuses nonprivate source/target directories. Temporary plaintext snapshots are created in private directories on the source or restore filesystem, so those volumes must themselves be encrypted. The gateway CI exercises an actual age encryption/decryption, tamper rejection and database restore using disposable credentials. Artifacts are not included in the database backup; separately snapshot the matching competition-runs tree on encrypted storage while the worker is stopped, apply retention and validate evidence before restoring service. External firewall, disk encryption, off-host backup retention and independent penetration testing must be verified on the deployed host; no repository change alone establishes those guarantees.

## Encrypted competition artifact backup

Stop the production worker and keep it stopped throughout both database and artifact snapshots. As the service account, run `python deploy/artifact_backup.py backup /var/lib/codeforge /private/backups/artifacts.age --recipient age1...` with the same backup set as the encrypted SQLite snapshot. The helper acquires the worker lock, rejects links and special files, limits archives to 2 GiB of file data and 50,000 entries, and never overwrites an existing backup. Restore on a trusted recovery host with `python deploy/artifact_backup.py restore /private/backups/artifacts.age /private/recovery/competition-runs --identity /private/keys/identity`. Restore to a fresh directory only; verify matching run records and packages before switching service state. File permissions are private on restore; owner execute permission is preserved without restoring elevated or group/world modes. Plaintext staging requires encrypted disks. The archive is authenticated encryption, not sender identity attestation. Do not store keys inside the artifact tree. Backups retain rejected attempts and logs, so apply retention and never share them publicly. The worker lock covers the production launcher, not arbitrary manual CLI processes. Stop those separately. Larger collections require a separate encrypted filesystem snapshot procedure.

## Resource admission and production security preflight

The production API requires at least 10 GiB free on the artifact filesystem before scheduling a run; expensive API evidence verification is limited to one concurrent request and returns 429 with Retry-After when busy. These are admission controls, not a filesystem quota or volumetric DDoS protection. Configure host/container disk quotas, capacity monitoring and dedicated execution storage at deployment. Run `python deploy/host_preflight.py --require-security --require-provider` as the service account, with provider settings available privately. The security report checks state ownership/mode, database sidecars and age tools; it explicitly leaves disk encryption, firewall, public TLS, Docker host isolation, off-host retention and external penetration tests unverified. Perform those checks on the real host before opening ingress. No external host was provisioned by this change.

## Deployed HTTPS acceptance test

From a trusted machine, run `python deploy/verify_deployment.py https://your-domain` after installing the release and creating the private gateway login. The script prompts for the gateway password without placing it in shell history, verifies the normal public certificate chain and hostname, never follows redirects, tests anonymous access denial and authenticated compiled assets, checks the pinned competition API and rejects foreign/missing write origins. The only POST body is an invalid empty configuration; it cannot create a run. Add `--require-provider` after configuring your AI key privately in the backend environment. The script does not send an AI request, inspect host disk encryption or certify the live Docker runtime. Save the secret-free JSON as deployment evidence. The gateway CI uses the same verifier against a disposable local HTTPS service with a trusted test CA; production uses the system trust store.

## Safe release staging

After verifying the trusted CI checksum, stage the archive into a fresh commit-named directory instead of extracting over an existing installation:

```sh
# Run as the trusted release operator, with a protected releases parent already created.
python deploy/release_bundle.py stage /path/to/codeforge-COMMIT.zip --releases /opt/codeforge/releases --commit FULL_40_CHARACTER_COMMIT
```

The staging command checks the full commit, archive inventory, each SHA-256, private parent ownership and regular-file types. It refuses overwrites and does not alter the current release, Nginx, environment or persistent database. Install the virtual environment at the resulting final path, validate host prerequisites, and only activate during a controlled stopped-worker upgrade with matching backups. Gateway CI also starts the extracted release's backend and serves its compiled frontend over authenticated HTTPS, using isolated temporary credentials and state. This is a release-package smoke test, not a real-host deployment or a live Harbor run.


## M5 live generation verification on the existing Azure VM

Use a separate staged checkout of the verified revision, not the production
release symlink. No new VM, port, public endpoint, database or paid provider
is needed for this smoke. Confirm that no competition jobs are active and
do not start any during the smoke (the idle check is not a cross-process
scheduler lock). Build the four fixed adapter images on the dedicated host
from the matching checkout. Use the existing service account and private
EnvironmentFile with systemd-run, never print or copy provider credentials
into the terminal or ChatGPT. Use the existing production Python environment
for dependencies and set PYTHONPATH to the staged backend so the smoke runs
the intended revision. The staging checkout must be readable by codeforge.
Run the script first without --live to check image presence, existing
database activity, disk space and the named-free-provider configuration.
Then explicitly authorize --live to attempt one task per adapter, serially.
It writes mode-0600 evidence under a private directory inside the existing
state directory, not the production database. Send only the printed summaries,
not the complete evidence or environment file.

The smoke uses real inference and containers against controlled source
fixtures. It cannot certify arbitrary repository compatibility, semantic
novelty, durable checkpoint recovery, or an official competition package.
A rejected candidate is not a success; M5_LIVE_INCOMPLETE is intentional.
No automatic paid fallback, retry, or quota bypass is allowed. A prior
provider-only zero-cost probe does not satisfy this full-generation gate.

### Universal traceability adapter upgrade

The release manifest includes both approved sandbox Dockerfiles and runner sources.
Stage the four images from the verified release directory using revision-specific tags
before activation. Use the same build arguments as CI. While the worker is drained
and stopped, preserve the previous image IDs/tags for rollback, then retag the four
successfully built images to the configured local adapter names. Do not replace
running images or discard rollback images during staging. An old runner without
per-case observations remains compatible with aggregate validation, but cannot
produce a mapped trace. Rebuild and verify the images as part of the final
consolidated host upgrade, not as a separate production deployment.

### Persistent operational monitoring and recovery drill (M11)

During the final consolidated upgrade, create /var/lib/codeforge/monitor owned by codeforge:codeforge with mode 0700 before installing the packaged codeforge-monitor.service and codeforge-monitor.timer into /etc/systemd/system. Reload systemd and enable the timer only after the new release is active. The five-minute probe records a bounded private history (288 samples, approximately 24 hours at the intended cadence), service status, free disk, available memory and aggregate status of the latest 200 runs. Nonzero exit and degraded/recovered transitions are recorded in the systemd journal. No remote notification destination is configured; use your existing host alerting to watch failed monitor invocations and missing samples. A three-hour stale-run indication is advisory, not an automatic cancellation. Monitoring does not read provider secrets, call inference or expose a public endpoint. Timer installation and actual host monitoring are not proven by CI.

To verify an existing encrypted database/artifact backup pair, use the packaged restore_drill.py as the service account with --database, --artifacts, --identity and --scratch pointing to private files and a separate mode-0700 scratch directory. It decrypts into disposable storage, checks SQLite integrity and ensures restored artifact run directories belong to database runs. Never put the decryption identity in a public directory or application configuration. The drill does not activate a restored database or prove the snapshots were captured at the same instant. Perform paired backups while the worker is stopped and separately verify off-host retention and recovery procedures. The monitor history is deliberately excluded from task artifact backups.

## M12 — deployed-host security acceptance

After the final consolidated activation, run the following read-only audit from the root-owned verified release using the system Python (no provider environment is needed):

```sh
sudo /usr/bin/python3 /opt/codeforge/current/deploy/host_preflight.py --runtime-security-only
```

The audit requires Linux root, iproute2's `ss`, and systemd. It checks the root-owned non-writable configuration directory, exact 0600 root-owned regular environment/token files (no links), the 0640 root-owned gateway password file with the nginx worker group (default www-data; set `--nginx-group` if intentionally different), active effective systemd hardening settings, an actual IPv4 loopback-only API listener on port 8000, and no TCP listener on the conventional Docker daemon ports 2375/2376. It reads file metadata only; never prints credentials, raw listener or unit output, or calls inference. It exits nonzero if any mandatory check fails or a probe is unavailable. This does not identify which process owns the port or detect Docker on arbitrary ports. It does not establish Azure NSG/firewall rules, external reachability, disk encryption, external TLS, Docker isolation, off-host retention or penetration-test results. Keep those as distinct acceptance checks. Do not relax permissions or listener rules to obtain a green report; fix the host configuration. Run the ordinary service-account preflight and authenticated HTTPS verifier separately.
