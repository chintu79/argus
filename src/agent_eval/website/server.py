"""Local HTTP server and static exporter for ARGUS public website."""

from __future__ import annotations

import logging
import mimetypes
import secrets
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agent_eval.website.builder import build_website_html

logger = logging.getLogger(__name__)


def export_static_website(
    target_dir: str | Path = "docs",
    experiment_dir: str | Path | None = None,
) -> Path:
    """Export the standalone ARGUS website to a target directory.

    Generates index.html with all assets and figures self-contained.

    Args:
        target_dir: Directory to save index.html (default: docs/)
        experiment_dir: Path to experiment artifacts (default: artifacts/experiments/EXP001)

    Returns:
        Path to the generated index.html file.
    """
    out_dir = Path(target_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Generate standalone HTML with embedded figures
    html_content = build_website_html(experiment_dir=experiment_dir, embed_figures=True)

    out_file = out_dir / "index.html"
    out_file.write_text(html_content, encoding="utf-8")
    logger.info(f"ARGUS website exported to: {out_file.resolve()}")

    # Export interactive judge demonstration console
    from agent_eval.viewer.judge_console import generate_judge_console_html
    judge_file = out_dir / "judge.html"
    judge_file.write_text(generate_judge_console_html(), encoding="utf-8")
    logger.info(f"ARGUS judge console exported to: {judge_file.resolve()}")

    # Export 1-page executive judge handout
    from agent_eval.viewer.handout import generate_judge_handout_html
    handout_file = out_dir / "handout.html"
    handout_file.write_text(generate_judge_handout_html(), encoding="utf-8")
    logger.info(f"ARGUS judge handout exported to: {handout_file.resolve()}")

    return out_file


class WebsiteRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for serving the ARGUS research website."""

    experiment_dir: Path | None = None
    auth_token: str | None = None

    def log_message(self, format: str, *args: object) -> None:
        """Suppress default HTTP server stderr noise."""

    def do_GET(self) -> None:
        """Handle HTTP GET requests."""
        token_val = getattr(self, "auth_token", None)
        if isinstance(token_val, str) and token_val:
            headers = getattr(self, "headers", None)
            auth_header = headers.get("Authorization", "") if headers else ""
            query_token = None
            if "?" in self.path:
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                query_token = qs.get("token", [None])[0]

            is_valid_header = auth_header == f"Bearer {self.auth_token}"
            is_valid_query = query_token == self.auth_token

            if not (is_valid_header or is_valid_query):
                self.send_response(401)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("WWW-Authenticate", 'Bearer realm="ARGUS Research Site"')
                self.end_headers()
                self.wfile.write(b"401 Unauthorized: Valid bearer token required for remote access.")
                return

        path = self.path.split("?")[0].rstrip("/")

        # Interactive Judge Demonstration Console
        if path in {"/judge", "/judge.html", "/testing-agent"}:
            from agent_eval.viewer.judge_console import generate_judge_console_html
            judge_html = generate_judge_console_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(judge_html)))
            self.end_headers()
            self.wfile.write(judge_html)
            return

        # 1-Page Printable Executive Judge Handout
        if path in {"/handout", "/handout.html"}:
            from agent_eval.viewer.handout import generate_judge_handout_html
            handout_html = generate_judge_handout_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(handout_html)))
            self.end_headers()
            self.wfile.write(handout_html)
            return

        # Named clean routes supported by the research portal
        valid_routes = {
            "",
            "/index.html",
            "/home",
            "/research",
            "/results",
            "/documentation",
            "/docs",
            "/quickstart",
            "/architecture",
            "/experiments",
            "/artifacts",
            "/methodology",
            "/walkthrough",
            "/about",
        }

        if path in valid_routes:
            html_content = build_website_html(
                experiment_dir=self.experiment_dir, embed_figures=True
            )
            encoded = html_content.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            return


        # Serve figures if requested
        if path.startswith("/figures/"):
            if ".." in path or "\\" in path:
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"400 Bad Request")
                return

            fig_name = Path(path).name

            exp_dir = self.experiment_dir or Path("artifacts/experiments/EXP001")
            base_fig_dir = (exp_dir / "analysis" / "figures").resolve()
            fig_path = (base_fig_dir / fig_name).resolve()
            try:
                if not fig_path.is_relative_to(base_fig_dir):
                    self.send_response(403)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"403 Forbidden")
                    return
            except ValueError:
                self.send_response(403)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"403 Forbidden")
                return

            if fig_path.exists() and fig_path.is_file():
                data = fig_path.read_bytes()
                mime, _ = mimetypes.guess_type(str(fig_path))
                self.send_response(200)
                self.send_header("Content-Type", mime or "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        # 404 for unknown endpoints
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"404 Not Found")


def run_site_server(
    experiment_dir: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8080,
    open_browser: bool = True,
    allow_remote: bool = False,
    auth_token: str | None = None,
) -> None:
    """Launch local HTTP server to preview the ARGUS research website.

    Enforces loopback binding by default (Requirement 5).
    Binding to non-loopback addresses requires allow_remote=True and authentication.
    """
    is_loopback = host in ("127.0.0.1", "localhost", "::1")
    if not is_loopback:
        if not allow_remote:
            raise PermissionError(
                f"Non-loopback binding to '{host}' is prohibited by default. "
                "Specify allow_remote=True (CLI flag --allow-remote) to enable non-loopback exposure."
            )
        if not auth_token:
            auth_token = secrets.token_urlsafe(32)
            print(f"SECURITY NOTICE: Generated token for remote access: {auth_token}")

    target_exp = (
        Path(experiment_dir) if experiment_dir else Path("artifacts/experiments/EXP001")
    )
    WebsiteRequestHandler.experiment_dir = target_exp
    WebsiteRequestHandler.auth_token = auth_token

    server = HTTPServer((host, port), WebsiteRequestHandler)
    url = f"http://{host}:{port}"
    if auth_token:
        url += f"?token={auth_token}"

    print("\n============================================================")
    print("       ARGUS PUBLIC RESEARCH WEBSITE LOCAL PREVIEW")
    print("============================================================")
    print(f"  URL:                {url}")
    print(f"  Serving Artifacts:  {target_exp}")
    print("  Press Ctrl+C to stop server.")
    print("============================================================\n")

    if open_browser and is_loopback:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down ARGUS website server...")
    finally:
        server.server_close()
