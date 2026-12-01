"""Plain-file storage: claims in, decisions out, and sessions remembered.

No model calls belong here. Atomic writes and claim-id validation are ordinary
Python checks, so intake and persistence can be tested without an API key.
"""
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock

from reviewer.config import ROOT
from reviewer.models import Claim


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(claim: Claim) -> str:
    """Identify the exact claim version used for a saved recommendation."""
    return hashlib.sha256(claim.model_dump_json().encode()).hexdigest()


def claim_path(root: Path, folder: str, claim_id: str, suffix=".json") -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", claim_id):
        raise ValueError("Invalid claim id. Use letters, digits, underscores and hyphens only.")
    base = (root / folder).resolve()
    path = (base / (claim_id + suffix)).resolve()
    if path.parent != base:
        raise ValueError("Path is outside the permitted folder")
    return path


def read_json(path: Path, default=None):
    if not path.exists() and default is not None:
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, default=str, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def load_claim(root, claim_id):
    return Claim.model_validate(read_json(claim_path(root, "inbox", claim_id)))


def intake(root: Path, data: dict, *, sample=False) -> Claim:
    data = dict(data)
    if not sample:
        data["id"] = "CLM-" + uuid.uuid4().hex
        data["submitted_at"] = now()
    claim = Claim.model_validate(data)
    path = claim_path(root, "inbox", claim.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock"):
        if path.exists():
            if sample and load_claim(root, claim.id) == claim:
                return claim
            raise ValueError("Claim id already exists; intake never overwrites a claim")
        write_json(path, claim.model_dump(mode="json"))
    return claim


def audit(root: Path, claim_id: str, event: dict):
    path = claim_path(root, "logs", claim_id, ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": now(), **event}
    with FileLock(str(path) + ".lock"):
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str, allow_nan=False) + "\n")


def session(root, claim_id):
    return read_json(claim_path(root, "sessions", claim_id), {"session_id": None, "messages": [], "runs": []})
