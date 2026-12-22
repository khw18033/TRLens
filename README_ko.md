# TRLens

[English](README.md) | **한국어**

**근거를 직접 확인하며 기술성숙도(TRL) 평가를 검토하는 도구입니다.** TRLens는 기술 보고서에 대한 AI의
TRL 평가를 보여 주고, 판단마다 근거가 된 보고서 페이지를 연결합니다. 부족한 근거를 알려 주며, 전문가의
판단을 AI 결과와 나란히 기록합니다.

![가상 샘플의 평가 결과 화면: TRL 6, 인용한 페이지와 부족한 근거](docs/screenshot-result-ko.png)

*화면의 내용은 사람이 직접 작성한 가상 샘플이며 AI 모델의 결과가 아닙니다.*

## 주요 기능

- **근거 추적:** 인용문을 원본 PDF 페이지 위에 강조해 보여 줍니다. 위치가 확실하지 않으면 그렇다고
  표시합니다.
- **부족한 근거 안내:** 충족하지 못한 기준과 빠진 내용, 이를 보여 줄 수 있는 문서를 알려 줍니다.
- **전문가 검토:** 기술이전 전담조직(TTO) 담당자가 인용문을 하나씩 확인하고, 독립적인 TRL 판단과 피드백을
  남깁니다. AI 결과는 바뀌지 않습니다.
- **보고서:** 자체 평가 보고서와 검토 보고서를 HTML과 JSON으로 저장합니다. AI의 결과와 사람의 입력은
  구분해 표시합니다.
- **보류와 실패 표시:** 평가가 보류되거나 실패하면 TRL 숫자를 보여 주지 않습니다.
- **4개 언어:** 영어, 한국어, 필리핀어, 힌디어를 지원합니다.

## 빠른 시작

Python 3.10 이상이 필요합니다. 샘플 모드는 AI 모델이나 평가 서버 없이 실행됩니다.

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\start_sample.ps1
```

macOS 또는 Linux:

```bash
sh scripts/install.sh
sh scripts/start_sample.sh
```

<http://127.0.0.1:8090>을 열고 오른쪽 위에서 언어를 한국어로 바꾼 뒤, 샘플 목록에서 `solar-pump`를 골라
여세요. 전문가 검토 화면은 오른쪽 위의 TTO 담당자 버튼을 누르고 PIN `2026`을 입력하면 열립니다. 이 PIN은
시연용 화면 두 개를 나누는 용도일 뿐 보안 기능이 아닙니다.

## 내 PDF 평가하기

웹 앱은 AI 모델을 직접 실행하지 않습니다. PDF를 별도의 평가 게이트웨이로 보내며, 그 주소는
`web/config.json`의 `gateway_url`에 적습니다. 게이트웨이는 이 저장소에 들어 있지 않습니다. 해커톤에서 만든
모델 파이프라인이 `model/`에 있지만, 아직 웹 앱과 연결되어 있지 않습니다.

게이트웨이 없이 업로드 과정을 체험하려면 `scripts/start.sh --fake-gateway`(Windows:
`scripts\start.ps1 -FakeGateway`)를 실행하세요. 이때는 PDF 내용과 관계없이 샘플 결과가 나옵니다.

## 구조

| 폴더 | 내용 |
| --- | --- |
| `web/app/` | 서버: FastAPI, SQLite. 업로드 검사, 전송, 검토, 보고서 |
| `web/static/`, `web/templates/` | 화면: 순수 JavaScript 모듈과 PDF.js. 빌드 과정 없음 |
| `model/participant_module/` | 해커톤 모델 파이프라인: 구절 검색, 순위 재조정, 소형 언어 모델의 판단 |
| `samples/` | 가상 보고서와 평가 예시, 이를 만드는 스크립트 |
| `web/tests/` | 서버, 화면 문구, 브라우저 테스트 |

## 테스트

Node.js 22 이상과 Chrome 또는 Edge도 필요합니다.

```bash
sh scripts/install.sh --dev
sh scripts/test.sh
```

Windows에서는 `scripts\install.ps1 -Dev`와 `scripts\test.ps1`을 사용하세요.

## 배경

TRLens는 LINK 팀이 제2회 APCTT 해커톤 2026(AI for Technology Readiness)에 낸 출품작을 바탕으로 합니다.
LINK 팀은 2026년 12월 16~17일 인도 뭄바이 IIT Bombay에서 열린 본선에 참가했습니다.

| 팀원 | 역할 |
| --- | --- |
| 김현우 ([@khw18033](https://github.com/khw18033)) | 화면과 근거 표시 |
| 이대규 ([@daegyu10](https://github.com/daegyu10)) | 백엔드와 게이트웨이 연동 |
| 진나영 ([@JNY03](https://github.com/JNY03)) | 테스트 데이터, 검증, 제출 |

해커톤 이후 달라진 점: 샘플 데이터를 새로 만들었고, 대회 서버 없이 샘플 모드로 실행할 수 있으며, 이름과
로고를 바꿨습니다.

### 수상

**제2회 APCTT 해커톤 2026 혁신상(Innovation Award)** (본선: 2026년 12월 16~17일, 인도 뭄바이 IIT Bombay).
대회는 유엔 아시아태평양경제사회위원회(UN ESCAP) 산하 아시아태평양기술이전센터(APCTT)가 주최했으며,
한국·인도·필리핀에서 878개 팀이 참가해 20개 팀이 본선에 올랐습니다. 근거: 국립한밭대학교 보도
「국립한밭대 학생들, 유엔 APCTT 해커톤 '우수상·혁신상' 수상」(2026년 12월 22일),
[한밭People](https://www.hanbat.ac.kr/bbs/BBSMSTR_000000000055/view.do).

## 한계

- 텍스트가 들어 있는 영어 보고서만 평가할 수 있습니다. 스캔한 페이지에서는 근거를 찾을 수 없습니다.
- 한 번의 평가에 PDF를 최대 3개, 합계 300쪽, 80MB까지 넣을 수 있습니다. 파일당 한도는 50MB입니다.
- 자신의 컴퓨터에서 실행하는 앱입니다. 사용자 계정 기능이 없으므로 인터넷에 공개해 운영하지 마세요.
- AI 평가는 전문가의 판단을 돕는 자료이며 이를 대신하지 않습니다.

## 확장 계획

사용자 계정, 대시보드, 전문가 검토 요청 등 앞으로 추가하려는 기능은 [docs/ROADMAP_ko.md](docs/ROADMAP_ko.md)에
정리했습니다. 아직 구현되지 않은 계획입니다.

## 라이선스

[MIT](LICENSE), Copyright (c) 2026 LINK. TRL 기준 문구는 APCTT 참가자 키트(MIT, Copyright (c) 2026 APCTT)에서
가져왔습니다. 이를 포함한 외부 구성요소는 [THIRD_PARTY_NOTICES.md](web/THIRD_PARTY_NOTICES.md)에 정리했습니다.

이 프로젝트는 독립 프로젝트입니다. APCTT, ESCAP, 유엔의 공식 서비스가 아니며 이들 기관의 보증을 받지
않았습니다.
