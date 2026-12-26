"""Root pytest configuration.

Local-dev compatibility: repository calls in the test harness historically
used plain `worker_id` strings without credentials. ARGUS requires explicit
local-development mode for that compatibility; tests opt in here rather than
rely on absence of credentials silently disabling authentication.

Tests that verify the enforced path MUST override this with monkeypatch.delenv
or monkeypatch.setenv to control the mode explicitly.
"""

import os

os.environ.setdefault("ARGUS_LOCAL_DEV", "1")
os.environ.setdefault("ARGUS_DEPLOYMENT_MODE", "local")
# Local-dev compatibility for offline agent endpoints; dedicated SSRF policy
# tests override this flag explicitly with monkeypatch.
os.environ.setdefault("ARGUS_ALLOW_LOCALHOST_AGENTS", "1")
