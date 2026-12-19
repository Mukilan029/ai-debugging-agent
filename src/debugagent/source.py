import ast
import difflib
import io
import re
import zipfile
from pathlib import Path

import httpx

from .database import redact


def safe(root, name):
    if not name or any(
        p in ("", ".", "..")
        or p.endswith((" ", "."))
        or re.search(r"[:\\\x00-\x1f]", p)
        or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", p)
        for p in name.split("/")
    ):
        raise ValueError("Unsafe path")
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or any(
        x.is_symlink() for x in [path, *path.parents] if x != root.parent
    ):
        raise ValueError("Link rejected")
    return path


def unpack(root, b):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        if (
            len(z.filelist) > 30000
            or sum(f.file_size for f in z.filelist) > 200_000_000
        ):
            raise ValueError("Archive exceeds limits")
        for f in z.filelist:
            if f.is_dir():
                continue
            if (f.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Archive symlink")
            name = f.filename.split("/", 1)[1]
            p = safe(root, name)
            p.parent.mkdir(exist_ok=True, parents=True)
            with p.open("xb") as out:
                out.write(z.read(f))


ASSETS = set(
    ".npy .npz .pt .pth .onnx .safetensors .h5 .hdf5 .ckpt .tflite .keras .mp4 .mov .mkv .avi .webm .weights .parquet .pkl".split()
)


def select_blobs(tree):
    if tree.get("truncated"):
        raise ValueError(
            "GitHub returned an incomplete file list. Try a smaller repository."
        )
    chosen = []
    skipped = []
    for f in tree["tree"]:
        if f["type"] != "blob":
            continue
        name = f["path"]
        if f["mode"] == "120000":
            raise ValueError(
                "Repository contains a symbolic link. Use a revision without links."
            )
        if Path(name).suffix.lower() in ASSETS or (
            f["size"] > 5000000
            and Path(name).suffix.lower()
            in {".csv", ".zip", ".bin", ".tar", ".gz", ".jpg", ".png", ".jsonl"}
        ):
            skipped.append(f)
        else:
            chosen.append(f)
    return chosen, skipped


def selective(root, repo, sha, tree, client, check, stats):
    from urllib.parse import quote

    chosen, skipped = select_blobs(tree)
    if not skipped:
        return False
    stats.update(
        skipped=len(skipped),
        bytes_skipped=sum(f["size"] for f in skipped),
        downloaded=len(chosen),
        extensions=sorted({Path(f["path"]).suffix for f in skipped}),
    )
    if len(chosen) > 400 or sum(f["size"] for f in chosen) > 60000000:
        raise ValueError(
            "Source still exceeds 60 MB or 400 files after skipping assets. Use a smaller source-only repository."
        )
    for f in chosen:
        check()
        path = safe(root, f["path"])
        path.parent.mkdir(exist_ok=True, parents=True)
        url = f"https://raw.githubusercontent.com/{repo}/{sha}/" + quote(
            f["path"], safe="/"
        )
        with client.stream("GET", url) as response:
            response.raise_for_status()
            with path.open("xb") as out:
                for block in response.iter_bytes(65536):
                    if out.tell() + len(block) > f["size"]:
                        raise ValueError(
                            "GitHub file size mismatch. Check for Git LFS files."
                        )
                    out.write(block)
                if out.tell() != f["size"]:
                    raise ValueError(
                        "Incomplete GitHub file. Retry this investigation."
                    )
    return True


def ingest(root, report, sha, check, stats=None):
    repo = (report.repo or report.issue.split("/issues/")[0]).removeprefix(
        "https://github.com/"
    )
    url = "https://api.github.com/repos/" + repo
    with httpx.Client(timeout=20) as client:

        def fetch(path):
            return client.get(url + path).raise_for_status().json()

        meta = fetch("")
        if meta["private"]:
            raise ValueError("Public repositories only")
        text = report.traceback or report.test
        if report.issue:
            issue = fetch("/issues/" + report.issue.split("/")[-1])
            text = issue["title"] + "\n" + (issue["body"] or "")
        sha = sha or fetch("/commits/" + meta["default_branch"])["sha"]
        if not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("Invalid commit")
        stats = stats if stats is not None else {}
        if meta.get("size", 0) > 40000 and selective(
            root,
            repo,
            sha,
            fetch(f"/git/trees/{sha}?recursive=1"),
            client,
            check,
            stats,
        ):
            return repo, sha, redact(text[:24000])
        b = bytearray()
        with client.stream(
            "GET", f"https://codeload.github.com/{repo}/zip/{sha}"
        ) as response:
            response.raise_for_status()
            for block in response.iter_bytes(65536):
                check()
                b.extend(block)
                if len(b) > 60_000_000:
                    raise ValueError(
                        "Repository archive exceeds 60 MB. Move large assets out of the repository or use a smaller revision."
                    )
        unpack(root, b)
    return repo, sha, redact(text[:24000])


def protected(name):
    return bool(
        re.search(
            r"(?i)(^|/)(tests?|test_[^/]*|[^/]*_test\.py|tests\.py|conftest\.py|setup\.py|sitecustomize\.py|usercustomize\.py|fixtures?|\.swe[^/]*)(/|$)",
            name,
        )
    ) or not name.endswith(".py")


def files(root):
    for p in root.rglob("*.py"):
        name = p.relative_to(root).as_posix()
        if (
            re.search(
                r"(?i)(^|/)(\.|venv/|build/|dist/|vendor/)|secret|credential|password|token|generated|private_key",
                name,
            )
            or p.stat().st_size > 350000
        ):
            continue
        try:
            text = p.read_text("utf8")
        except UnicodeError:
            continue
        if "\0" not in text:
            yield name, redact(text)


def localize(source, text, limit):
    def words(s):
        return set(re.findall(r"[a-z_]\w{2,}", s.lower()))

    keys = words(text)
    scores = {}
    graph = {}
    chunks = []
    for name, code in source.items():
        try:
            tree = ast.parse(code)
        except (SyntaxError, RecursionError):
            continue
        scores[name] = (
            20 * (name in text)
            + 8 * (Path(name).name in text)
            + len(keys & words(name))
        )
        graph[name] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                graph[name].update((node.module or "").split("."))
            if isinstance(node, ast.Import):
                graph[name].update(x.name.split(".")[-1] for x in node.names)
        lines = code.splitlines()
        for n in [
            x
            for x in ast.walk(tree)
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ] or [tree]:
            i = getattr(n, "lineno", 1)
            part = "\n".join(lines[i - 1 : min(getattr(n, "end_lineno", 80), i + 80)])
            chunks.append(
                (
                    name,
                    i,
                    part,
                    len(keys & words(part)) + 10 * (getattr(n, "name", "?") in text),
                )
            )
    near = set().union(*(graph[n] for n, v in scores.items() if v >= 8))
    out = ""
    selected = set()
    for name, i, part, _ in sorted(
        chunks,
        key=lambda c: scores[c[0]] + c[3] + 5 * (Path(c[0]).stem in near),
        reverse=True,
    ):
        if len(out.encode()) >= limit:
            break
        selected.add(name)
        out += f"\n{name}:{i}\n{part}\n"
    out = out.encode()[:limit].decode(errors="ignore")
    return out, dict(
        indexed=len(scores),
        selected=len(selected),
        context_token_upper_bound=len(out.encode()),
    )


def apply(root, diff, allowed):
    # Parse only exact in-place textual hunks. Commit changes after validating the complete patch.
    lines = diff.strip("\n").splitlines()
    edits = {}
    canonical = []
    while lines:
        if not lines[0].startswith("--- a/"):
            raise ValueError("Expected --- a/path")
        name = lines.pop(0)[6:]
        if (
            name not in allowed
            or protected(name)
            or name in edits
            or lines.pop(0) != "+++ b/" + name
        ):
            raise ValueError("Protected or invalid target")
        p = safe(root, name)
        old = p.read_text("utf8").splitlines(True)
        new = []
        pos = 0
        while lines and lines[0].startswith("@@"):
            h = re.fullmatch(
                r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@.*", lines.pop(0)
            )
            if not h:
                raise ValueError("Invalid hunk")
            a, b, c, d = (int(x or 1) for x in h.groups())
            start = a - 1 if b else a
            if not pos <= start <= len(old):
                raise ValueError("Bad offset")
            new += old[pos:start]
            pos = start
            while b or d:
                line = lines.pop(0)
                op = line[0]
                content = line[1:] + "\n"
                if op not in " +-":
                    raise ValueError("Bad operation")
                if op != "+":
                    if old[pos] != content:
                        raise ValueError("Context mismatch")
                    pos += 1
                    b -= 1
                if op != "-":
                    new.append(content)
                    d -= 1
                if min(b, d) < 0:
                    raise ValueError("Invalid counts")
        new += old[pos:]
        if old == new or redact("".join(new)) != "".join(new):
            raise ValueError("Empty or sensitive change")
        edits[name] = "".join(new)
        canonical.extend(difflib.unified_diff(old, new, "a/" + name, "b/" + name))
    if not edits:
        raise ValueError("Empty patch")
    for name, value in edits.items():
        safe(root, name).write_bytes(value.encode())
    return "".join(canonical), list(edits)
