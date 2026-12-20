"""Read-only, compiler-free Cython V2 preflight (no fingerprint updates)."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from planner_backend_fingerprint import DENSE_BACKEND_ABI, SOURCES, source_fingerprint
from planner_dense_driver_v2 import SUPPORTED_SOURCE_SHA256, generate

MANIFEST = CORE / "build/planner_cython_v2_manifest.json"


def check(core=CORE, manifest_path=MANIFEST, generator=generate):
    errors = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (type(manifest["schema"]) is not int or manifest["schema"] != 1
                or not isinstance(manifest["files"], dict)
                or set(manifest["files"]) != set(SOURCES)
                or not re.fullmatch(r"[0-9a-f]{40}", manifest["reference_commit"])
                or any(not re.fullmatch(r"[0-9a-f]{64}", v)
                       for v in manifest["files"].values())):
            raise ValueError("invalid manifest schema")
        if type(manifest["abi"]) is not int or manifest["abi"] != DENSE_BACKEND_ABI or DENSE_BACKEND_ABI != 2:
            errors.append("ABI_MISMATCH")
        if manifest["source_sha256"] != SUPPORTED_SOURCE_SHA256:
            errors.append("MANIFEST_PIN_MISMATCH")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return [f"INVALID_MANIFEST: {exc}"]
    for name in SOURCES:
        try:
            data = (core / name).read_bytes()
            actual = hashlib.sha256(data).hexdigest()
            expected = manifest["files"][name]
            if actual != expected:
                errors.append(f"SOURCE_CHANGED: {name} expected={expected} actual={actual}")
            else:
                print(f"SOURCE_OK: {name} sha256={actual}")
            compile(data, name, "exec")
        except (OSError, SyntaxError, ValueError) as exc:
            errors.append(f"SOURCE_INVALID: {name}: {exc}")
    try:
        actual = source_fingerprint(core)
        print(f"FINGERPRINT expected={SUPPORTED_SOURCE_SHA256} actual={actual}")
        if actual != SUPPORTED_SOURCE_SHA256:
            errors.append("SOURCE_FINGERPRINT_MISMATCH")
    except OSError as exc:
        errors.append(f"FINGERPRINT_UNAVAILABLE: {exc}")
    if not errors:
        try:
            compile(generator(), "<generated V2 driver>", "exec")
        except Exception as exc:
            errors.append(f"GENERATOR_FAILED: {type(exc).__name__}: {exc}")
    return errors


def main():
    errors = check()
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print("ARM64_MATRIX_BLOCKED: review sources and require parity benchmark", file=sys.stderr)
        return 1
    print("CYTHON_V2_PREFLIGHT_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
