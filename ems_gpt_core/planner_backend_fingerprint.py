"""Fingerprint for the exact Python source used to generate the native solver."""
from hashlib import sha256
from pathlib import Path

BACKEND_ABI = 1
DENSE_BACKEND_ABI = 2
SOURCES = ("planner_dispatch_service.py", "planner_soc_service.py",
           "planner_validation_service.py")

def source_fingerprint(core: Path) -> str:
    digest = sha256()
    for name in SOURCES:
        data = (core / name).read_bytes()
        digest.update(name.encode("ascii") + b"\0")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()
