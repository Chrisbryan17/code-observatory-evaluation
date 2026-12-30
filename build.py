"""Create a self-contained offline HTML from an unexecuted Python source tree."""
from __future__ import annotations
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from indexer import index

HERE = Path(__file__).resolve().parent
MAX_EVIDENCE = 8_000_000
EVIDENCE_FIELDS = {"case", "changes", "resources", "trace", "tests", "runtime", "comparison"}
GIT_CAP = 120

def git_history(root, modules):
    """Local committed-file history: no email, author name, commit message, or remote I/O."""
    root = Path(root).resolve(strict=True)
    allowed = {m["path"] for m in modules}
    def git(*args):
        return subprocess.run(["git", "-C", str(root), "--no-pager", *args],
                              capture_output=True, check=True, timeout=15).stdout
    try:
        prefix = git("rev-parse", "--show-prefix").decode("utf-8", errors="replace").rstrip("\r\n")
        rows = git("log", "-n", str(GIT_CAP), "--format=%H%x09%cI", "--", ".").decode("utf-8", errors="replace").splitlines()
        history = []
        for row in rows:
            revision, sep, stamp = row.partition("\t")
            if not sep or not all(x in "0123456789abcdef" for x in revision) or len(revision) not in (40, 64):
                continue
            raw = git("diff-tree", "--root", "--no-commit-id", "--name-only", "-z", "-r",
                      "--no-renames", "--no-ext-diff", "--no-textconv", revision, "--", ".")
            paths = []
            for path in raw.decode("utf-8", errors="replace").split("\x00"):
                if prefix and not path.startswith(prefix):
                    continue
                p = path[len(prefix):]
                if p in allowed:
                    paths.append(p)
            if paths:
                history.append({"id": revision, "timestamp": stamp, "files": sorted(set(paths)),
                                "kind": "git", "source": "Local commit metadata; author identity and agent provenance not inferred"})
        return history, None
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return [], "Could not read optional git history: " + type(exc).__name__

def read_evidence(path, data=None):
    p = Path(path)
    if p.stat().st_size > MAX_EVIDENCE:
        raise ValueError("Evidence exceeds size limit")
    payload = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Evidence must be a JSON object")
    for key, type_ in {"changes": list, "resources": dict}.items():
        if key in payload and not isinstance(payload[key], type_):
            raise ValueError(f"Evidence {key!r} must be a {type_.__name__}")
    result = {k: v for k, v in payload.items() if k in EVIDENCE_FIELDS}
    if data is not None:
        meta = payload.get("meta", {})
        if not isinstance(meta, dict):
            raise ValueError("Evidence meta must be a JSON object")
        manifest = meta.get("sourceHashes")
        source = {m["path"]: m["sha256"] for m in data["modules"]}
        if manifest is None:
            data["meta"]["evidenceBinding"] = {"status": "unattested", "matched": 0, "indexed": len(source)}
            data["meta"]["evidenceTrust"] = "Source hash manifest absent: supplied records are unattested"
            if isinstance(meta.get("synthetic"), bool):
                data["meta"]["evidenceSyntheticClaim"] = meta["synthetic"]
        else:
            if not isinstance(manifest, dict) or not manifest:
                raise ValueError("Evidence sourceHashes must be a nonempty object mapping relative paths to SHA256 digests")
            for path, digest in manifest.items():
                if not isinstance(path, str) or not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                    raise ValueError("Evidence sourceHashes contains a malformed path or digest")
                if path not in source:
                    raise ValueError(f"Incompatible evidence: indexed source missing: {path}")
                if source[path] != digest:
                    raise ValueError(f"Incompatible evidence: source hash mismatch for {path}; use matching archive or regenerate evidence")
            aggregate = meta.get("sourceSha256")
            if aggregate is not None:
                calculated = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()
                if aggregate != calculated:
                    raise ValueError("Incompatible evidence: manifest aggregate SHA256 mismatch")
            status = "matched" if source == manifest else "partial"
            data["meta"]["evidenceBinding"] = {"status": status, "matched": len(manifest), "indexed": len(source)}
            data["meta"]["evidenceTrust"] = (
                "Source manifest matched all indexed files; runtime records still require independent verification"
                if status == "matched" else
                "Partial source manifest matched; unlisted files and runtime records remain unattested"
            )
            if isinstance(meta.get("synthetic"), bool):
                data["meta"]["synthetic"] = meta["synthetic"]
    return result

def inject(data, template_dir=HERE):
    directory = Path(template_dir)
    template = (directory / "template.html").read_text(encoding="utf-8")
    css = (directory / "ui.css").read_text(encoding="utf-8")
    js = (directory / "ui.js").read_text(encoding="utf-8")
    viz = directory / "viz.js"
    if viz.is_file():
        js = viz.read_text(encoding="utf-8") + "\n;\n" + js
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    content = base64.b64encode(gzip.compress(raw, compresslevel=7, mtime=0)).decode("ascii")
    for token in ("__DATA64__", "__CSS__", "__JS__"):
        if template.count(token) != 1:
            raise ValueError(f"Template must contain exactly one {token}")
    # Replace input placeholders only; injected JS or stylesheet cannot trigger subsequent substitutions.
    import re
    replacements = {"__DATA64__": content, "__CSS__": css, "__JS__": js}
    output = re.sub("__DATA64__|__CSS__|__JS__", lambda m: replacements[m.group(0)], template)
    return output, len(raw), len(content)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", help="Folder of Python sources; only packages/files below it are indexed")
    ap.add_argument("-o", "--out", required=True, help="Destination .html file (must not already exist)")
    ap.add_argument("--project", help="Display name")
    ap.add_argument("--evidence", help="Optional locally supplied JSON observation bundle")
    ap.add_argument("--git-history", action="store_true", help="Include bounded local commit IDs, dates and changed paths")
    ap.add_argument("--json-out", help="Optional index JSON destination (must not already exist)")
    args = ap.parse_args(argv)
    started = time.perf_counter()
    dest = Path(args.out)
    if dest.suffix.lower() != ".html":
        ap.error("output must use .html extension")
    if any(Path(p).exists() or Path(p).is_symlink() for p in (args.out, args.json_out) if p):
        ap.error("destination exists; choose a new name")
    if args.json_out and Path(args.json_out).resolve() == dest.resolve():
        ap.error("HTML and JSON destinations must differ")
    data = index(args.root, args.project)
    if args.evidence:
        data.update(read_evidence(args.evidence, data))
        data["meta"]["externalEvidence"] = True
    if args.git_history:
        history, warning = git_history(args.root, data["modules"])
        data["gitHistory"] = history
        data["meta"]["gitCommitCount"] = len(history)
        if warning:
            data["issues"].append({"path": ".", "line": 1, "kind": "history", "message": warning})
    html, raw_size, compressed_size = inject(data)
    # Exclusive creation protects against accidental overwrite.
    with dest.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(html)
    if args.json_out:
        with Path(args.json_out).open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(json.dumps({**data["meta"], "outputBytes": dest.stat().st_size,
                      "indexJsonBytes": raw_size, "payloadBase64Bytes": compressed_size,
                      "buildMs": round((time.perf_counter()-started)*1000, 2),
                      "output": str(dest)}, indent=2))
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print("Build failed:", type(exc).__name__, str(exc), file=sys.stderr)
        sys.exit(1)

