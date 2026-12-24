<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/logo-dark.svg">
    <img src="logo/logo-light.svg" alt="PDA – Portable Document Audio" width="440">
  </picture>
</h1>

<p align="center"><b>Turns PDFs, e-books and Word documents into audio, offline, on your own box.</b></p>
<p align="center">Works with Project NOMAD</p>
<p align="center">
  <a href="samples/voice-sample.mp3">Hear the voice (15 seconds)</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#install-on-nomad">Install</a>
</p>

PDA also reads articles from your NOMAD's Information Library. The Kokoro voice runs on the box itself, so nothing
you read leaves it, and after the install it needs no internet.

- Open a file, or pick one from NOMAD's **books** folder or the **Information Library** (Kiwix).
- Audio is made a little ahead of where you're listening, so playback has no gaps.
- Make an MP3 of a whole book or one chapter for your phone.
- Notes, bookmarks and your place in every book are kept on the NOMAD.

> **This is a beta.** PDA has only been run on one real NOMAD box, an Intel N100 mini PC
> with NOMAD 1.35. A fresh install and an update were also tested on a virtual computer with NOMAD 1.36.1.
> Not tested yet: a second real NOMAD box, ARM machines, a real phone (only a phone-sized browser window), or
> running next to NOMAD's AI Assistant. Please report what doesn't work.

## Screenshots

![A document open in PDA, with the sentence being read highlighted](screenshots/reader.png)

<br>
<br>

![Browsing the articles in an Information Library book](screenshots/library.png)

<br>
<br>

<img src="screenshots/phone.png" alt="PDA on a phone" width="300">

## Install on NOMAD

Download `portable-document-audio-0.1.5.tar.gz` from this repository's **Releases** page (not GitHub's own "Source code" files,
which unpack to a different folder name). Copy it to the NOMAD box, open a terminal there in the same folder, and
run this one line:

```
tar xzf portable-document-audio-0.1.5.tar.gz && sudo sh portable-document-audio/install.sh
```

It needs internet once and takes a few minutes the first time. It:

1. builds the PDA image on the box (the voice model is built in, so PDA itself never needs internet);
2. adds PDA to NOMAD's **Supply Depot** through NOMAD's own API (the same call the "Add a custom app"
   form makes), with its data in NOMAD storage, NOMAD's `books` and `zim` folders connected (made if they aren't there yet), every CPU
   core, and 1.5 GB of memory;
3. waits for the voice to load and prints the address, e.g. `http://192.168.1.20:8520`.

PDA then has a normal Supply Depot card with Open, Manage, Logs, Stats, Update and Remove.

**Updating:** run the same line with the newer package. It finds the PDA already in NOMAD, even one you
added by hand under another name, and updates it in place. Your library, notes, password and other
settings are kept. If PDA was set to fewer than 2 CPUs, it is raised to all cores.

