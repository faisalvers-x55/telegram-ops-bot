"""Stage 2: check every collected file, then file it in the vault or quarantine it.

Author: Faisal Ahmed
"""

import hashlib
import json
import shutil

# File extension -> vault folder. Any other extension is quarantined.
CATEGORIES = {
    ".json": "records",
    ".html": "pages",
    ".csv": "tables",
    ".txt": "documents",
    ".pdf": "documents",
}


def sha256_of(path):
    """Hash a file in small blocks, so a large file does not fill the memory."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(65536):
            digest.update(block)
    return digest.hexdigest()


def find_problem(path, checksum, seen):
    """Return the reason to quarantine a file, or None if it is acceptable."""
    if path.suffix.lower() not in CATEGORIES:
        return f"file type {path.suffix or '(none)'} is not allowed"
    if path.stat().st_size == 0:
        return "file is empty"
    if checksum in seen:
        return f"duplicate of {seen[checksum]}"
    if path.suffix.lower() == ".json":
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return "invalid JSON"
    return None


def sort_into_vault(incoming, vault, quarantine):
    """Move each file and return the manifest: one entry per file."""
    manifest = []
    seen = {}
    for path in sorted(incoming.iterdir()):
        checksum = sha256_of(path)
        problem = find_problem(path, checksum, seen)
        if problem:
            target_dir = quarantine
        else:
            target_dir = vault / CATEGORIES[path.suffix.lower()]
            seen[checksum] = path.name
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(path, target_dir / path.name)
        manifest.append(
            {
                "file": path.name,
                "location": target_dir.name,
                "sha256": checksum,
                "quarantine_reason": problem,
            }
        )
    vault.mkdir(parents=True, exist_ok=True)
    (vault / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
