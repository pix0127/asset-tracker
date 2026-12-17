import importlib
import pkgutil

SOURCES = []
for _info in sorted(pkgutil.iter_modules(__path__), key=lambda x: x.name):
    _mod = importlib.import_module(f"{__name__}.{_info.name}")
    if hasattr(_mod, "SOURCE"):
        SOURCES.append(_mod)


def pick(folder, name):
    found = []
    for mod in SOURCES:
        source = mod.SOURCE
        if source["folder"] != folder or not name.lower().endswith(source.get("ext", ".pdf")):
            continue
        accepts = getattr(mod, "accepts", None)
        if accepts is not None:
            ok = accepts(name)
        else:
            ok = source["match"] is None or source["match"] in name
        if ok:
            found.append(mod)
    return found


def extensions():
    return {mod.SOURCE.get("ext", ".pdf") for mod in SOURCES}


def senders():
    out = {}
    for mod in SOURCES:
        source = mod.SOURCE
        folder = source["folder"]
        if folder in out and out[folder] != source["sender"]:
            raise ValueError(f"{folder} 有多個 sender")
        out[folder] = source["sender"]
    return out


def labels():
    out = {}
    for mod in SOURCES:
        source = mod.SOURCE
        if source["label"] is not None:
            out[source["bank"]] = source["label"]
    return out


def institution(bank):
    for mod in SOURCES:
        if mod.SOURCE["bank"] == bank:
            return mod.SOURCE.get("institution", bank)
    return bank


def settlement_memos():
    out = {}
    for mod in SOURCES:
        memos = mod.SOURCE.get("settlement_memos")
        if memos:
            out[mod.SOURCE["bank"]] = list(memos)
    return out
