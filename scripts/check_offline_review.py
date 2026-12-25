"""Run synthetic review tests with Python socket access denied, including DNS.

This checks the source process, not native libraries, child processes or the EXE.
"""
from collections import Counter
from pathlib import Path
import sys


SUITES = (
    "test_folder_import", "test_mapping_review", "test_document_intake", "test_cpa_review_brief",
    "test_assessment_completion", "test_rebase_integrity", "test_guided_clarity",
)


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    attempts = Counter()
    blocked = {
        "socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo",
        "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo",
    }

    def deny_network(event, args):
        if event in blocked:
            # Record the operation only, never addresses, requests or case data.
            attempts[event] += 1
            raise PermissionError("Network disabled for synthetic review")

    sys.addaudithook(deny_network)
    import pytest

    result = pytest.main(["-q", "--tb=short", "-p", "no:cacheprovider",
                          *(str(root / "Tests" / (name + ".py")) for name in SUITES)])
    if attempts:
        print("Blocked network attempts:", dict(attempts), file=sys.stderr)
        return 1
    print("Python socket and DNS attempts: 0")
    return int(result)


if __name__ == "__main__":
    sys.exit(main())
