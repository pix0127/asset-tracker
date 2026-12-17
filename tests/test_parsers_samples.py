import dataclasses
import importlib
import json
import os
from pathlib import Path

import pytest

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
MAP = SAMPLES / "expected" / "map.json"

if not SAMPLES.exists() or not MAP.exists():
    pytest.skip("samples/expected/map.json not found", allow_module_level=True)

_MAP = json.loads(MAP.read_text(encoding="utf-8"))


@pytest.mark.parametrize("filename,modname", sorted(_MAP.items()))
def test_sample(filename, modname):
    mod = importlib.import_module("parsers." + modname)
    st = mod.parse(SAMPLES / filename)
    actual = json.loads(json.dumps(dataclasses.asdict(st), ensure_ascii=False, default=str))
    golden = SAMPLES / "expected" / (filename + ".json")
    if os.environ.get("UPDATE_GOLDEN") == "1":
        golden.write_text(json.dumps(actual, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        return
    if not golden.exists():
        pytest.skip("golden not found")
    assert actual == json.loads(golden.read_text(encoding="utf-8"))


def test_map_files_exist():
    missing = [name for name in _MAP if not (SAMPLES / name).exists()]
    assert not missing, "missing: " + ", ".join(missing)
