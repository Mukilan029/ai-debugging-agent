import os
import tempfile
import atexit

workspace = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DEBUGAGENT_HOME"] = workspace.name
atexit.register(workspace.cleanup)
