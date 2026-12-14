"""One approved CLI/MCP apply, independent of the lifetime of its client."""

from __future__ import annotations

import sys

from ..service import RcfService


def main(home: str, apply_id: str, actor: str, nonce: str, digest: str) -> int:
    service = RcfService(home=home, actor=actor)
    try:
        return 0 if service.execute_environment_ticket(apply_id, nonce, digest) else 1
    finally:
        service.close()


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
