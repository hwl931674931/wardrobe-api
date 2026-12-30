"""SSRF 防护与流式安全图片下载（增强 CGNAT/云元数据/NAT64/6to4 阻断、Peer IP 复验与首块魔数嗅探）。

防护措施：
1. 强制 HTTPS 协议，禁止内嵌凭据（user:pass@host）和非 443 端口，限制 URL 长度、控制字符与非法主机名。
2. 支持 ALLOWED_IMAGE_HOSTS 域名白名单（精确匹配或 .suffix 后缀匹配）。
3. 对每个目标主机做 DNS 解析，逐一校验所有解析出的 IPv4/IPv6（含 IPv4-mapped IPv6）：
   阻断内网、环回、链路本地、CGNAT（100.64.0.0/10）、云元数据（169.254.169.254 / fd00:ec2::254）、
   NAT64（64:ff9b::/96）、6to4（2002::/16）、基准测试网段与保留/组播地址。
4. 关闭自动重定向，每跳手动重新校验协议、白名单和 DNS 解析 IP，限制最大跳数；
   连接建立后如网络流暴露对端 Peer IP，再次复验其必须为公网 IP（缓解 DNS Rebinding TOCTOU）。
5. 响应阶段拦截危险 MIME（HTML/SVG/JS/PDF），并在首个流式分块校验真实图片魔数（PNG/JPEG/WEBP），
   流式分块读取并强制上限（MAX_UPLOAD_BYTES），防止大响应导致容器 OOM。
"""
import asyncio
import ipaddress
import socket
from typing import Iterable, Tuple
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import HTTPException

from . import config
from .file_signature import detect_image_magic, is_safe_image_mime

MAX_URL_LENGTH = 2048
STREAM_CHUNK_SIZE = 65536

_EXTRA_BLOCKED_NETWORKS = (
    ipaddress.ip_network("100.64.0.0/10"),      # CGNAT (RFC 6598)
    ipaddress.ip_network("169.254.169.254/32"),  # Cloud IMDS metadata
    ipaddress.ip_network("192.0.0.0/24"),        # IETF protocol assignments
    ipaddress.ip_network("198.18.0.0/15"),       # Benchmarking
    ipaddress.ip_network("64:ff9b::/96"),        # NAT64 well-known prefix
    ipaddress.ip_network("64:ff9b:1::/48"),      # NAT64 local-use prefix
    ipaddress.ip_network("2002::/16"),           # 6to4 relay transition
    ipaddress.ip_network("100::/64"),            # IPv6 discard-only
    ipaddress.ip_network("fd00:ec2::254/128"),   # AWS IPv6 IMDS
)


def _is_public_ip(raw: str) -> bool:
    ip = ipaddress.ip_address(raw)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not (
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    ):
        return False
    for blocked in _EXTRA_BLOCKED_NETWORKS:
        if ip.version == blocked.version and ip in blocked:
            return False
    return True


def _host_allowed(hostname: str, allowlist: Iterable[str]) -> bool:
    host = hostname.lower().rstrip(".")
    rules = list(allowlist)
    if not rules:
        return True
    for rule in rules:
        if rule.startswith("."):
            suffix = rule[1:]
            if host == suffix or host.endswith(rule):
                return True
        elif host == rule:
            return True
    return False


def _resolve_host_ips(hostname: str, port: int) -> list:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0]:
            ips.append(sockaddr[0])
    return ips


def _verify_response_peer_ip(resp: httpx.Response) -> None:
    """Verify the actual connected socket peer IP when exposed by httpx (anti-DNS-rebinding)."""
    extensions = getattr(resp, "extensions", None)
    if not isinstance(extensions, dict):
        return
    net_stream = extensions.get("network_stream")
    if net_stream is None or not hasattr(net_stream, "get_extra_info"):
        return
    peer = net_stream.get_extra_info("peername")
    if isinstance(peer, tuple) and peer and isinstance(peer[0], str):
        try:
            if not _is_public_ip(peer[0]):
                raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不可访问"})
        except ValueError:
            raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不可访问"})


