"""Encrypted storage in a GitHub Release (tag "vault") for data that must not be public in a public repo:
raw 1-minute bars and news text. The key is derived from the ALPACA_SECRET_KEY secret, so nothing else is needed.
Local test: set VAULT_LOCAL=/some/dir to use a folder instead of the release."""
import base64, hashlib, os, subprocess, tempfile

TAG = "vault"


def _f():
    from cryptography.fernet import Fernet
    k = hashlib.sha256((os.environ["ALPACA_SECRET_KEY"] + "|stock-stats-vault").encode()).digest()
    return Fernet(base64.urlsafe_b64encode(k))


def _gh(*a, check=True):
    return subprocess.run(["gh", *a], capture_output=True, text=True, check=check)


def ensure():
    if os.environ.get("VAULT_LOCAL"):
        os.makedirs(os.environ["VAULT_LOCAL"], exist_ok=True); return
    if _gh("release", "view", TAG, check=False).returncode:
        _gh("release", "create", TAG, "-t", "vault (encrypted data)", "-n", "Encrypted raw data used by the workflows.", "--latest=false")


def names():
    if os.environ.get("VAULT_LOCAL"):
        return sorted(x[:-4] for x in os.listdir(os.environ["VAULT_LOCAL"]) if x.endswith(".enc"))
    r = _gh("release", "view", TAG, "--json", "assets", "--jq", ".assets[].name", check=False)
    return sorted(x[:-4] for x in r.stdout.split() if x.endswith(".enc"))


def put(name, data: bytes):
    ensure()
    blob = _f().encrypt(data)
    if os.environ.get("VAULT_LOCAL"):
        open(os.path.join(os.environ["VAULT_LOCAL"], name + ".enc"), "wb").write(blob); return
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, name + ".enc"); open(p, "wb").write(blob)
        _gh("release", "upload", TAG, p, "--clobber")


def get(name):
    if os.environ.get("VAULT_LOCAL"):
        p = os.path.join(os.environ["VAULT_LOCAL"], name + ".enc")
        return _f().decrypt(open(p, "rb").read()) if os.path.exists(p) else None
    with tempfile.TemporaryDirectory() as d:
        if _gh("release", "download", TAG, "-p", name + ".enc", "-D", d, check=False).returncode:
            return None
        return _f().decrypt(open(os.path.join(d, name + ".enc"), "rb").read())


def delete(name):
    if os.environ.get("VAULT_LOCAL"):
        p = os.path.join(os.environ["VAULT_LOCAL"], name + ".enc")
        if os.path.exists(p): os.remove(p)
        return
    _gh("release", "delete-asset", TAG, name + ".enc", "-y", check=False)
