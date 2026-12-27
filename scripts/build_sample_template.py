"""Rebuild guardsuite/sample_template.json.gz from the real engine sample runs."""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from guardsuite import engines  # noqa: E402

ARTIFACT = ROOT / "guardsuite" / "sample_template.json.gz"


def main() -> None:
    payloads = [
        {"module": "leakguard", "payload": engines.run_workspace_sample("leakguard")},
        {"module": "kycguard", "payload": engines.run_workspace_sample("kycguard")},
        {"module": "amlguard", "payload": engines.run_workspace_sample("amlguard")},
    ]
    encoded = json.dumps(payloads, separators=(",", ":")).encode()
    with gzip.open(ARTIFACT, "wb", compresslevel=9) as handle:
        handle.write(encoded)
    print(f"wrote {ARTIFACT} ({ARTIFACT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
