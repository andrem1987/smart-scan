"""Log-Zeilen ohne Job-Bezug (z. B. Randbereinigung) werden dem laufenden Job zugeordnet."""
import logging

from smartscan_common.logship import LogShipper, job_context


class _NoClient:
    def request(self, *a, **k):
        raise OSError("offline")


def test_job_context_prefix():
    h = LogShipper(_NoClient())
    lg = logging.getLogger("smartscan.test")
    lg.addHandler(h)
    lg.setLevel(logging.INFO)
    try:
        with job_context("8e79b416-1234"):
            lg.info("Rand bereinigt: unten 2.3 mm")
            lg.info("Job 8e79b416, Seite 1: Schräglage")
        lg.info("ohne Job")
    finally:
        lg.removeHandler(h)
    e = list(h.buf)
    assert e[0]["msg"] == "Job 8e79b416: Rand bereinigt: unten 2.3 mm" and e[0]["job"] == "8e79b416"
    assert e[1]["msg"] == "Job 8e79b416, Seite 1: Schräglage" and e[1]["job"] == "8e79b416"
    assert "job" not in e[2] and e[2]["msg"] == "ohne Job"
