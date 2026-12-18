"""Zweiter Scanner, der nach dem Agent-Start dazukommt: sane_open meldet „Invalid argument“,
bis die Geräteliste im Prozess neu eingelesen wurde."""
import pytest

from smartscan_agent import sanebackend as sb


class FakeDev:
    def get_options(self):
        return [(1, "scan", "Scan", "", 0, 0, 4, sb.CAP_HARD_SELECT, None)]

    def close(self):
        pass


class FakeSane:
    def __init__(self, known):
        self.known, self.attached, self.refreshes = set(known), set(), 0

    def init(self):
        return (1, 1, 0, 0)

    def get_devices(self, local_only=False):
        self.refreshes += 1
        self.known |= self.attached
        return [(d, "FUJITSU", "fi-6130dj", "scanner") for d in sorted(self.known)]

    def open(self, name):
        if name not in self.known:
            raise RuntimeError("Invalid argument")
        return FakeDev()


@pytest.fixture
def fake(monkeypatch):
    f = FakeSane({"fujitsu:fi-6130dj:111"})
    monkeypatch.setattr(sb, "sane", f)
    monkeypatch.setattr(sb, "HAVE_SANE", True)
    monkeypatch.setattr(sb, "_initialized", False)
    return f


def test_second_scanner_found_after_refresh(fake):
    assert sb.Handle("fujitsu:fi-6130dj:111").sensors
    fake.attached.add("fujitsu:fi-6130dj:222")          # später eingesteckt, scanimage sieht ihn
    h = sb.Handle("fujitsu:fi-6130dj:222")
    assert fake.refreshes == 1 and [o["name"] for o in h.options] == ["scan"]


def test_unknown_device_raises_not_in_process(fake):
    with pytest.raises(sb.NotInProcess):
        sb.Handle("fujitsu:fi-6130dj:999")
    assert fake.refreshes == 1


FAKE_SANE = """
KNOWN = {"fujitsu:fi-6130dj:222"}
def init(): return (1, 1, 0, 0)
def get_devices(local_only=False): return [(d, "FUJITSU", "fi-6130dj", "scanner") for d in KNOWN]
class _Raw:
    def get_option(self, idx): return idx == 1
class _Dev:
    dev = _Raw()
    def get_options(self):
        return [(1, "scan", "Scan", "", 0, 0, 4, 2, None), (2, "page-loaded", "Paper", "", 0, 0, 4, 2, None)]
    def close(self): pass
def open(name):
    if name not in KNOWN:
        raise RuntimeError("Invalid argument")
    return _Dev()
"""


def test_backend_falls_back_to_helper_process(fake, tmp_path, monkeypatch):
    """Im Agent-Prozess unsichtbar (libusb ohne Hotplug im Container) → frischer Hilfsprozess sieht ihn."""
    from smartscan_agent.backends import SaneBackend
    (tmp_path / "sane.py").write_text(FAKE_SANE)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    be = SaneBackend()
    h = be.open("fujitsu:fi-6130dj:222")            # Agent-Prozess (fake) kennt ihn nicht
    try:
        assert "fujitsu:fi-6130dj:222" in be.proc_devices
        assert [o["name"] for o in h.sensors] == ["scan", "page-loaded"]
        assert h.read_sensors() == {"scan": True, "page-loaded": False}
    finally:
        h.close()
    assert h.proc.poll() is not None                   # Hilfsprozess beendet → Gerät frei
    with pytest.raises(OSError, match="aus- und wieder einschalten"):
        be.open("fujitsu:fi-6130dj:999")               # auch der Hilfsprozess findet ihn nicht


def test_other_errors_not_retried(fake):
    fake.open = lambda name: (_ for _ in ()).throw(RuntimeError("Device busy"))
    with pytest.raises(RuntimeError, match="Device busy"):
        sb.Handle("fujitsu:fi-6130dj:111")
    assert fake.refreshes == 0
