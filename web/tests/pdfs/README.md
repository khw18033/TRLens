# Test PDFs

Made by `web/tests/make_test_pdfs.py` (standard library only, except `encrypted.pdf`, which needs pypdf).
All text is synthetic.

| File | Content | Expected at upload |
| --- | --- | --- |
| `ok_short.pdf` | 3-page text report | accepted |
| `multi_a.pdf`, `multi_b.pdf`, `multi_c.pdf` | three documents of one technology | accepted together |
| `too_many_pages.pdf` | 301 pages | refused: more than 300 pages |
| `objstm_301.pdf` | 301 pages, page objects inside compressed object streams (PDF 1.5) | refused: more than 300 pages |
| `resaved_160.pdf` | 160 pages, every page object rewritten by an incremental update | accepted as 160 pages |
| `encrypted.pdf` | needs a password | refused: encrypted |
| `truncated.pdf` | the first half of `ok_short.pdf` | refused: damaged |
| `fake.pdf` | plain text named `.pdf` | refused: damaged |
| `scanned.pdf` | one image, no text layer | accepted with a warning |
| `non_english.pdf` | French text | accepted with a warning |
| `korean.pdf` | Korean text, font not embedded | accepted with a warning |
| `span_hard.pdf` | two columns, line-end hyphens, a table | accepted |
| `too_large.pdf` | 51 MiB, not committed (`--large`) | refused: larger than 50 MiB |
| `long_300.pdf` | 300 heavy pages, not committed (`--long`) | accepted |

Pages must be counted with a PDF reader. Counting `/Type /Page` in the bytes gives 0 for
`objstm_301.pdf` and 320 for `resaved_160.pdf`.

`span_hard.expected.json` lists quotations from `span_hard.pdf` that are hard to locate, with the
difficulty each one tests. One of them is not in the document and must end as "location not found".
