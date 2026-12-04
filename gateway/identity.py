"""Local provisioner shared by the backend and independently started simulator."""

import hashlib
import hmac
import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile


def gateway_key(gateway_id):
    folder = Path(
        os.environ.get(
            "SMART_HOME_GATEWAY_CONFIG",
            Path(__file__).resolve().parents[1] / "data" / "gateways",
        )
    )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "local.key"
    if not path.exists():
        with NamedTemporaryFile(dir=folder, delete=False) as draft:
            draft.write(secrets.token_bytes(32))
        try:
            os.link(draft.name, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(draft.name)
    return hmac.new(path.read_bytes(), gateway_id.encode(), hashlib.sha256).hexdigest()
