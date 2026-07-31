"""Speed Daemon server package (standard library).

Entry point exposing the :func:`serve` entrypoint that starts the Speed
Daemon UDP/TCP ticket server over the stdlib socketserver.
"""

from .server import serve

__all__ = ["serve"]
