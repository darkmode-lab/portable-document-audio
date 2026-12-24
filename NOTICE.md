# PDA – Portable Document Audio

Copyright (C) 2026 the PDA authors.

This program is free software: you can redistribute it and/or modify it under the terms of the
GNU Affero General Public License version 3 (see LICENSE). If you run a modified version for others
over a network, you must offer them its source code. PDA does this through the "Source code" link
in its library panel (`/api/source`).

## Third-party components

This repository holds only PDA's own code. The parts below are downloaded from their publishers when the
image is built, and each keeps its own licence.

| Component | Licence |
| --- | --- |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) voice model and voices (hexgrad) | Apache-2.0 |
| [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) and its converted model files | MIT (code), Apache-2.0 (model) |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT |
| [eSpeak NG](https://github.com/espeak-ng/espeak-ng) (packaged by espeakng-loader) | GPL-3.0-or-later |
| [phonemizer](https://github.com/bootphon/phonemizer) | GPL-3.0-or-later |
| [PyMuPDF / MuPDF](https://github.com/pymupdf/PyMuPDF), with PyMuPDF4LLM and PyMuPDF Layout | AGPL-3.0 |
| [EbookLib](https://github.com/aerkalov/ebooklib) | AGPL-3.0-or-later |
| [python-docx](https://github.com/python-openxml/python-docx), Beautiful Soup, Soup Sieve | MIT |
| [lxml](https://lxml.de/) | BSD-3-Clause |
| [soundfile](https://github.com/bastibe/python-soundfile) | BSD-3-Clause |
| libsndfile, with LAME and mpg123 (inside soundfile) | LGPL-2.1 / LGPL |
| [NumPy](https://numpy.org) | BSD-3-Clause and others |
| attrs, cffi, dlinfo, PyYAML, tabulate | MIT / MIT-0 |
| cloudpickle, joblib, NetworkX, protobuf, psutil, pycparser | BSD-3-Clause |
| FlatBuffers, packaging | Apache-2.0 (packaging: or BSD-2-Clause) |
| typing_extensions | PSF-2.0 |
| [python](https://hub.docker.com/_/python) base image (Python, Debian) | PSF-2.0 and Debian package licences |

The Kokoro authors list these CC BY recordings among their training data: Koniwa `tnc` (CC BY 3.0) and
SIWIS (CC BY 4.0).

PDA is an independent add-on, not made, endorsed by or affiliated with Project NOMAD. Project NOMAD is a trademark of
Crosstalk Solutions, LLC. Project NOMAD, Kiwix and the Information Library books are not part of PDA. The library screenshot shows
question titles from The Great Outdoors Stack Exchange (CC BY-SA).
