import os
import tempfile
from pathlib import Path

import paths


def load(path=None):
    p = Path(path) if path is not None else paths.SECRETS
    if not p.exists():
        return {}
    out = {}
    for line in p.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("\"'")
    return out


def update(values, path=None):
    p = Path(path) if path is not None else paths.SECRETS
    if not p.parent.exists():
        p.parent.mkdir(parents=True, mode=0o700)
        p.parent.chmod(0o700)
    lines = p.read_text().splitlines() if p.exists() else []
    for k, v in values.items():
        if v is None:
            for i, line in enumerate(lines):
                if line.lstrip().startswith("#"):
                    continue
                if "=" in line and line.split("=", 1)[0].strip() == k:
                    del lines[i]
                    break
            continue
        for i, line in enumerate(lines):
            if line.lstrip().startswith("#"):
                continue
            if "=" in line and line.split("=", 1)[0].strip() == k:
                lines[i] = f"{k}={v}"
                break
        else:
            lines.append(f"{k}={v}")
    text = "\n".join(lines) + ("\n" if lines else "")
    fd, tmp = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
        p.chmod(0o600)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