async def validate_image_url(image_url: str) -> str:
    """校验图片 URL 合法性并阻断 SSRF。校验通过返回规范化后的 URL。"""
    url = (image_url or "").strip()
    if not url or len(url) > MAX_URL_LENGTH:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址无效"})
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址格式非法"})
    if "\\" in url:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址格式非法"})

    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址必须是 https"})
    if parsed.username is not None or parsed.password is not None:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不允许包含认证信息"})
    try:
        port = parsed.port or 443
    except ValueError:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址端口无效"})
    if port != 443:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址仅允许使用 443 端口"})

    hostname = parsed.hostname.lower().rstrip(".")
    if not hostname or ".." in hostname:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址格式非法"})
    if not _host_allowed(hostname, config.ALLOWED_IMAGE_HOSTS):
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片域名不在允许范围内"})

    # 如果是字面量 IP 直接校验；否则做 DNS 解析并校验全部返回 IP
    try:
        ipaddress.ip_address(hostname)
        ips = [hostname]
    except ValueError:
        try:
            ips = await asyncio.to_thread(_resolve_host_ips, hostname, port)
        except OSError:
            raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不可解析"})

    if not ips:
        raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不可访问"})
    for ip_str in ips:
        try:
            if not _is_public_ip(ip_str):
                raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不可访问"})
        except ValueError:
            raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片地址不可访问"})

    return url


async def download_image_safely(image_url: str) -> Tuple[bytes, str, str]:
    """流式安全下载原图，逐跳校验重定向、Peer IP、MIME 与首块图片魔数并强制限制字节上限。

    返回 (image_bytes, mime, final_url)。
    """
    current_url = await validate_image_url(image_url)
    max_bytes = config.MAX_UPLOAD_BYTES
    max_redirects = max(0, config.MAX_REDIRECTS)

    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        for hop in range(max_redirects + 1):
            try:
                async with client.stream("GET", current_url) as resp:
                    _verify_response_peer_ip(resp)

                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location", "").strip()
                        if not location or hop >= max_redirects:
                            raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片重定向异常"})
                        next_url = urljoin(current_url, location)
                        current_url = await validate_image_url(next_url)
                        continue

                    if resp.status_code != 200:
                        raise HTTPException(400, detail={"code": "IMAGE_DOWNLOAD_FAILED", "message": "原图下载失败"})

                    raw_ct = resp.headers.get("content-type", "")
                    if not is_safe_image_mime(raw_ct):
                        raise HTTPException(400, detail={"code": "BAD_IMAGE", "message": "不支持的图片响应类型"})

                    content_length = resp.headers.get("content-length")
                    if content_length:
                        try:
                            if int(content_length) > max_bytes:
                                raise HTTPException(
                                    413,
                                    detail={"code": "FILE_TOO_LARGE", "message": f"文件超过 {max_bytes // 1024 // 1024} MB"},
                                )
                        except ValueError:
                            pass

                    buf = bytearray()
                    magic_checked = False
                    async for chunk in resp.aiter_bytes(STREAM_CHUNK_SIZE):
                        buf.extend(chunk)
                        if not magic_checked and len(buf) >= 12:
                            if detect_image_magic(bytes(buf[:16])) is None:
                                raise HTTPException(400, detail={"code": "BAD_IMAGE", "message": "文件头不是有效图片格式"})
                            magic_checked = True
                        if len(buf) > max_bytes:
                            raise HTTPException(
                                413,
                                detail={"code": "FILE_TOO_LARGE", "message": f"文件超过 {max_bytes // 1024 // 1024} MB"},
                            )

                    if len(buf) >= 12 and not magic_checked and detect_image_magic(bytes(buf[:16])) is None:
                        raise HTTPException(400, detail={"code": "BAD_IMAGE", "message": "文件头不是有效图片格式"})

                    mime = (raw_ct or "image/png").split(";")[0].strip().lower()
                    return bytes(buf), mime, current_url
            except HTTPException:
                raise
            except httpx.HTTPError:
                raise HTTPException(400, detail={"code": "IMAGE_DOWNLOAD_FAILED", "message": "原图下载失败"})

    raise HTTPException(400, detail={"code": "BAD_IMAGE_URL", "message": "图片重定向次数过多"})
