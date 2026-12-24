# Testing PDA

None of these files go into the PDA image. All run on a Linux machine with Docker.

| File | What it checks |
| --- | --- |
| `make_test_books.py` | Makes a PDF with chapters, an EPUB and a Word file for the books folder |
| `make_test_zim.py` | Save it as `test.zim`. Makes a small Wikipedia-style library book (infobox, references, navbox) |
| `make_pdf_zim.py` | Makes a library book shaped like NOMAD's zimgit PDF collections (database.js with true/null values) |
| `make_browse_zims.py` | Makes a 3,840-article book with a dated name (letters and second letters) and a video-only book |
| `policy_test.py` | What is converted and when, stopping, a nearly full disk, failing sentences, leftovers from a power cut. Fast stand-in voice, no Docker: `python dev/policy_test.py app` |
| `ui/ui_test.py` | 16 browser checks on desktop and phone sizes: books folder, playback, voice change, MP3 download, library search, A-to-Z browsing, video-only message, phone layout |
| `nomad-mock/mock_nomad.py` | Stand-in for NOMAD's Command Center API (rules copied from NOMAD 1.36.0), to test `install.sh` |
| `nomad-mock/kiwix_proxy.py` | Stands in for `nomad_kiwix_server` on the test network |

## Install test (no NOMAD box needed)

```
docker network create project-nomad_default
mkdir -p /tmp/nstore/books /tmp/nstore/zim          # copy test books and ZIMs in
docker run -d --name nomad_admin -v /tmp/nstore:/app/storage python:3.12-slim-bookworm sleep infinity
kiwix-serve --port 8099 /tmp/nstore/zim/*.zim &
docker run -d --name nomad_kiwix_server --network project-nomad_default --add-host host.docker.internal:host-gateway \
  -v "$PWD/dev/nomad-mock:/m:ro" python:3.12-slim-bookworm python /m/kiwix_proxy.py http://host.docker.internal:8099
sudo python3 dev/nomad-mock/mock_nomad.py /tmp/nstore &
sudo sh install.sh
```

Covered in 0.1.3: fresh install; running it again (update); updating a PDA added by hand under another
name with 1 CPU and a password (settings kept, CPUs raised); port 8520 taken (NOMAD's suggested port
used); NOMAD not running (clear message).

## Browser test

```
docker run --rm --network host --ipc=host -v "$PWD/dev/ui:/t:ro" -v /tmp/shots:/out \
  mcr.microsoft.com/playwright/python:v1.66.1-noble \
  sh -c "pip install -q playwright==1.66.1 && python3 /t/ui_test.py http://localhost:8520 /tmp/shots"
```

The browser test expects the test books in the books folder and the test ZIMs in the library.

## Tested for 0.1.5

- On the one real NOMAD box's hardware (Intel N100, 4 cores), in a private copy with NOMAD's limits: a full
  disk, a hard kill mid-book, damaged and locked files, long EPUB and Word books, sharing the processor.
- On a virtual computer (Ubuntu 24.04, 4 cores, 4 GB) with a fresh NOMAD 1.36.1: install from the README, update
  from 0.1.4, power cut mid-book, sharing the processor between containers, five library books.

## Not covered (needs other hardware)

A second physical NOMAD box, ARM, a real phone, and running alongside the AI Assistant itself (a stand-in busy
app was used).
