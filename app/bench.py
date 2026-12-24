"""Speed test for this machine: how fast each voice model runs compared with real time.

Run on the NOMAD box:  docker run --rm portable-document-audio:<version> python bench.py
Above 1.0x means audio is made faster than it plays.
"""
import os
import resource
import sys
import time

from speech import Speaker, usable_cpus

TEXT = [
    "Water is the first priority in any emergency, because a person can survive only about three days without it.",
    "Store at least four litres per person per day, and rotate stored water every six months.",
    "Bring water to a rolling boil for one minute; at altitudes above two thousand metres, boil it for three minutes.",
    "Chlorine dioxide tablets work in about thirty minutes, while iodine is less effective against Cryptosporidium.",
    "Dr. Smith's field guide, published in 2001, lists twelve ways to find water in dry country.",
]


def run(model, threads):
    sp = Speaker(model=model, threads=threads)
    while not (sp.ready or sp.error):
        time.sleep(0.2)
    if sp.error:
        print(f"{model}: {sp.error}")
        return
    audio = work = 0.0
    for t in TEXT * 2:
        t0 = time.monotonic()
        x = sp.synth(t, "af_heart", listener=True)
        work += time.monotonic() - t0
        audio += len(x) / 24000
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"{model:5} model, {threads} threads: {audio / work:4.2f}x real time "
          f"({audio:.0f}s of speech in {work:.0f}s), peak memory so far {rss:.0f} MB", flush=True)


if __name__ == "__main__":
    cpus = usable_cpus()
    print(f"CPU threads PDA may use: {cpus} (of {os.cpu_count()} in this machine)", flush=True)
    models = sys.argv[1:] or ["full", "light"]
    for m in models:
        run(m, cpus)
