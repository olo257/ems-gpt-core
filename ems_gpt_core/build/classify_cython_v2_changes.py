"""Conservative CI classifier: only explicitly neutral paths may skip ARM64."""
import os
import re
import subprocess
import sys

# No broad extension exemptions: unknown files and directories require parity.
NEUTRAL = frozenset({
    "README.md", "CHANGELOG.md", "ems_gpt_core/README.md",
    "ems_gpt_core/CHANGELOG.md", "ems_gpt_core/DOCS.md",
    "ems_gpt_core/ENTITY_CATALOG.md", "ems_gpt_core/icon.png",
    "ems_gpt_core/icon-source.png", "ems_gpt_core/logo.png",
})

def requires_parity(paths):
    return not paths or any(path not in NEUTRAL for path in paths)

def changed_paths(base, head):
    for revision in (base, head):
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("Invalid revision")
    # Compare the actual tested merge tree to its base; disable rename detection
    # so both old and new names are classified. NUL handles unusual filenames.
    subprocess.run(["git", "merge-base", "--is-ancestor", base, head], check=True)
    raw = subprocess.check_output(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, head, "--"]
    )
    if raw and not raw.endswith(b"\0"):
        raise ValueError("Malformed git diff")
    return [os.fsdecode(p) for p in raw.split(b"\0")[:-1]]

def classify(event, base, head):
    if event != "pull_request":
        return True
    paths = changed_paths(base, head)
    for path in paths:
        print("Changed:", ascii(path))
    return requires_parity(paths)

def gate_ok(classification, required, preflight, compare):
    return (classification == "success" and preflight == "success"
            and ((required == "true" and compare == "success")
                 or (required == "false" and compare == "skipped")))

def main(args):
    if len(args) == 3 and args[0] == "classify":
        required = classify(args[1], args[2], os.environ["GITHUB_SHA"])
        print("ARM64 required:", required)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write("required=" + str(required).lower() + "\n")
    elif len(args) == 5 and args[0] == "gate":
        if not gate_ok(*args[1:]):
            raise SystemExit("PARITY_GATE_FAIL: invalid upstream results")
        print("ARM64 required" if args[2] == "true" else
              "PARITY_GATE_PASS: explicitly neutral changes; preflight passed")
    else:
        raise SystemExit("Invalid arguments")

if __name__ == "__main__":
    main(sys.argv[1:])
