# TRLens

**English** | [한국어](README_ko.md)

**Evidence-first review of Technology Readiness Level (TRL) assessments.** TRLens shows an AI's TRL
assessment of a technical report, links every finding to the page it rests on, points out missing
evidence, and records an expert's own judgement next to the AI's.

![Assessment result of a fictional sample: TRL 6, with cited pages and evidence gaps](docs/screenshot-result.png)

*The screenshot shows fictional sample data written by hand, not a result of the AI model.*

## What it does

- **Traceable evidence:** each quotation is highlighted on its original PDF page. If it cannot be
  located with certainty, the screen says so.
- **Evidence gaps:** criteria that are not met, what is missing, and which documents would show it.
- **Human review:** a technology transfer office (TTO) officer checks each quotation, records an
  independent TRL and leaves feedback. The AI result is never changed.
- **Reports:** self-assessment and reviewed reports in HTML and JSON, with AI and human input kept apart.
- **Honest failure:** when the assessment abstains or fails, no TRL number is shown.
- **Four languages:** English, Korean, Filipino and Hindi.

## Quick start

You need Python 3.10 or newer. Sample mode needs no AI model and no assessment server.

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\start_sample.ps1
```

macOS or Linux:

```bash
sh scripts/install.sh
sh scripts/start_sample.sh
```

Open <http://127.0.0.1:8090>, choose `solar-pump` and select **Open sample**. To try the expert review,
select **TTO officer** and enter the PIN `2026`. The PIN only separates the two demo views; it is not a
security feature.

## Assessing your own PDFs

The web app does not run the AI model itself. It sends PDFs to a separate assessment gateway, whose
address you set as `gateway_url` in `web/config.json`. No gateway is included. The model pipeline from
the hackathon is in `model/`, but it is not connected to the web app yet.

To try uploading without a gateway, run `scripts/start.sh --fake-gateway` (Windows:
`scripts\start.ps1 -FakeGateway`). It returns sample results whatever the PDF says.

## How it is built

| Folder | Content |
| --- | --- |
| `web/app/` | Server: FastAPI and SQLite. Upload checks, sending, reviews and reports |
| `web/static/`, `web/templates/` | Screen: plain JavaScript modules and PDF.js, no build step needed |
| `model/participant_module/` | Hackathon model pipeline: passage retrieval, reranking and a small language model as judge |
| `samples/` | Fictional reports and example assessments, with the script that makes them |
| `web/tests/` | Server, screen text and browser tests |

## Tests

The tests also need Node.js 22 or newer and Chrome or Edge.

```bash
sh scripts/install.sh --dev
sh scripts/test.sh
```

On Windows, use `scripts\install.ps1 -Dev` and `scripts\test.ps1`.

## Background

TRLens is based on the entry that team LINK built for the 2nd APCTT Hackathon 2026: AI for Technology
Readiness. The team took part in the final on 16–17 December 2026 at IIT Bombay, Mumbai.

| Member | Role |
| --- | --- |
| Hyunwoo Kim ([@khw18033](https://github.com/khw18033)) | Front end and evidence display |
| Daegyu Lee ([@daegyu10](https://github.com/daegyu10)) | Back end and gateway integration |
| Nayoung Jin ([@JNY03](https://github.com/JNY03)) | Test data, verification and submission |

Changed since the hackathon: original sample data, a sample mode that runs without the event's server,
and a new name and logo.

### Award

**Innovation Award, 2nd APCTT Hackathon 2026 (final, 16–17 December 2026, IIT Bombay, Mumbai).**
The hackathon was organized by APCTT, a regional institution of UN ESCAP. 878 teams from Korea, India
and the Philippines entered, and 20 teams reached the final. Source: Hanbat National University news,
"국립한밭대 학생들, 유엔 APCTT 해커톤 '우수상·혁신상' 수상" (22 December 2026),
[한밭People](https://www.hanbat.ac.kr/bbs/BBSMSTR_000000000055/view.do).

## Limits

- Reports must be in English and contain a text layer; scanned pages give no evidence.
- One assessment takes up to 3 PDFs, 300 pages and 80 MB in total, with 50 MB per file.
- The app is meant to run on your own computer. It has no user accounts, so do not host it publicly.
- An AI assessment supports an expert's decision and does not replace it.

## Roadmap

Planned features, such as user accounts, dashboards and expert review requests, are described in
[docs/ROADMAP_ko.md](docs/ROADMAP_ko.md) (in Korean). None of them are built yet.

## License

[MIT](LICENSE), Copyright (c) 2026 LINK. The TRL criteria wording comes from the APCTT participant kit
(MIT, Copyright (c) 2026 APCTT). This and other third-party components are listed in
[THIRD_PARTY_NOTICES.md](web/THIRD_PARTY_NOTICES.md).

This is an independent project. It is not an official service of, or endorsed by, APCTT, ESCAP or the
United Nations.
