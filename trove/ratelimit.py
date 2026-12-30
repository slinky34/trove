"""Login throttling: too many failed attempts lock whoever made them out for a
while (in memory, per process).

Failures count against the visitor's address, and against the account *from that
address*, so a stranger guessing at your username locks themselves out and not
you. A far higher ceiling per account still stops guessing from many addresses."""

from __future__ import annotations

import ipaddress
import time
from collections import defaultdict, deque

from fastapi import HTTPException

WINDOW = 15 * 60  # seconds
MAX_FAILURES = 10
MAX_PER_ADDRESS = 30  # a household shares one address
MAX_PER_ACCOUNT = 200  # from everywhere together
MAX_KEYS = 20_000

_failures: dict[str, deque[float]] = defaultdict(deque)


def _most(key: str) -> int:
    return {"ip": MAX_PER_ADDRESS, "all": MAX_PER_ACCOUNT}.get(key.split(":", 1)[0], MAX_FAILURES)


def _recent(key: str) -> deque[float]:
    q = _failures.get(key)
    if q is None:
        return deque()
    cutoff = time.time() - WINDOW
    while q and q[0] < cutoff:
        q.popleft()
    if not q:
        _failures.pop(key, None)
    return q


def check(*keys: str) -> None:
    """Raise 429 if any key is locked out."""
    for key in keys:
        if key and len(_recent(key)) >= _most(key):
            raise HTTPException(429, "Too many failed sign-in attempts. Try again in 15 minutes.",
                                headers={"Retry-After": str(WINDOW)})


def _tidy() -> None:
    """Made-up names can't fill the memory, nor push out the counts that matter."""
    if len(_failures) < MAX_KEYS:
        return
    for key in list(_failures):
        _recent(key)
    extra = len(_failures) - MAX_KEYS * 3 // 4
    if extra > 0:
        for key in sorted(_failures, key=lambda k: (len(_failures[k]), _failures[k][-1]))[:extra]:
            del _failures[key]


def failed(*keys: str) -> None:
    _tidy()
    now = time.time()
    for key in keys:
        if key:
            _failures[key].append(now)


def succeeded(*keys: str) -> None:
    for key in keys:
        _failures.pop(key, None)


def _address(request) -> str:
    """Whoever is really asking. Behind a tunnel or reverse proxy the connection
    comes from a private address, and only then is the proxy's word believed: a
    direct caller from the internet can't claim to be someone else."""
    peer = request.client.host if request and request.client else "?"
    try:
        near = ipaddress.ip_address(peer).is_private
    except ValueError:
        return peer
    if near:
        said = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[-1]
        try:
            return str(ipaddress.ip_address(said.strip()))
        except ValueError:
            pass
    return peer


def client_ip(request) -> str:
    return f"ip:{_address(request)}"


def account_keys(kind: str, name: str, request) -> tuple[str, str, str]:
    """The keys for one try at one account: this address, this account from this
    address, and this account from anywhere."""
    name = name.lower()[:128]
    return client_ip(request), f"{kind}:{name}@{_address(request)}", f"all:{kind}:{name}"
