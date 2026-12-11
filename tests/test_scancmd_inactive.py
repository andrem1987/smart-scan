import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent"))
from smartscan_agent import scancmd  # noqa: E402

OPTS = [{"name": "mode", "type": "string", "choices": ["Lineart", "Halftone", "Gray", "Color"]},
        {"name": "ht-type", "type": "string", "choices": ["Default", "Dither", "Diffusion"], "active": False},
        {"name": "ht-pattern", "type": "int", "min": 0, "max": 3, "active": False},
        {"name": "resolution", "type": "int", "min": 50, "max": 600}]


def test_ht_options_only_in_halftone():
    scan = {"color": "lineart", "device_options": {"ht-type": "Dither", "ht-pattern": 0}}
    cmd, _, info = scancmd.build("fujitsu:x", scan, OPTS, "/tmp/p_%04d.png")
    assert "--ht-type" not in cmd and "--ht-pattern" not in cmd
    assert any("ht-type" in s for s in info["skipped_options"])
    cmd, _, _ = scancmd.build("fujitsu:x", dict(scan, color="halftone"), OPTS, "/tmp/p_%04d.png")
    assert "--ht-type" in cmd and "--ht-pattern" in cmd


def test_strip_and_parse():
    err = "scanimage: rounded value of page-width\nscanimage: attempted to set inactive option ht-type\n"
    assert scancmd.inactive_option(err) == "ht-type"
    cmd = ["scanimage", "--mode", "Halftone", "--ht-type", "Dither", "--ald=yes", "--ht-pattern=0"]
    assert scancmd.strip_option(cmd, "ht-type") == ["scanimage", "--mode", "Halftone", "--ald=yes", "--ht-pattern=0"]
    assert scancmd.strip_option(cmd, "ht-pattern")[-1] == "--ald=yes"


def test_buffermode_forced_off():
    opts = OPTS + [{"name": "buffermode", "type": "string", "choices": ["Default", "Off", "On"]}]
    scan = {"color": "gray", "device_options": {"buffermode": "On", "prepick": "On"}}
    cmd, _, info = scancmd.build("fujitsu:x", scan, opts, "/tmp/p_%04d.png")
    i = cmd.index("--buffermode")
    assert cmd[i + 1] == "Off" and info.get("notes")
    old = scancmd.STOP_ON_EMPTY_FEEDER
    try:
        scancmd.STOP_ON_EMPTY_FEEDER = False
        cmd, _, _ = scancmd.build("fujitsu:x", scan, opts, "/tmp/p_%04d.png")
        assert cmd[cmd.index("--buffermode") + 1] == "On"
    finally:
        scancmd.STOP_ON_EMPTY_FEEDER = old
    # Gerät ohne buffermode (z. B. Canon): nichts setzen
    cmd, _, _ = scancmd.build("canon_dr:x", scan, OPTS, "/tmp/p_%04d.png")
    assert "--buffermode" not in cmd
