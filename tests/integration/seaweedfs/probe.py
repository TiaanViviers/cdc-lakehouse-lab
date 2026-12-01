"""Exercise the lab's fixed path-style S3 endpoint with bounded SigV4 requests."""

from base64 import b64encode
from datetime import datetime, timezone
import hashlib
import hmac
from http.client import HTTPConnection
import json
from pathlib import Path
import resource
import socket
import sys
from urllib.parse import quote
from xml.etree import ElementTree as XML

from credentials import LAKE, SIBLING

HOST = "object-store"
PORT = 8333
MIB = 1024 * 1024
MAX_BODY = 6 * MIB
SMALL = bytes(range(256)) * 16
PARTS = (bytes(range(256)) * (5 * MIB // 256), b"multipart-tail\x00\xff" * 64)
CONTROL = b"sibling-bucket-denial-control\n"
SMALL_KEY = "api/small.bin"
MULTI_KEY = "api/multipart.bin"
ABORT_KEY = "api/abort.bin"
CONTROL_KEY = "api/control.bin"
LIST = {"list-type": "2", "prefix": "api/", "max-keys": "10"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sign(method, path, query, headers, credential):
    access_key, secret_key = credential["accessKey"], credential["secretKey"]
    now = datetime.now(timezone.utc)
    date = now.strftime("%Y%m%d")
    headers["x-amz-date"] = now.strftime("%Y%m%dT%H%M%SZ")
    signed_names = ";".join(sorted(headers))
    canonical_headers = "".join(f"{key}:{headers[key]}\n" for key in sorted(headers))
    canonical = "\n".join((method, path, query, canonical_headers, signed_names,
                           headers["x-amz-content-sha256"]))
    scope = f"{date}/us-east-1/s3/aws4_request"
    to_sign = "\n".join(("AWS4-HMAC-SHA256", headers["x-amz-date"], scope,
                         sha(canonical.encode())))
    key = ("AWS4" + secret_key).encode()
    for component in (date, "us-east-1", "s3", "aws4_request"):
        key = hmac.digest(key, component.encode(), "sha256")
    signature = hmac.digest(key, to_sign.encode(), "sha256").hex()
    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope},"
        f"SignedHeaders={signed_names},Signature={signature}"
    )


def request(label, credential, method, bucket, key="", *, status=200, code=None,
            query=None, body=b"", headers=None):
    require(len(body) <= MAX_BODY, "request body limit exceeded")
    path = quote(f"/{bucket}" + (f"/{key}" if key else ""), safe="/")
    items = sorted((quote(k, safe=""), quote(v, safe="")) for k, v in (query or {}).items())
    canonical_query = "&".join(f"{k}={v}" for k, v in items)
    target = f"{path}?{canonical_query}" if items else path
    values = {"host": f"{HOST}:{PORT}", "x-amz-content-sha256": sha(body), **(headers or {})}
    if credential:
        sign(method, path, canonical_query, values, credential)
    connection = HTTPConnection(HOST, PORT, timeout=12)
    try:
        connection.request(method, target, body=body, headers=values)
        response = connection.getresponse()
        payload = response.read(MAX_BODY + 1)
        require(len(payload) <= MAX_BODY, "response body limit exceeded")
        actual_code = None
        if response.status >= 400:
            actual_code = xml(payload).findtext("Code")
        print(f"{label}: HTTP {response.status}" + (f" {actual_code}" if actual_code else ""),
              flush=True)
        require((response.status, actual_code) == (status, code), f"{label}: unexpected result")
        return payload, response.headers
    finally:
        connection.close()


def xml(data):
    root = XML.fromstring(data)
    for element in root.iter():
        element.tag = element.tag.split("}", 1)[-1]
    return root


def put(label, credential, bucket, key, data, query=None):
    md5 = hashlib.md5(data, usedforsecurity=False)
    _, headers = request(label, credential, "PUT", bucket, key, query=query, body=data,
                         headers={"content-md5": b64encode(md5.digest()).decode()})
    etag = headers.get("ETag", "")
    require(etag.strip('"') == md5.hexdigest(), f"{label}: payload MD5 differs from ETag")
    print(f"{label}: bytes={len(data)} md5={md5.hexdigest()}", flush=True)
    return etag


def get(label, credential, bucket, key, expected):
    data, _ = request(label, credential, "GET", bucket, key)
    require(data == expected, f"{label}: incorrect bytes")
    print(f"{label}: bytes={len(data)} sha256={sha(data)}", flush=True)


def list_keys(reader, expected):
    payload, _ = request("list lake prefix", reader, "GET", LAKE, query=LIST)
    root = xml(payload)
    keys = [element.text for element in root.findall("Contents/Key")]
    require(root.findtext("IsTruncated") == "false" and keys == sorted(expected),
            "lake listing differs from expected complete key set")
    print(f"lake listing: {keys}", flush=True)


def abort_state(reader, writer, upload=None):
    request("aborted key", reader, "GET", LAKE, ABORT_KEY, status=404, code="NoSuchKey")
    if upload:
        request("aborted upload ID", writer, "GET", LAKE, ABORT_KEY,
                query=upload, status=404, code="NoSuchUpload")
    payload, _ = request("list active uploads", writer, "GET", LAKE, query={"uploads": ""})
    require(not xml(payload).findall("Upload"), "unexpected active multipart upload")


def upload_id(writer, key):
    payload, _ = request(f"initiate {key}", writer, "POST", LAKE, key, query={"uploads": ""})
    upload = xml(payload).findtext("UploadId")
    require(upload, "missing upload ID")
    return {"uploadId": upload}


def multipart(writer):
    upload = upload_id(writer, MULTI_KEY)
    completion = XML.Element("CompleteMultipartUpload")
    for number, data in enumerate(PARTS, 1):
        etag = put(f"upload part {number}", writer, LAKE, MULTI_KEY, data,
                   {**upload, "partNumber": str(number)})
        part = XML.SubElement(completion, "Part")
        XML.SubElement(part, "PartNumber").text = str(number)
        XML.SubElement(part, "ETag").text = etag
    payload, _ = request("complete multipart", writer, "POST", LAKE, MULTI_KEY,
                         query=upload, body=XML.tostring(completion),
                         headers={"content-type": "application/xml"})
    require(xml(payload).tag == "CompleteMultipartUploadResult", "multipart completion returned an error")

    upload = upload_id(writer, ABORT_KEY)
    put("upload part to abort", writer, LAKE, ABORT_KEY, PARTS[0], {**upload, "partNumber": "1"})
    request("abort multipart", writer, "DELETE", LAKE, ABORT_KEY, query=upload, status=204)
    return upload


def verify(reader, writer):
    get("read small", reader, LAKE, SMALL_KEY, SMALL)
    data, headers = request("read range", reader, "GET", LAKE, SMALL_KEY, status=206,
                            headers={"range": "bytes=250-279"})
    content_range = headers.get("Content-Range")
    require(content_range == "bytes 250-279/4096" and data == SMALL[250:280],
            "wrong Content-Range or range bytes")
    print(f"range: {content_range} bytes={data.hex()}", flush=True)
    get("read multipart", reader, LAKE, MULTI_KEY, b"".join(PARTS))
    list_keys(reader, [SMALL_KEY, MULTI_KEY])


def denied(reader, writer):
    bad_signature = {**reader, "secretKey": "bad-signature-control"}
    unknown_key = {**reader, "accessKey": "unknown-access-key-control"}
    for label, credential, code in (
        ("invalid signature", bad_signature, "SignatureDoesNotMatch"),
        ("unknown key", unknown_key, "InvalidAccessKeyId"),
        ("anonymous read", None, "AccessDenied"),
    ):
        request(label, credential, "GET", LAKE, SMALL_KEY, status=403, code=code)
    request("anonymous write", None, "PUT", LAKE, SMALL_KEY, body=b"denied",
            status=403, code="AccessDenied")
    request("reader overwrite", reader, "PUT", LAKE, SMALL_KEY, body=b"denied",
            status=403, code="AccessDenied")
    request("reader delete", reader, "DELETE", LAKE, SMALL_KEY, status=403, code="AccessDenied")
    for role, credential in (("reader", reader), ("writer", writer)):
        request(f"{role} sibling read", credential, "GET", SIBLING, CONTROL_KEY,
                status=403, code="AccessDenied")
        request(f"{role} sibling list", credential, "GET", SIBLING, query=LIST,
                status=403, code="AccessDenied")
        request(f"{role} sibling write", credential, "PUT", SIBLING, CONTROL_KEY, body=b"denied",
                status=403, code="AccessDenied")


def private_ports():
    # Positive S3 requests follow in this same peer. Probe every assigned address.
    addresses = socket.getaddrinfo(HOST, PORT, type=socket.SOCK_STREAM)
    require({item[0] for item in addresses} == {socket.AF_INET, socket.AF_INET6},
            "expected dual-stack DNS records")
    ports = (8080, 8888, 9333, 18080, 18333, 18888, 19333, 8181, 9101)
    for family, kind, proto, _, address in addresses:
        observations = []
        for port in ports:
            with socket.socket(family, kind, proto) as peer:
                peer.settimeout(0.5)
                try:
                    peer.connect((address[0], port, *address[2:]))
                except (ConnectionRefusedError, TimeoutError) as error:
                    observations.append(f"{port}={type(error).__name__}")
                else:
                    raise RuntimeError(f"private port {port} reachable over {family.name}")
        print(f"{family.name} private ports: {' '.join(observations)}", flush=True)


def peer_limits(mode):
    cgroup = Path("/sys/fs/cgroup")
    for name, expected in (("memory.max", "100663296"), ("memory.swap.max", "0"),
                           ("cpu.max", "50000 100000"), ("pids.max", "32")):
        actual = (cgroup / name).read_text().strip()
        require(actual == expected, f"wrong peer cgroup {name}")
        if mode == "exercise":
            print(f"peer {name}={actual}", flush=True)
    require(resource.getrlimit(resource.RLIMIT_NOFILE) == (64, 64), "wrong peer FD limit")


def main(mode):
    config = json.load(sys.stdin)
    accounts = {identity["name"]: identity["credentials"][0] for identity in config["identities"]}
    reader, writer = accounts["lake-reader"], accounts["lake-writer"]
    bootstrap = accounts.get("lake-bootstrap")
    if mode == "bootstrap":
        private_ports()
        for bucket in (LAKE, SIBLING):
            request(f"create {bucket}", bootstrap, "PUT", bucket)
        request("bootstrap third bucket", bootstrap, "PUT", "lab-unapproved",
                status=403, code="AccessDenied")
        put("seed sibling control", bootstrap, SIBLING, CONTROL_KEY, CONTROL)
        get("confirm sibling control", bootstrap, SIBLING, CONTROL_KEY, CONTROL)
    elif mode == "exercise":
        put("put small", writer, LAKE, SMALL_KEY, SMALL)
        upload = multipart(writer)
        denied(reader, writer)
        verify(reader, writer)
        abort_state(reader, writer, upload)
    elif mode == "control":
        get("sibling after denied writes", bootstrap, SIBLING, CONTROL_KEY, CONTROL)
    elif mode == "persisted":
        private_ports()
        request("retired bootstrap", bootstrap, "GET", SIBLING, CONTROL_KEY,
                status=403, code="InvalidAccessKeyId")
        denied(reader, writer)
        verify(reader, writer)
        abort_state(reader, writer)
    else:
        raise ValueError("unknown probe stage")


if __name__ == "__main__":
    peer_limits(sys.argv[1])
    main(sys.argv[1])
