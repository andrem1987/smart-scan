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


def test_unknown_device_gives_clear_message(fake):
    with pytest.raises(OSError, match="Agent-Container neu starten"):
        sb.Handle("fujitsu:fi-6130dj:999")
    assert fake.refreshes == 1


def test_other_errors_not_retried(fake):
    fake.open = lambda name: (_ for _ in ()).throw(RuntimeError("Device busy"))
    with pytest.raises(RuntimeError, match="Device busy"):
        sb.Handle("fujitsu:fi-6130dj:111")
    assert fake.refreshes == 0
