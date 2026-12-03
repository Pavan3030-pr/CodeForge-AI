"""TLS gateway integration with the actual loopback FastAPI backend.

Requires nginx and openssl. Uses disposable secrets and a locally trusted
self-signed certificate; no network provider calls or production credentials.
"""
import base64
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import verify_deployment

REPO = Path(os.environ.get("CODEFORGE_TEST_RELEASE_ROOT",Path(__file__).resolve().parents[1])).resolve()


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(host_port, path, *, tls=None, headers=None, method="GET", body=None):
    cls = http.client.HTTPSConnection if tls else http.client.HTTPConnection
    kwargs = {"context": tls} if tls else {}
    conn = cls("localhost", host_port, timeout=8, **kwargs)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read()
    finally:
        conn.close()


def wait_for(check, process):
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Test service exited before readiness")
        try:
            if check():
                return
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(.1)
    raise RuntimeError("Test service did not become ready")


def main():
    with tempfile.TemporaryDirectory(prefix="codeforge-gateway-") as tmp:
        root = Path(tmp)
        web = root / "web"
        build=REPO/"frontend/dist"
        if os.environ.get("CODEFORGE_REQUIRE_BUILD")=="1":
            assert (build/"index.html").is_file(), "Production frontend build missing"
        if (build/"index.html").is_file():
            shutil.copytree(build,web)
        else:
            web.mkdir()
            (web / "index.html").write_text("<!doctype html><title>CodeForge gateway fixture</title>")
        (web / ".env").write_text("private fixture")
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost", "-keyout", str(key),
                        "-out", str(cert)], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        password, token = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        digest = subprocess.check_output(["openssl", "passwd", "-6", "-stdin"],
                                         input=password+"\n", text=True).strip()
        passwd = root / "operators.htpasswd"
        passwd.write_text("operator:"+digest+"\n")
        passwd.chmod(0o600)
        auth_file = root / "authorization.conf"
        auth_file.write_text('proxy_set_header Authorization "Bearer '+token+'";\n')
        auth_file.chmod(0o600)
        api_port, gateway_port = port(), port()
        while gateway_port == api_port:
            gateway_port = port()
        origin = f"https://localhost:{gateway_port}"
        template = (REPO / "deploy/nginx/codeforge.conf.example").read_text()
        for original, replacement in {
            "https://codeforge.example.com": origin,
            "codeforge.example.com": "localhost",
            "listen 443 ssl default_server;": f"listen 127.0.0.1:{gateway_port} ssl default_server;",
            "/etc/codeforge/tls/fullchain.pem": str(cert),
            "/etc/codeforge/tls/privkey.pem": str(key),
            "/etc/codeforge/operators.htpasswd": str(passwd),
            "/etc/codeforge/backend-authorization.conf": str(auth_file),
            "/srv/codeforge/web": str(web),
            "127.0.0.1:8000": f"127.0.0.1:{api_port}",
        }.items():
            template = template.replace(original, replacement)
        site = root / "site.conf"
        site.write_text(template)
        conf = root / "nginx.conf"
        conf.write_text(
            "worker_processes 1;\nmaster_process off;\ndaemon off;\n"
            f"pid {root}/nginx.pid;\nerror_log stderr warn;\nevents {{ worker_connections 128; }}\n"
            "http {\ninclude /etc/nginx/mime.types;\n"
            + "".join(f"{name}_temp_path {root}/{name};\n" for name in
                      ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"))
            + f"include {site};\n}}\n")
        subprocess.run(["nginx", "-p", str(root), "-c", str(conf), "-t"], check=True)
        env = {k:v for k,v in os.environ.items() if not k.startswith("CODEFORGE_")}
        env.update(PYTHONPATH=str(REPO/"backend"), CODEFORGE_OPERATOR_TOKEN=token, CODEFORGE_PUBLIC_ORIGIN=origin,
                   CODEFORGE_DB=str(root/"runs.sqlite3"), CODEFORGE_MODE="competition")
        launch=[sys.executable,str(REPO/"deploy/start_backend.py"),"--port",str(api_port)]
        for invalid in ({"CODEFORGE_OPERATOR_TOKEN":""},{"CODEFORGE_PUBLIC_ORIGIN":"http://localhost"},
                        {"CODEFORGE_DB":"relative.sqlite3"},{"CODEFORGE_MODE":"development"}):
            rejected=subprocess.run(launch,cwd=REPO/"backend",env={**env,**invalid},
                                    capture_output=True,timeout=10)
            assert rejected.returncode!=0 and token.encode() not in rejected.stderr
        root.chmod(0o755)
        rejected=subprocess.run(launch,cwd=REPO/"backend",env=env,capture_output=True,timeout=10)
        assert rejected.returncode!=0 and b"mode 0700" in rejected.stderr
        root.chmod(0o700)
        db=root/"runs.sqlite3"
        db.touch(mode=0o644)
        db.chmod(0o644)
        rejected=subprocess.run(launch,cwd=REPO/"backend",env=env,capture_output=True,timeout=10)
        assert rejected.returncode!=0 and b"private regular files" in rejected.stderr
        db.unlink()
        api = subprocess.Popen(launch,cwd=REPO/"backend",env=env)
        gateway = None
        try:
            wait_for(lambda: request(api_port,"/api/v1/health")[0]==401, api)
            duplicate=subprocess.run(launch,cwd=REPO/"backend",env=env,capture_output=True,timeout=10)
            assert duplicate.returncode!=0 and b"Another production worker" in duplicate.stderr
            gateway = subprocess.Popen(["nginx", "-p", str(root), "-c", str(conf)])
            tls = ssl.create_default_context(cafile=str(cert))
            wait_for(lambda: request(gateway_port,"/",tls=tls)[0]==401, gateway)
            basic = {"Authorization":"Basic "+base64.b64encode(
                ("operator:"+password).encode()).decode()}
            def get(path, **kwargs):
                return request(gateway_port,path,tls=tls,**kwargs)
            status, headers, _ = get("/")
            assert status == 401 and headers["www-authenticate"].startswith("Basic")
            assert get("/api/v1/health")[0] == 401
            assert get("/",headers={"Authorization":"Basic "+base64.b64encode(b"operator:wrong").decode()})[0] == 401
            status, headers, body = get("/",headers=basic)
            assert status == 200 and b"CodeForge" in body
            assert body==(web/"index.html").read_bytes()
            if (build/"index.html").is_file():
                references=re.findall(rb'(?:src|href)="(/assets/[^"]+)"',body)
                assert references, "No compiled frontend assets"
                # Fragments identify SVG symbols within an asset; browsers never
                # send them in HTTP requests. Verify each distinct file once.
                assets={}
                for raw in references:
                    asset, _, fragment=raw.decode().partition("#")
                    assert re.fullmatch(r"/assets/[a-zA-Z0-9_.-]+",asset), "Unexpected asset path"
                    assets.setdefault(asset,set())
                    if fragment:
                        assert asset.endswith(".svg") and re.fullmatch(r"[a-zA-Z0-9_-]+",fragment), "Unexpected asset fragment"
                        assets[asset].add(fragment)
                for asset, fragments in sorted(assets.items()):
                    assert get(asset)[0]==401
                    code,asset_headers,content=get(asset,headers=basic)
                    assert code==200 and content==(web/asset.lstrip("/")).read_bytes()
                    assert "text/html" not in asset_headers["content-type"]
                    if fragments:
                        assert "image/svg+xml" in asset_headers["content-type"]
                        for fragment in fragments:
                            assert ('<symbol id="'+fragment+'"').encode() in content, "Missing SVG symbol"
                print("PRODUCTION_FRONTEND_ASSETS_VERIFIED",len(assets))
            assert headers["cache-control"] == "no-store"
            assert headers["x-content-type-options"] == "nosniff"
            assert headers["x-frame-options"] == "DENY"
            assert headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
            assert headers["cross-origin-resource-policy"] == "same-origin"
            assert "frame-ancestors 'none'" in headers["content-security-policy"]
            assert "max-age=" in headers["strict-transport-security"]
            status, headers, body = get("/api/v1/health",headers=basic)
            assert status == 200 and json.loads(body)["mode"] == "competition"
            assert len(headers["x-request-id"]) == 32 and token.encode() not in body
            assert get("/api/v1/metrics",headers=basic)[0] == 200
            assert get("/api/v1/runs",method="POST",headers={**basic,"Origin":origin,
                       "Content-Type":"application/json"},body=b"{}")[0] == 422
            assert get("/api/v1/runs",method="POST",headers=basic,body=b"{}")[0] == 403
            assert get("/api/v1/runs",method="POST",headers={**basic,"Origin":"https://evil.example"},
                       body=b"{}")[0] == 403
            assert get("/api/v1/runs",method="POST",headers={**basic,"Origin":origin},
                       body=b"x"*16385)[0] == 413
            assert get("/api/v1/runs",method="DELETE",headers=basic)[0] == 403
            assert get("/docs",headers=basic)[0] == 404
            assert get("/api/unknown",headers=basic)[0] == 404
            assert get("/.env",headers=basic)[0] == 403
            assert get("/",headers={**basic,"Host":"evil.example"})[0] == 421
            if (build/"index.html").is_file():
                result=verify_deployment.check(origin,"operator",password,context=tls)
                assert result["gatewayVerified"] and result["modelCalls"]==0 and not result["providerConfigured"]
                print("DEPLOYMENT_SMOKE_VERIFIED authenticated_https=true model_calls=0")
            print("PRODUCTION_LAUNCHER_VERIFIED loopback=true single_worker_lock=true fail_closed=true")
            print("PRODUCTION_GATEWAY_VERIFIED tls=true authentication=true private_api=true origin_enforced=true body_limit=true security_headers=true")
        finally:
            for process in (gateway, api):
                if process is not None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    main()