**Options:** put them before `sh`, e.g. `sudo PDA_PORT=8600 sh portable-document-audio/install.sh`.
`PDA_PORT` (default 8520; if it's taken, NOMAD picks a free one), `PDA_CPUS` (default all cores).

### Manual install (instead of the line above)

Build the image with `sudo docker build -t portable-document-audio:0.1.5 portable-document-audio`, then in NOMAD open
**Supply Depot > Add a custom app** and enter:

| Field | Value |
| --- | --- |
| Image | `portable-document-audio:0.1.5` |
| Port | host `8520` → container `8520` |
| Volume | `/opt/project-nomad/storage/pda` → `/data` |
| Volume | `/opt/project-nomad/storage/books` → `/books` (optional: read books from NOMAD) |
| Volume | `/opt/project-nomad/storage/zim` → `/zim` (optional: browse Information Library books A to Z) |
| Memory | 1.5 GB recommended |
| CPUs | all your cores, e.g. `4` (NOMAD's default of 1 makes the voice slower) |

PDA finds the Information Library by itself over NOMAD's internal network
(`KIWIX=http://nomad_kiwix_server:8080`). It only ever reads the books and zim folders.

## Long books

PDA makes audio only slightly faster than you listen on a small PC. On an Intel N100 with 4 cores, an hour of
audio takes about 55 minutes to make when nothing else is running.

- **Listening:** PDA prepares about 30 minutes ahead of your place and stops there. Documents up to about an hour
  long are converted completely.
- **A whole book or chapter as an MP3:** open **Download** (the arrow at the top right) and pick it. PDA tells you
  how long it will take, and asks first if that's more than 15 minutes. A 10-hour book needs roughly 9 hours. It
  carries on after a restart. **Stop converting**, in the same window, ends it and keeps what's done.
- **Other apps come first:** while NOMAD's other apps, such as the AI Assistant, are using the processor, PDA makes
  only about one sentence a minute ahead of time. What you're listening to right now is still made straight away.
- **Disk space:** an hour of audio takes about 30 MB. PDA stops storing audio when less than 1 GB is free, but you
  can still listen. MP3s made for download are cleared after a day; you can make them again.

## What PDA can't open

PDA reads text. If something has no text in it, PDA says "No readable text found".

- **Video collections.** Books made of videos have no article to read, for example Canadian Prepper,
  Urban Prepper, Learning Self-Reliance and most of the Project NOMAD pack. TED talks do open.
- **Coding exercises.** Interactive lessons such as freeCodeCamp don't open.
- **Scanned PDFs.** A PDF made of page pictures needs text recognition (OCR) first. Some PDFs in the
  Military Medicine book are scans, such as the dental sterilization guide.
- **PDFs locked with a password.** Save a copy without the password first.
- **PDFs with damaged text.** A few open but read as nonsense, because the text stored inside them is
  garbled. The Unit Field Sanitation Team guide in Military Medicine is one.

Tables, picture captions and reference lists are skipped in library articles. Files you open yourself must be
PDF, EPUB, DOCX, TXT or MD, up to 300 MB. Long PDF guides can take up to about 30 seconds to open.

This list comes from trying a few pages in each of 63 Information Library books, so other books and pages may
also fail.

## Settings (environment variables)

| Variable | Default | Meaning |
| --- | --- | --- |
| `PDA_PASSWORD` | empty | Set to require a password (off by default, like other NOMAD apps) |
| `PDA_MODEL` | `full` | `light` uses the smaller int8 voice model |
| `PDA_THREADS` | CPUs given to PDA | CPU threads the voice may use (follows NOMAD's CPU setting) |
| `PDA_CONVERT` | `ahead` | `off`: nothing is made ahead unless you ask for a book or chapter. `all`: every document is converted completely, without asking |
| `PDA_AHEAD_MINUTES` | `30` | How far ahead of your place audio is made |
| `PDA_BUSY_PERCENT` | `20` | PDA steps aside when other apps use more than this much of the processor |
| `PDA_MIN_FREE_MB` | `1024` | Disk space PDA leaves free |
| `KIWIX` | `http://nomad_kiwix_server:8080` | Information Library address |

## Speed test

`docker run --rm portable-document-audio:0.1.5 python bench.py` prints how fast the voice runs on this machine
compared with real time.

An Intel N100 mini PC (4 cores) makes speech at about 1.1 times real time with the `full` model.

## Changes in 0.1.5

- PDA is now called PDA – Portable Document Audio. Updating replaces a PDA installed under the earlier name and keeps
  its library.
- Long books no longer keep the processor busy for a day. PDA works 30 minutes ahead of you, and asks before it
  converts a long book in full.
- PDA steps aside when NOMAD's other apps need the processor. The old low-priority setting didn't do this, because
  Docker gives every app an equal share.
- Project Gutenberg books in the Information Library open the whole book. Before, only the cover page opened.
- Lines with only symbols (`* * *`, `____`) no longer stop playback and conversion.
- PDA gives memory back between sentences (about 0.4 GB in use instead of up to 1.3 GB), and big or damaged
  files can't stop it.
- When the disk is nearly full, PDA says so, stops storing audio and lets you keep listening.
- Long MP3s are put together before the download starts, with progress shown, so the browser doesn't give up.
- Clear messages for locked and damaged files.

## Changes in 0.1.4

- Books uploaded to the books folder with NOMAD's File Browser now open. PDA wasn't allowed to read them.
  If a file still can't be read, PDA now says so plainly instead of failing.
- The installer no longer prints a stray `PORT=` line.
- Screenshots and a note on how long very long books take to convert.

## Changes in 0.1.3

- One-line install and update (`install.sh`), which adds PDA to NOMAD through NOMAD's own API.
- The voice uses only as many threads as the CPUs NOMAD gives PDA. With NOMAD's default of 1 CPU this
  is about 40% faster than 0.1.2 (measured: 1.46x against 1.05x real time on a test machine).
- PDF guide lists in library books are read more reliably, and books that aren't PDF collections are
  remembered, so search doesn't recheck them each time.
- Tests are included in `dev/` (see `dev/TESTING.md`).

## Changes in 0.1.2

- The Information Library window lists each book's articles to browse. Small books show everything; larger
  ones are split by first letter, and the largest, such as Wikipedia, by the first two.
- Books with nothing to read aloud, such as video collections, say so when you pick them.

## Changes in 0.1.1

- Information Library search works with books whose address includes a date, which failed in 0.1.0.
- PDF guide collections (water, food, medicine, knots, post-disaster, Military Medicine) open in PDA.
- LibreTexts textbooks and older CD3WD papers open in PDA.

## Licence

AGPL-3.0. See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md), which lists the voice and the other parts PDA uses.
PDA is an independent add-on, not made, endorsed by or affiliated with Project NOMAD. Project NOMAD is a trademark of
Crosstalk Solutions, LLC. The running app offers its own source at `/api/source`.
