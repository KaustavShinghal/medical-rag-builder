# Offline page recognition and transcript review

The optional local OCR adapter adds a provisional page-reading workflow to the builder. It recognizes text with the locally installed Tesseract executable and rasterizes individual PDF pages with the locally installed Poppler `pdftoppm` executable. It accepts staged JPEG and PNG images and PDF pages registered in the builder. It can also stage a full-page UTF-8 transcript supplied by the operator without either executable.

OCR can misread handwriting, decimals, minus signs, inequality symbols, units, dates, names and table columns. The adapter makes no interpretation or clinical assertion. Check the whole physical page and its identity before using a reading to create a finding, especially when a previous interpretation conflicts with the original.

## Check local requirements

Run in the same Python 3.12 environment as `medical-memory`:

```sh
python -m medrag.offline_ocr doctor
```

`doctor` checks the availability of Pillow, pypdf, Tesseract, `pdftoppm` and installed Tesseract language packs. For optional Python dependencies, use the project's `ocr` extra (`python -m pip install '.[ocr]'`) after checking what is already installed. Installation may require package-source access. Pillow is required for OCR. PDF OCR also needs pypdf for the staged page inventory and `pdftoppm` for rasterization. Use a trusted installation of those tools and language assets on the local device. The adapter has no installer or downloader and does not contact a service. The executables must be available on the local PATH, and any `TESSDATA_PREFIX` must identify the local language assets. English uses `eng`. Other local packs may be used and combined, for example `eng+hin`, if `doctor` lists both. If image OCR is unavailable, the supplied-transcript workflow below still works.

## Stage the original and select a page

Use a private existing profile outside the code checkout. For a trial, use a fictional image or scan. The commands below use placeholders for private paths, source IDs and candidate digests. Substitute your actual values.

```sh
medical-memory --profile PROFILE add PRIVATE_IMAGE_OR_PDF
medical-memory --profile PROFILE sources
medical-memory --profile PROFILE show SOURCE_ID --page 1
```

For a PDF, make sure the staged source has a readable page inventory. If it was originally staged while pypdf was absent, stage the same original again with pypdf available to populate the inventory. Locked, damaged or unconfirmed page inventories are held. A page without a text layer can still be recognized from a valid scanned PDF.

Preview a staged image or PDF page:

```sh
python -m medrag.offline_ocr --profile PROFILE preview SOURCE_ID --page 1 --language eng
```

Use the exact page-level source ID from `sources`, or the document ID with a one-based `--page` number. For a multi-page PDF, repeat the command for other selected pages. Each invocation processes only the selected page. The preview reports a candidate digest, artifact path, character count, crop and orientation details, and whether an existing reading is present. Previewing leaves the original, current reading, attribution, assertions and active publication policy untouched.

## Improve difficult scans

JPEG camera orientation is applied from EXIF first. Use `--rotate 90`, `--rotate 180` or `--rotate 270` to rotate the resulting page clockwise. Tesseract segmentation mode `3` is the default automatic layout mode. `6` can help a uniform block of printed text and `11` can help scattered text. Modes `4`, `7`, `12` and `13` are also available. A segmentation setting may omit parts of the page.

```sh
python -m medrag.offline_ocr --profile PROFILE preview SOURCE_ID --page 1 --rotate 90 --psm 6
python -m medrag.offline_ocr --profile PROFILE preview SOURCE_ID --page 1 --crop 40 120 900 800 --psm 6
```

Crop order is left, top, right, bottom in pixels of the oriented page before the final OCR resize. For a PDF, its longer rasterized edge is scaled to 3,000 pixels. The reported `oriented_size` is the width and height after EXIF and explicit rotation. `ocr_size` reports the final OCR raster dimensions. Transparency is composited over white. Crop coordinates must stay within the selected raster. A crop can help recover a small region, but it omits the rest of the page and cannot be accepted by itself as a full-page reading.

