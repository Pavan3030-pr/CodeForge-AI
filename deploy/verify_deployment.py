"""Verify a deployed CodeForge HTTPS gateway without executing or creating a run."""
import argparse
import base64
import getpass
import http.client
import json
import re
import ssl
from urllib.parse import urlsplit

MAX_RESPONSE=2*1024*1024

def endpoint(origin):
    url=urlsplit(origin)
    if (url.scheme!="https" or not url.hostname or url.username is not None or
        url.password is not None or url.path not in ("","/") or url.query or url.fragment or
        not re.fullmatch(r"[a-zA-Z0-9.-]+",url.hostname)):
        raise ValueError("Expected a single HTTPS gateway origin")
    return url.hostname,url.port or 443,f"https://{url.netloc}"

def check(origin,username,password,*,require_provider=False,context=None):
    host,port,canonical=endpoint(origin)
    if not username or ":" in username or not password or any(ord(c)<32 or ord(c)==127 for c in username+password):
        raise ValueError("Invalid gateway credentials")
    auth="Basic "+base64.b64encode((username+":"+password).encode()).decode("ascii")
    tls=context if context is not None else ssl.create_default_context()
    if not tls.check_hostname or tls.verify_mode!=ssl.CERT_REQUIRED:
        raise ValueError("TLS certificate and hostname verification are required")
    def request(path,*,authenticated=False,method="GET",extra=None,body=None):
        headers={"Accept":"application/json" if path.startswith("/api/") else "text/html"}
        if authenticated:
            headers["Authorization"]=auth
        headers.update(extra or {})
        conn=http.client.HTTPSConnection(host,port,context=tls,timeout=15)
        try:
            conn.request(method,path,body=body,headers=headers)
            res=conn.getresponse()
            data=res.read(MAX_RESPONSE+1)
            if len(data)>MAX_RESPONSE:
                raise ValueError("Gateway response exceeded verification size limit")
            return res.status,{key.lower():value for key,value in res.getheaders()},data
        finally:
            conn.close()
    def require(condition,label):
        if not condition:
            raise ValueError("Deployment check failed: "+label)
    def secure(headers):
        return (headers.get("cache-control")=="no-store" and
                headers.get("x-content-type-options")=="nosniff" and
                headers.get("x-frame-options")=="DENY" and
                headers.get("referrer-policy")=="no-referrer" and
                headers.get("cross-origin-resource-policy")=="same-origin" and
                "max-age=" in headers.get("strict-transport-security","") and
                "frame-ancestors 'none'" in headers.get("content-security-policy",""))
    status,headers,_=request("/")
    require(status==401 and headers.get("www-authenticate","").startswith("Basic"),"anonymous frontend access")
    require(request("/api/v1/health")[0]==401,"anonymous API access")
    status,headers,html=request("/",authenticated=True)
    require(status==200 and secure(headers) and b'data-prerendered="landing"' in html,"authenticated frontend and security headers")
    assets=re.findall(rb'(?:src|href)="(/assets/[a-zA-Z0-9_.-]+)"',html)
    require(bool(assets),"compiled frontend assets")
    # Check the entry script only: keep request count under the gateway burst limit.
    scripts=[path.decode("ascii") for path in assets if path.endswith(b".js")]
    require(bool(scripts),"compiled entry script")
    require(request(scripts[0])[0]==401,"anonymous compiled asset access")
    status,headers,asset=request(scripts[0],authenticated=True)
    require(status==200 and bool(asset) and "javascript" in headers.get("content-type",""),"compiled entry delivery")
    status,headers,data=request("/api/v1/health",authenticated=True)
    require(status==200 and secure(headers),"authenticated API and security headers")
    health=json.loads(data)
    require(isinstance(health,dict) and health.get("status")=="ok" and health.get("mode")=="competition"
            and health.get("adapter")=="click-harbor-0.25.0" and isinstance(health.get("providerConfigured"),bool),"competition backend health")
    require(not require_provider or health["providerConfigured"],"provider configuration")
    status,_,data=request("/api/v1/competition/config",authenticated=True)
    config=json.loads(data) if status==200 else {}
    require(isinstance(config,dict) and config.get("mode")=="competition" and
            config.get("ref")=="cf19179e8e2fd54c601378cec9e0d21bb12b6fb1","pinned competition contract")
    require(request("/docs",authenticated=True)[0]==404,"public docs disabled")
    # An empty JSON object cannot create a valid run. No provider requests are made.
    post={"authenticated":True,"method":"POST","body":b"{}"}
    require(request("/api/v1/runs",extra={"Content-Type":"application/json"},**post)[0]==403,"missing origin rejected")
    require(request("/api/v1/runs",extra={"Content-Type":"application/json","Origin":"https://invalid.example"},**post)[0]==403,"foreign origin rejected")
    require(request("/api/v1/runs",extra={"Content-Type":"application/json","Origin":canonical},**post)[0]==422,"same-origin validation")
    return {"gatewayVerified":True,"tlsVerified":True,"authenticationVerified":True,
            "frontendVerified":True,"apiVerified":True,"originEnforced":True,
            "providerConfigured":health["providerConfigured"],"modelCalls":0,
            "scope":"HTTPS gateway only; host isolation, firewall, disk encryption and live Harbor execution not verified"}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--username",default="operator")
    parser.add_argument("--require-provider",action="store_true")
    args=parser.parse_args()
    try:
        endpoint(args.origin)
        password=getpass.getpass("Gateway password: ")
        report=check(args.origin,args.username,password,require_provider=args.require_provider)
    except (ValueError,OSError,http.client.HTTPException):
        # No arbitrary remote response bodies, credentials or URLs in failure logs.
        print("Deployment verification failed. Check TLS, gateway configuration and readiness.")
        return 1
    print(json.dumps(report,indent=2))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
