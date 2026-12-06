"""Explicit public HTTPS acquisition: pinned public IPs, no cookies or QR navigation."""

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx


class ImageError(ValueError):
    pass


def allowed_url(value, hosts):
    try:
        url = urlsplit(str(value))
        host = (url.hostname or "").lower()
        if (
            url.scheme != "https"
            or host not in hosts
            or url.username is not None
            or url.password is not None
            or url.port not in (None, 443)
            or url.fragment
            or len(str(value)) > 4096
        ):
            raise ValueError
    except ValueError as error:
        raise ImageError("image_url_not_allowed") from error
    return host


async def download_image(url, *, hosts, max_bytes, timeout=20):
    """Revalidate every redirect and pin DNS results through TLS SNI/Host."""
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
                for _ in range(4):
                    host = allowed_url(url, hosts)
                    addresses = await asyncio.to_thread(
                        socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM
                    )
                    ips = [item[4][0] for item in addresses]
                    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
                        raise ImageError("image_address_not_public")
                    pinned = httpx.URL(url).copy_with(host=ips[0])
                    async with client.stream(
                        "GET",
                        pinned,
                        headers={"Host": host, "Accept-Encoding": "identity"},
                        extensions={"sni_hostname": host},
                    ) as response:
                        if response.is_redirect:
                            location = response.headers.get("location")
                            if not location:
                                raise ImageError("image_redirect_invalid")
                            url = str(httpx.URL(url).join(location))
                            continue
                        if not response.is_success:
                            raise ImageError("image_download_failed")
                        if (
                            response.headers.get("content-encoding", "identity").lower()
                            != "identity"
                        ):
                            raise ImageError("compressed_image_response_not_allowed")
                        length = response.headers.get("content-length")
                        if length and (not length.isdecimal() or int(length) > max_bytes):
                            raise ImageError("image_too_large")
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                            if len(data) > max_bytes:
                                raise ImageError("image_too_large")
                        return bytes(data)
                raise ImageError("image_redirect_limit")
    except (httpx.HTTPError, OSError, TimeoutError) as error:
        raise ImageError("image_download_failed") from error