The adapter applies bounded input and output sizes, a 40-million-pixel image limit, a final OCR long-edge limit of 4,000 pixels, and time limits for child processes. A blank or failing OCR result creates no candidate. Use a different validated orientation or supply a human transcription. Do not guess an unreadable value.

## Inspect and review

The result of `preview` is a provisional candidate. It lives at `PROFILE/ocr-candidates/CANDIDATE_DIGEST.json`. Open this sensitive file locally in a text editor, or explicitly print its contents to a private terminal:

```sh
python -m medrag.offline_ocr --profile PROFILE inspect CANDIDATE_DIGEST
```

Compare the candidate against the entire original page, retaining the correct printed words, numbers, signs, dates and units. If OCR missed or misread anything, prepare a complete corrected UTF-8 plaintext reading in an access-controlled local directory. Do not edit the candidate JSON itself, because its digest binds the original result. A deliberate human correction is supplied separately during acceptance.

For a full-page candidate that exactly matches the original:

```sh
python -m medrag.offline_ocr --profile PROFILE accept CANDIDATE_DIGEST --reviewer "Operator Name" --confirm-original
```

For a corrected reading, including every crop candidate, use `--file` with the complete reviewed page transcript:

```sh
python -m medrag.offline_ocr --profile PROFILE accept CANDIDATE_DIGEST --reviewer "Operator Name" --confirm-original --file CORRECTED_UTF8
```

The adapter independently verifies the original SHA-256 hash and checks the candidate against the profile, source, page, existing reading and page review state. If a candidate is stale, create a fresh candidate and repeat review. Two competing candidates cannot silently overwrite one another. Accepting the same candidate again with identical accepted text is safe to retry.

If a different reading already exists, acceptance requires `--replace-existing` in addition to the review confirmation. A replacement appends a new operator reading revision and preserves the prior version. Check the old reading and the change's impact before explicitly choosing this option. An accepted reading changes the profile and deactivates any active published policy. Existing attribution and assertions for the old reading require fresh review. Identical text is a no-op and preserves approvals. The candidate action itself never grants attribution or approves assertions.

After accepting a complete reading, use the regular builder `show`, `identity`, `draft` and `review` workflow in the [operator guide](operator.md). Continue to hold uncertain identity or content. OCR candidate review does not substitute for the identity and field checks required for each clinical assertion.

## Supply a transcript without OCR tools

The same conflict-aware candidate workflow supports a complete UTF-8 page transcript produced privately by a human operator. Stage a valid original and use:

```sh
python -m medrag.offline_ocr --profile PROFILE supply SOURCE_ID --page 1 --file PRIVATE_TRANSCRIPT_UTF8
```

Then review and accept the candidate using the same steps above. It remains provisional until accepted and does not require Tesseract, Pillow or Poppler.

## Private files and backups

The OCR adapter streams the verified source bytes and computed raster through local pipes. It does not intentionally create intermediate raster files or print source text during a preview. Candidate JSON files contain sensitive, unencrypted text and source binding metadata. They are stored only under the selected profile directory. Local filesystem permissions, encryption, backup and sync settings are still the operator's responsibility. `inspect` explicitly prints private text, so avoid shared terminals, transcripts and screenshots. Supplied or corrected UTF-8 files are controlled by the operator and can create additional sensitive copies.

Accepted reading provenance is recorded with the local reading in the profile, including the candidate digest, local recognition parameters, reviewer and correction indicator. The normal profile backup contains accepted profile state and originals. It excludes provisional candidate JSON artifacts, which need separate protected retention if you want to keep them. These candidates are never part of the approved MCP serving policy. Candidate content remains sensitive after acceptance or supersession. Consult [Privacy](../PRIVACY.md) before retaining, backing up or disposing of any copies.

For printed-text limitations and preparation, see [Tesseract's quality guide](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html). The local smoke checks used newly generated printed samples. They do not estimate accuracy for a particular doctor's handwriting.
