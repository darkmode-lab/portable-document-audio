"""Is the rest of the box busy? Lets background conversion step aside for NOMAD's other apps.

Docker gives every app an equal share of the processor, whatever priority a program asks for inside
its own container. So a low priority alone (PDA_NICE) doesn't help the AI Assistant: PDA has to stop
between sentences while others need the processor.
"""
import os
import time

BUSY = float(os.environ.get("PDA_BUSY_PERCENT") or 20) / 100   # of the box, used by anything but PDA
LOOK = 1.5         # seconds per look
MAX_WAIT = 60      # then make one sentence anyway, so conversion always moves on


class Neighbours:
    def __init__(self):
        self.cores = os.cpu_count() or 1
        self._mark = self._read()
        self._stopped = None    # when we stepped aside

    @staticmethod
    def _read():
        """(clock, box CPU seconds, PDA CPU seconds)"""
        try:
            with open("/proc/stat") as f:   # the whole box: user nice system idle iowait irq softirq steal
                v = [int(x) for x in f.readline().split()[1:9]]
            box = (v[0] + v[1] + v[2] + v[5] + v[6]) / os.sysconf("SC_CLK_TCK")
        except (OSError, ValueError, IndexError):
            box = 0.0
        t = os.times()
        return time.monotonic(), box, t.user + t.system + t.children_user + t.children_system

    def _others(self):
        """Share of the box used by everything except PDA since the last look."""
        t0, box0, own0 = self._mark
        self._mark = t1, box1, own1 = self._read()
        return max(0.0, (box1 - box0) - (own1 - own0)) / max(0.1, t1 - t0) / self.cores

    def worked(self):
        """Call after making a sentence."""
        if self._stopped is not None:
            self._stopped = time.monotonic()

    def busy(self):
        """True to wait. Looks back over the last sentence, or for a moment if already waiting."""
        if self._stopped is None and time.monotonic() - self._mark[0] < 60:
            if time.monotonic() - self._mark[0] < LOOK or self._others() < BUSY:
                return False
            self._stopped = time.monotonic()
            return True
        if self._stopped is None:       # nothing measured lately
            self._read_now()
        elif time.monotonic() - self._stopped > MAX_WAIT:
            return False
        time.sleep(LOOK)
        if self._others() < BUSY:
            self._stopped = None
            return False
        self._stopped = self._stopped or time.monotonic()
        return True

    def _read_now(self):
        self._mark = self._read()
