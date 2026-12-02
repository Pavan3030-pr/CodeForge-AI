"""Private API request boundary for a trusted single-operator gateway."""
import asyncio
from collections import deque
import threading
import time
import re
from urllib.parse import urlsplit
from starlette.responses import JSONResponse

LOCAL_ORIGINS=frozenset(
    f"http://{host}:{port}" for host in ("localhost","127.0.0.1") for port in (5173,8000,4173)
)
MAX_BODY=16*1024

def allowed_origins(public_origin, operator_token):
    if not public_origin:
        return LOCAL_ORIGINS
    try:
        parsed=urlsplit(public_origin)
        valid=(parsed.scheme=="https" and bool(parsed.hostname)
               and re.fullmatch(r"[a-z0-9.-]+",parsed.hostname) is not None
               and parsed.username is None and parsed.password is None
               and not parsed.path and not parsed.query and not parsed.fragment
               and public_origin=="https://"+parsed.netloc
               and (parsed.port is None or 1<=parsed.port<=65535))
    except ValueError:
        valid=False
    if not valid or not operator_token:
        raise ValueError("CODEFORGE_PUBLIC_ORIGIN requires an exact HTTPS origin and CODEFORGE_OPERATOR_TOKEN")
    return frozenset({public_origin})

class BodyLimit:
    """Buffer only small POST bodies before invoking any API handler.

    Rejects absent/ambiguous length, transfer encoding, oversized actual data,
    premature disconnects and stalled uploads. The gateway must independently
    limit request size/time and normalize HTTP framing.
    """
    def __init__(self,app,timeout=10):
        self.app=app
        self.timeout=timeout

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"]!="POST":
            await self.app(scope,receive,send)
            return
        lengths=[v for k,v in scope["headers"] if k.lower()==b"content-length"]
        encoded=any(k.lower()==b"transfer-encoding" for k,_ in scope["headers"])
        if encoded or len(lengths)!=1 or not re.fullmatch(rb"[0-9]{1,5}",lengths[0]) or int(lengths[0])>MAX_BODY:
            await JSONResponse({"detail":"Request length required; maximum 16 KiB"},status_code=413)(scope,receive,send)
            return
        declared=int(lengths[0])
        data=bytearray()
        async def collect():
            while True:
                message=await receive()
                if message["type"]!="http.request":
                    return 400
                chunk=message.get("body",b"")
                if len(data)+len(chunk)>MAX_BODY:
                    return 413
                data.extend(chunk)
                if not message.get("more_body",False):
                    return 0 if len(data)==declared else 400
        try:
            failure=await asyncio.wait_for(collect(),self.timeout)
        except TimeoutError:
            failure=408
        if failure:
            await JSONResponse({"detail":"Request body exceeds limit or has invalid framing"},status_code=failure)(scope,receive,send)
            return
        delivered=False
        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered=True
            return {"type":"http.request","body":bytes(data),"more_body":False}
        await self.app(scope,replay,send)

class AuthenticationFailures:
    """Bound failed-token responses globally; valid credentials never lock out."""
    def __init__(self, limit=12, window=60, clock=time.monotonic):
        self.events=deque(maxlen=limit)
        self.window=window
        self.clock=clock
        self.lock=threading.Lock()

    def allow_failure(self):
        with self.lock:
            now=self.clock()
            while self.events and now-self.events[0]>=self.window:
                self.events.popleft()
            if len(self.events)==self.events.maxlen:
                return False
            self.events.append(now)
            return True
