import ipaddress
import socket
import threading
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests


_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 5
_MAX_RESPONSE_BYTES = 2_000_000
_ROBOTS_MAX_BYTES = 500_000
_ROBOTS_CACHE_SECONDS = 600
_DEFAULT_REQUEST_INTERVAL = 1.0
_RATE_LIMIT_LOCK = threading.Lock()
_ROBOTS_CACHE_LOCK = threading.Lock()
_LAST_REQUEST_AT: dict[str, float] = {}
_ROBOTS_CACHE: dict[str, tuple[float, RobotFileParser, float]] = {}
_DEFAULT_USER_AGENT = "LeadScoutAI"


def validate_public_http_url(url: str) -> str:
    if not isinstance(url, str):
        raise ValueError("Website URL is required.")
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Website URL must use http or https.")
    if parsed.username or parsed.password:
        raise ValueError("Website URLs must not contain credentials.")

    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise ValueError("Local and loopback hosts are not allowed.")

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    if literal_ip is not None and not literal_ip.is_global:
        raise ValueError("Private and local network hosts are not allowed.")

    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, None)}
    except socket.gaierror as error:
        raise ValueError("Website hostname could not be resolved.") from error

    if not addresses:
        raise ValueError("Website hostname did not resolve to an address.")

    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if not ip.is_global:
            raise ValueError("Private and local network hosts are not allowed.")
    return parsed.geturl()


def _verify_public_peer(response) -> None:
    try:
        peer_address = response.raw._connection.sock.getpeername()[0]
        peer = ipaddress.ip_address(peer_address)
    except (AttributeError, IndexError, OSError, ValueError) as error:
        raise ValueError("Could not verify the website's remote address.") from error
    if not peer.is_global:
        raise ValueError("Website connection resolved to a private or local address.")


def _respect_request_interval(host: str, interval: float) -> None:
    with _RATE_LIMIT_LOCK:
        now = time.monotonic()
        next_allowed = _LAST_REQUEST_AT.get(host, now)
        wait = max(0.0, next_allowed - now)
        _LAST_REQUEST_AT[host] = now + wait + interval
    if wait:
        time.sleep(wait)


def _user_agent_token(headers: dict | None) -> str:
    for name, value in (headers or {}).items():
        if name.lower() == "user-agent":
            return value.split("/", 1)[0].split()[0]
    return _DEFAULT_USER_AGENT


def _robots_cache_key(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    return origin, origin + "/robots.txt"


def _robots_policy(url: str, user_agent: str) -> tuple[RobotFileParser, float]:
    cache_key, robots_url = _robots_cache_key(url)
    now = time.monotonic()
    with _ROBOTS_CACHE_LOCK:
        cached = _ROBOTS_CACHE.get(cache_key)
        if cached and now - cached[0] < _ROBOTS_CACHE_SECONDS:
            return cached[1], cached[2]

    parser = RobotFileParser()
    try:
        response = _fetch_response(
            robots_url,
            timeout=10,
            headers={"User-Agent": user_agent},
            max_bytes=_ROBOTS_MAX_BYTES,
            check_robots=False,
            user_agent=user_agent,
        )
        parser.parse(response.text.splitlines())
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else None
        if status in {404, 410}:
            parser.parse([])
        elif status in {401, 403}:
            parser.parse(["User-agent: *", "Disallow: /"])
        else:
            raise

    crawl_delay = parser.crawl_delay(user_agent) or 0
    request_rate = parser.request_rate(user_agent)
    rate_interval = (
        request_rate.seconds / request_rate.requests
        if request_rate and request_rate.requests
        else 0
    )
    interval = max(_DEFAULT_REQUEST_INTERVAL, float(crawl_delay), rate_interval)
    cached_value = (now, parser, interval)
    with _ROBOTS_CACHE_LOCK:
        _ROBOTS_CACHE[cache_key] = cached_value
    return parser, interval


def _fetch_response(
    url: str,
    *,
    timeout: int,
    headers: dict | None,
    max_bytes: int,
    check_robots: bool,
    user_agent: str,
):
    current_url = url
    for redirect_count in range(_MAX_REDIRECTS + 1):
        current_url = validate_public_http_url(current_url)
        parsed = urlparse(current_url)
        interval = _DEFAULT_REQUEST_INTERVAL
        if check_robots:
            parser, interval = _robots_policy(current_url, user_agent)
            if not parser.can_fetch(user_agent, current_url):
                raise ValueError(
                    f"Website access is disallowed by robots.txt: {current_url}"
                )
        _respect_request_interval(parsed.netloc.lower(), interval)
        response = requests.get(
            current_url,
            timeout=timeout,
            headers=headers or {},
            allow_redirects=False,
            stream=True,
        )

        try:
            _verify_public_peer(response)
        except ValueError:
            response.close()
            raise

        if response.status_code in _REDIRECT_STATUSES:
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise ValueError("Website returned a redirect without a destination.")
            if redirect_count == _MAX_REDIRECTS:
                raise ValueError("Website exceeded the maximum number of redirects.")
            current_url = urljoin(current_url, location)
            continue

        try:
            response.raise_for_status()
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > max_bytes:
                raise ValueError("Website response exceeded the maximum size.")

            content = bytearray()
            for chunk in response.iter_content(chunk_size=65536):
                content.extend(chunk)
                if len(content) > max_bytes:
                    raise ValueError("Website response exceeded the maximum size.")
            response._content = bytes(content)
            response._content_consumed = True
            return response
        except (requests.RequestException, ValueError):
            response.close()
            raise

    raise ValueError("Website exceeded the maximum number of redirects.")


def fetch_public_response(
    url: str,
    *,
    timeout: int = 10,
    headers: dict | None = None,
    max_bytes: int = _MAX_RESPONSE_BYTES,
):
    """Fetch a bounded public response while honoring robots.txt and host pacing."""
    user_agent = _user_agent_token(headers)
    return _fetch_response(
        url,
        timeout=timeout,
        headers=headers,
        max_bytes=max_bytes,
        check_robots=True,
        user_agent=user_agent,
    )
