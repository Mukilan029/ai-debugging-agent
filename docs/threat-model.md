# Trust boundaries

Trace runs a loopback API and a local worker with access to the Docker daemon. Anyone able to run commands as that OS user, edit its files or contact that API must be trusted. Keep it off public interfaces. Use a dedicated machine or a disposable VM for unfamiliar repositories. The UI rejects cross-origin writes and renders code as text.

Source is fetched only from public GitHub at a pinned SHA. Archive paths, files and decompression size are checked. Source is parsed as text and AST on the host. No checkout scripts, project Python modules, Git filters or package installers run there. Path checks and stage-specific typed tool permissions are independent of model instructions. Source, issue text and logs are untrusted, even when a model recommends following their instructions.

The preparation container has network access and an unprivileged UID. Build backends and dependencies can execute arbitrary code during installation. Use a network isolated from sensitive services, with registry-only egress. Cached dependencies are untrusted. Test containers have no network, credentials or Docker socket. The repository mount is read-only. The temporary filesystem is disposable. Resource limits reduce risk, but Docker shares a kernel. The official benchmark harness runs as a separate external tool and has its own trust boundary.

Pytest plugins, repository code and dependencies share a process with the evidence collector. A hostile repository can falsify results. The verified badge means the observed checks passed, never that arbitrary code is safe or the patch is semantically correct. Right-reason matching uses an expected diagnostic fragment and file coverage. Human review and independent held-out tests remain important.

The provider sees filtered report text, selected source, model tool responses and test output. Redaction is heuristic. Avoid secrets in input, even with a local database. Evidence is stored unencrypted under DEBUGAGENT_HOME. Hashes detect accidental changes, not tampering by someone able to edit SQLite. Replay needs GitHub and the original cached image. Test determinism is not guaranteed.

Resource and spending estimates are client-side. A disconnected model request can still incur charges. Set a provider-side limit as well. Cancellation is cooperative between network calls and during Docker polling. A forced process kill may require manual cleanup of orphaned debugagent containers. Review retained dependency images before deleting them.

