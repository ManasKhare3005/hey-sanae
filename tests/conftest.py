"""Tests never touch the real database (data/sanae.db): MemoryStore refuses it while SANAE_LAB is set."""
import os

os.environ["SANAE_LAB"] = "1"


# The API trusts a request as "the laptop" only with a loopback Host (remote.is_local: DNS rebinding
# keeps the attacker's hostname). TestClient's default Host is "testserver"; the real dashboard and
# apps use 127.0.0.1:8765.
import starlette.testclient as _tc  # noqa: E402

_tc_init = _tc.TestClient.__init__


def _local_init(self, app, base_url="http://127.0.0.1:8765", *args, **kwargs):
    _tc_init(self, app, base_url, *args, **kwargs)


_tc.TestClient.__init__ = _local_init
