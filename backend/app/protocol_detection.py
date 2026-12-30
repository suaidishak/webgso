"""Read-only discovery for plant endpoints. Never send stored credentials during discovery."""
import asyncio
from ipaddress import IPv6Address, ip_address
import json
import socket
from urllib.parse import urlsplit, urlunsplit

import httpx

from . import soap
from .poller import TLS_SERVER_NAMES

MAX_PROBE_BYTES = 1_048_576


class ProbeError(ValueError):
    pass


def _origin(url: str) -> tuple:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None or parsed.fragment:
        raise ProbeError("Enter a full HTTP(S) URL without credentials or fragments.")
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def classify(content: bytes, url: str, category: str) -> dict:
    try:
        body = json.loads(content)
    except (ValueError, RecursionError):
        body = None
    root = "MMFResponse" if category == "mmf" else "ForecastResponse"
    if isinstance(body, dict) and any(k.casefold() == root.casefold() for k in body):
        return {"protocol": "rest", "settings": {"protocol": "rest"}, "message": "REST JSON detected."}

    try:
        wsdl = soap.parse_wsdl(content)
    except soap.XmlError:
        if content.lstrip().startswith(b"<"):
            try:
                envelope = soap.parse(content)
            except soap.XmlError:
                envelope = None
            if envelope and envelope.local == "Envelope" and envelope.ns in (soap.NS_SOAP11, soap.NS_SOAP12):
                return {"protocol": "soap", "message": "SOAP envelope detected. Supply the WSDL or enter SOAP settings."}
        return {"protocol": None, "message": "Needs review. No matching REST data or SOAP WSDL was found."}

    options = [op for op in wsdl["operations"] if op["category"] == category]
    exact_names = {soap.DEFAULT_OPERATIONS[category].casefold(), category.casefold()}
    exact = [op for op in options if (op["operation"] or "").casefold() in exact_names]
    options = exact or options
    names = {op["operation"] for op in options}
    if len(names) != 1 or not wsdl["namespace"]:
        return {"protocol": "soap", "message": "SOAP WSDL detected. Choose the operation for this API manually."}

    for version in ("1.1", "1.2"):
        operation = next((op for op in options if op["soap_version"] == version), None)
        addresses = set()
        for entry in wsdl["addresses"]:
            address = entry["url"]
            if entry["soap_version"] != version:
                continue
            try:
                same_origin = _origin(address) == _origin(url) and len(address) <= 500
            except ValueError:
                same_origin = False
            if same_origin:
                addresses.add(address)
        if operation and len(addresses) == 1:
            return {"protocol": "soap", "settings": {
                "protocol": "soap", "url": addresses.pop(), "soap_version": version,
                "soap_operation": operation["operation"], "soap_action": operation["soap_action"] or "",
                "soap_namespace": wsdl["namespace"],
            }, "message": f"SOAP {version} detected. Review the settings before saving."}
    return {"protocol": "soap", "message": "SOAP WSDL detected. Confirm the service URL manually."}


async def _probe(client: httpx.AsyncClient, url: str) -> tuple[int, bytes]:
    scheme, host, port = _origin(url)
    resolved = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = [ip_address(info[4][0]) for info in resolved]
    addresses = [(ip.ipv4_mapped or ip) if isinstance(ip, IPv6Address) else ip for ip in addresses]
    if not addresses or any(not ip.is_global for ip in addresses):
        raise ProbeError("Needs review. Auto-detect only probes public endpoint addresses.")
    # Pin the DNS result used for this request. Leave hostname and TLS verification intact.
    ip = next((address for address in addresses if address.version == 4), addresses[0])
    authority = urlsplit(url).netloc
    host_for_tls = TLS_SERVER_NAMES.get(authority, host)
    pinned = httpx.URL(url).copy_with(host=str(ip))
    extensions = {"sni_hostname": host_for_tls} if scheme == "https" else {}
    async with client.stream("GET", pinned, headers={"Host": authority}, extensions=extensions) as response:
        if response.status_code != 200:
            return response.status_code, b""
        chunks = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=8192):
            chunks.extend(chunk)
            if len(chunks) > MAX_PROBE_BYTES:
                raise ProbeError("Needs review. The discovery response is larger than 1 MiB.")
        return response.status_code, bytes(chunks)


async def detect(url: str, category: str) -> dict:
    discovery_url = {
        soap.ENVISION_ERS_SOAP: soap.ENVISION_ERS_WSDL,
        soap.ENVISION_MAS_SOAP: soap.ENVISION_MAS_WSDL,
    }.get(url, url)
    async with asyncio.timeout(12):
        # Disable connection reuse so two virtual hosts on the same pinned IP cannot share a TLS connection.
        async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False,
                                     limits=httpx.Limits(max_keepalive_connections=0)) as client:
            status, data = await _probe(client, discovery_url)
            if status in (401, 403):
                return {"protocol": None, "message": f"Needs review. The server requires access (HTTP {status})."}
            if 300 <= status < 400:
                return {"protocol": None, "message": f"Needs review. Use the final endpoint URL (HTTP {status} redirect)."}
            result = classify(data, discovery_url, category)
            parsed = urlsplit(discovery_url)
            if "settings" not in result and not parsed.query and discovery_url == url:
                wsdl_url = urlunsplit(parsed._replace(query="wsdl"))
                fallback_status, fallback = await _probe(client, wsdl_url)
                if fallback_status == 200:
                    fallback_result = classify(fallback, wsdl_url, category)
                    if fallback_result["protocol"] is not None:
                        result = fallback_result
            return result
