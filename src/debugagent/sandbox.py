import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid

from .database import redact

RUNNER = r"""
import sys,os,json,coverage,pytest
import shutil,filecmp
work='/tmp/run/project'
shutil.copytree('/work',work,copy_function=shutil.copyfile)
os.chdir(work)
for folder,_,names in os.walk(work):
 for name in names:os.chmod(os.path.join(folder,name),0o444)
sys.path[:0]=[work,work+'/src',work+'/backend']
data={'tests':{},'errors':[],'coverage':{},'reason':''}
class Evidence:
 def pytest_runtest_logreport(self,report):
  if report.failed:
   data['tests'][report.nodeid]='failed'
   if report.when=='call':data['reason']=str(report.longrepr)[-2000:]
   else:data['errors'].append(report.nodeid)
  elif report.when=='call' or report.skipped:
   data['tests'][report.nodeid]=report.outcome
 def pytest_collectreport(self,report):
  if report.failed:data['errors'].append(report.nodeid)
cov=coverage.Coverage(config_file=False,data_file=None,source=[work])
if sys.argv[1:]:cov.start()
rc=pytest.main(['-q','--tb=short','-o','cache_dir=/tmp/cache',*sys.argv[1:]],plugins=[Evidence()])
if sys.argv[1:]:
 cov.stop()
 c=cov.get_data()
 data['coverage']={os.path.relpath(f):c.lines(f) for f in c.measured_files() if c.lines(f)}
for folder,_,names in os.walk('/work'):
 for name in names:
  src=os.path.join(folder,name)
  dst=os.path.join(work,os.path.relpath(src,'/work'))
  if not os.path.isfile(dst) or os.path.islink(dst) or not filecmp.cmp(src,dst,shallow=False):
   data['errors'].append('Repository file changed during test')
data['rc']=int(rc)
print('\nDEBUGAGENT_JSON='+json.dumps(data),flush=True)
"""


def limits():
    return {
        k: os.getenv(k, v)
        for k, v in dict(
            CPUS="2", MEMORY="2g", PIDS="128", COMMAND_SECONDS="300"
        ).items()
    }


def controls():
    config = limits()
    return [
        "--user",
        "65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--cpus",
        config["CPUS"],
        "--memory",
        config["MEMORY"],
        "--pids-limit",
        config["PIDS"],
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
    ]


def remove(name):
    subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)


def docker(args, check, cleanup=None):
    check()
    if not shutil.which("docker"):
        raise RuntimeError("Docker Desktop with Linux containers required")
    with tempfile.TemporaryFile() as log:
        p = subprocess.Popen(["docker", *args], stdout=log, stderr=subprocess.STDOUT)
        until = time.monotonic() + int(limits()["COMMAND_SECONDS"])
        try:
            while p.poll() is None:
                check()
                if (
                    time.monotonic() > until
                    or os.fstat(log.fileno()).st_size > 16000000
                ):
                    raise TimeoutError("Docker time/output limit")
                time.sleep(0.2)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            if cleanup:
                remove(cleanup)
        log.seek(0)
        output = log.read(16000000).decode(errors="replace")
        if p.returncode:
            raise RuntimeError(redact(output[-2000:]))
        return output.strip()


def prepare(root, check, replay=None, *, vision_tests=False):
    def run(*args):
        return docker(args, check)

    if replay:
        if run("image", "inspect", "-f", "{{.Id}}", replay["image"]) != replay["image"]:
            raise RuntimeError("Replay image mismatch")
        if limits() != replay["limits"]:
            raise RuntimeError("Replay limits changed")
        return replay
    base = "python:3.12-slim"
    run("pull", base)
    digest = run("image", "inspect", "-f", "{{.Id}}", base)
    deps = [
        n
        for n in (
            "requirements.txt",
            "requirements-dev.txt",
            "requirements-test.txt",
            "requirements/test.txt",
            "backend/requirements.txt",
        )
        if (root / n).is_file()
    ]
    import tomllib

    py = root / "pyproject.toml"
    info = (
        tomllib.loads(py.read_text("utf8")).get("project", {}) if py.is_file() else {}
    )
    packages = info.get("dependencies", []) + info.get("optional-dependencies", {}).get(
        "test", []
    )
    packages = [x for x in packages if isinstance(x, str) and not x.startswith("-")]
    args = [
        "python",
        "-I",
        "-m",
        "pip",
        "install",
        "--no-cache-dir",
        "--target=/tmp/packages",
        "pytest",
        "coverage",
        "ruff",
        *packages,
    ]
    if vision_tests:
        deps = []
        args.extend(["numpy<2", "opencv-python-headless==4.9.0.80"])
    for n in deps:
        args.extend(["-r", n])
    stamp = hashlib.sha256(
        json.dumps(
            [args, digest, run("info", "-f", "{{.OSType}}/{{.Architecture}}")]
        ).encode()
    )
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in {".txt", ".toml", ".in", ".lock", ".cfg", ".py"}:
            if p.suffix == ".py" and p.name != "setup.py":
                continue
            stamp.update(str(p.relative_to(root)).encode())
            stamp.update(p.read_bytes())
    tag = "debugagent:" + stamp.hexdigest()
    if not run("image", "ls", "-q", tag):
        name = "debugagent-" + uuid.uuid4().hex
        try:
            run(
                "run",
                "--name",
                name,
                *controls(),
                "-v",
                f"{root}:/work:ro",
                "-w",
                "/work",
                digest,
                *args,
            )
            run("commit", name, tag)
        finally:
            remove(name)
    return dict(
        image=run("image", "inspect", "-f", "{{.Id}}", tag),
        fingerprint=stamp.hexdigest(),
        base=digest,
        limits=limits(),
        dependencies=deps,
    )


def execute(root, env, target, check):
    name = "debugagent-" + uuid.uuid4().hex
    cmd = [
        "run",
        "--name",
        name,
        *controls(),
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp/run:rw,nosuid,size=256m,mode=1777",
        "-e",
        "TMPDIR=/tmp/run",
        "-e",
        "HOME=/tmp/run",
        "-e",
        "PYTHONPATH=/tmp/packages",
        "-v",
        f"{root}:/work:ro",
        "-w",
        "/work",
        env["image"],
        "python",
        "-P",
        "-c",
        RUNNER.replace("/tmp/cache", "/tmp/run/cache"),
    ]
    if target:
        cmd.append(target)
    output = docker(cmd, check, name)
    log, sep, raw = output.rpartition("DEBUGAGENT_JSON=")
    if not sep:
        raise RuntimeError("Missing pytest evidence")
    data = json.loads(raw)
    data.update(log=redact(log[-50000:]), reason=redact(data["reason"]))
    data["errors"] = [redact(x) for x in data["errors"]]
    data["tests"] = {redact(k): v for k, v in data["tests"].items()}
    return data
