#!/usr/bin/env python3
"""Lightweight terminal CLI and optional localhost HTTP wrapper for the Snusbase API.

Uses only the Python 3 standard library.
Requires the SNUSBASE_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

DEFAULT_BASE_URL = "https://api.snusbase.com"
DEFAULT_TIMEOUT = 15.0
MAX_REQUEST_BYTES = 1_048_576  # 1 MiB limit for local HTTP server bodies
LOCAL_HOST = "127.0.0.1"


class ApiError(Exception):
    """Structured error returned when an upstream or local request fails."""

    def __init__(self, status: int, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"error": self.message, "status": self.status}
        if self.detail is not None:
            payload["detail"] = self.detail
        return payload


def get_api_key() -> str:
    key = os.environ.get("SNUSBASE_API_KEY", "").strip()
    if not key:
        raise ApiError(
            status=400,
            message="Missing SNUSBASE_API_KEY environment variable.",
        )
    return key


def get_base_url() -> str:
    return os.environ.get("SNUSBASE_API_URL", DEFAULT_BASE_URL).rstrip("/")


def parse_csv_items(values: list[str] | None) -> list[str]:
    if not values:
        return []
    items: list[str] = []
    for raw in values:
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned:
                items.append(cleaned)
    return items


def snusbase_request(
    method: str,
    endpoint: str,
    api_key: str,
    payload: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> tuple[int, Any]:
    url = f"{get_base_url()}{endpoint}"
    headers = {
        "Auth": api_key,
        "Accept": "application/json",
        "User-Agent": "snusbase-cli/1.0",
    }

    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url=url, data=data, headers=headers, method=method)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
            status = resp.getcode()
    except urllib.error.HTTPError as err:
        raw_body = err.read().decode("utf-8", errors="replace")
        try:
            detail: Any = json.loads(raw_body) if raw_body else None
        except json.JSONDecodeError:
            detail = raw_body or None
        raise ApiError(
            status=err.code,
            message=f"Snusbase API returned HTTP {err.code}",
            detail=detail,
        ) from err
    except urllib.error.URLError as err:
        raise ApiError(
            status=502,
            message=f"Network error contacting Snusbase API: {err.reason}",
        ) from err
    except TimeoutError as err:
        raise ApiError(
            status=504,
            message=f"Request to Snusbase API timed out after {timeout}s.",
        ) from err

    if not raw_body.strip():
        return status, {}

    try:
        return status, json.loads(raw_body)
    except json.JSONDecodeError as err:
        raise ApiError(
            status=502,
            message="Snusbase API returned non-JSON response.",
            detail=raw_body[:500],
        ) from err


def format_json(data: Any, raw: bool = False) -> str:
    if raw:
        return json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return json.dumps(data, indent=2, ensure_ascii=False)


def make_handler(api_key: str, timeout: float) -> type[BaseHTTPRequestHandler]:
    post_routes = {
        "/search": "/data/search",
        "/ip-whois": "/tools/ip-whois",
        "/hash-lookup": "/tools/hash-lookup",
    }

    class LocalApiHandler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, body: Any) -> None:
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json(200, {"status": "ok"})
                return
            if self.path == "/stats":
                try:
                    status, data = snusbase_request(
                        "GET", "/data/stats", api_key=api_key, timeout=timeout
                    )
                    self._send_json(status, data)
                except ApiError as err:
                    self._send_json(err.status, err.to_dict())
                return
            self._send_json(404, {"error": "Not found", "routes": ["GET /health", "GET /stats", "POST /search", "POST /ip-whois", "POST /hash-lookup"]})

        def do_POST(self) -> None:
            upstream = post_routes.get(self.path)
            if not upstream:
                self._send_json(404, {"error": "Not found"})
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length header."})
                return

            if length <= 0 or length > MAX_REQUEST_BYTES:
                self._send_json(400, {"error": f"Request body must be between 1 and {MAX_REQUEST_BYTES} bytes."})
                return

            raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw_body)
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Request body must be valid JSON."})
                return

            if not isinstance(payload, dict):
                self._send_json(400, {"error": "JSON body must be an object."})
                return

            try:
                status, data = snusbase_request(
                    "POST", upstream, api_key=api_key, payload=payload, timeout=timeout
                )
                self._send_json(status, data)
            except ApiError as err:
                self._send_json(err.status, err.to_dict())

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write(f"[local-api] {self.address_string()} - {fmt % args}\n")

    return LocalApiHandler


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--raw",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Output compact single-line JSON (useful for piping to jq).",
    )
    common.add_argument(
        "--timeout",
        type=float,
        default=argparse.SUPPRESS,
        help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT}).",
    )

    parser = argparse.ArgumentParser(
        prog="snusbase_cli.py",
        description="Lightweight terminal interface for the Snusbase API.",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        default=False,
        help="Output compact single-line JSON (useful for piping to jq).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"HTTP timeout in seconds (default: {DEFAULT_TIMEOUT}).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    search_p = subparsers.add_parser(
        "search",
        parents=[common],
        help="Query POST /data/search.",
    )
    search_p.add_argument(
        "terms",
        nargs="+",
        help="One or more search terms.",
    )
    search_p.add_argument(
        "-t",
        "--type",
        dest="types",
        action="append",
        required=True,
        help="Search type(s), repeatable or comma-separated (e.g. email, username, lastip, hash, password, name, _domain).",
    )
    search_p.add_argument(
        "-w",
        "--wildcard",
        action="store_true",
        help="Enable wildcard matching.",
    )
    search_p.add_argument(
        "--tables",
        action="append",
        help="Optional table name(s) to restrict the search (repeatable or comma-separated).",
    )

    subparsers.add_parser(
        "stats",
        parents=[common],
        help="Query GET /data/stats.",
    )

    whois_p = subparsers.add_parser(
        "ip-whois",
        parents=[common],
        help="Query POST /tools/ip-whois.",
    )
    whois_p.add_argument(
        "terms",
        nargs="+",
        help="One or more IP addresses.",
    )

    hash_p = subparsers.add_parser(
        "hash-lookup",
        parents=[common],
        help="Query POST /tools/hash-lookup.",
    )
    hash_p.add_argument(
        "terms",
        nargs="+",
        help="One or more hashes or passwords.",
    )
    hash_p.add_argument(
        "-t",
        "--type",
        dest="types",
        action="append",
        default=None,
        help="Lookup type(s), repeatable or comma-separated (default: hash).",
    )

    serve_p = subparsers.add_parser(
        "serve",
        parents=[common],
        help=f"Start a localhost-only ({LOCAL_HOST}) HTTP API proxy.",
    )
    serve_p.add_argument(
        "-p",
        "--port",
        type=int,
        default=8000,
        help="Local port to bind on 127.0.0.1 (default: 8000).",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        api_key = get_api_key()

        if args.command == "serve":
            handler_cls = make_handler(api_key=api_key, timeout=args.timeout)
            server = HTTPServer((LOCAL_HOST, args.port), handler_cls)
            sys.stderr.write(
                f"Snusbase local API listening on http://{LOCAL_HOST}:{args.port} (Ctrl+C to stop)\n"
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                sys.stderr.write("\nShutting down.\n")
            finally:
                server.server_close()
            return 0

        if args.command == "stats":
            _, result = snusbase_request("GET", "/data/stats", api_key=api_key, timeout=args.timeout)
        elif args.command == "search":
            types = parse_csv_items(args.types)
            if not types:
                raise ApiError(400, "At least one search --type must be provided.")
            payload: dict[str, Any] = {"terms": args.terms, "types": types}
            if args.wildcard:
                payload["wildcard"] = True
            tables = parse_csv_items(args.tables)
            if tables:
                payload["tables"] = tables
            _, result = snusbase_request(
                "POST", "/data/search", api_key=api_key, payload=payload, timeout=args.timeout
            )
        elif args.command == "ip-whois":
            _, result = snusbase_request(
                "POST",
                "/tools/ip-whois",
                api_key=api_key,
                payload={"terms": args.terms},
                timeout=args.timeout,
            )
        elif args.command == "hash-lookup":
            types = parse_csv_items(args.types) or ["hash"]
            _, result = snusbase_request(
                "POST",
                "/tools/hash-lookup",
                api_key=api_key,
                payload={"terms": args.terms, "types": types},
                timeout=args.timeout,
            )
        else:
            raise ApiError(400, f"Unknown command: {args.command}")

        print(format_json(result, raw=args.raw))
        return 0

    except ApiError as err:
        print(format_json(err.to_dict(), raw=args.raw), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
