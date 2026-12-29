# F2·F3 설계 초안: 계정(로그인·권한)과 대시보드

> **상태: 초안 (khw 브랜치).** 팀 검토 전이며 코드는 아직 바뀌지 않았습니다.
> [확장 계획](ROADMAP_ko.md) 4절의 **0단계(설계 확정)** 에 해당하는 문서로, 1단계(F2 + F5)와
> 2단계(F3)를 구현하기 전에 합의할 내용을 정리합니다. F4(검토 요청·소견 전달)는 이 문서의 범위가
> 아니며, F4가 나중에 붙을 자리만 남겨 둡니다.
>
> 각 절의 **[결정 필요]** 표시는 팀원 의견이 필요한 부분입니다. 제안한 기본안이 있으면 함께 적었습니다.

## 1. 지금 코드에서 출발점이 되는 것

| 위치 | 현재 동작 | 이 설계와의 관계 |
| --- | --- | --- |
| `web/app/db.py` | SQLite 파일 하나(`data/trlens.db`), 테이블 `cases`·`documents`·`feedback`. 스키마는 `CREATE TABLE IF NOT EXISTS`로만 만듦 | 테이블 추가 + 기존 DB를 고치는 마이그레이션이 필요 |
| `cases.uploaded_by` | `developer` 또는 `tto` | 계정이 생겨도 "올릴 때의 역할" 기록으로 유지 |
| `web/app/models.py` | `config.json`을 pydantic으로 읽음. 모르는 키는 거부 | 계정 기능 설정 키를 여기에 추가 |
| `web/app/main.py` | 경로 24개(그중 `/api` 20개). 서버는 요청한 사람을 전혀 확인하지 않음 | 모든 `/api/*`에 권한 확인을 붙임 (5절) |
| `web/static/js/role.js`, `config.js` | 브라우저에서 PIN `2026`을 비교해 TTO 화면으로 전환 | 서버 모드에서는 PIN 대신 로그인한 계정의 역할을 씀 |
| `web/static/js/state.js` `visible()` | 일반 화면에서는 `uploaded_by === "developer"`인 건만 보여 줌 (화면에서만 거름) | 서버 모드에서는 서버가 걸러서 보냄 |
| `scripts/start.*` | 서버는 `127.0.0.1`에만 열림 | 서버 모드는 다른 컴퓨터의 접속을 받으므로 HTTPS 프록시 전제 (7절) |
| `web/tests/test_backend.py` | `TestClient`와 임시 `config.json`으로 API를 시험 | 기존 테스트는 계정 기능을 끈 상태로 그대로 통과해야 함 |

## 2. 실행 모드와 설정

로드맵 F5의 세 가지 실행 모드를 설정 키 하나로 나눕니다.

```jsonc
// web/config.json
{
  "gateway_url": "...",
  "accounts": "off",          // "off" (기본값) | "server"
  "session_hours": 12,        // server 모드에서만 사용
  "allow_signup": true        // server 모드에서 누구나 가입 가능한지
}
```

| `accounts` | 대상 | 동작 |
| --- | --- | --- |
| `off` (기본값) | 샘플/데모 모드, 개인 모드 | **지금과 완전히 같음.** 로그인 화면 없음, PIN 전환 유지, 권한 확인 없음 |
| `server` | 기관에 설치해 여럿이 사용 | 로그인 필수, PIN 비활성화, 서버가 모든 요청의 권한을 확인 |

- 기본값이 `off`이므로 기존 사용자와 기존 테스트는 아무것도 바꾸지 않아도 됩니다.
- `server` 모드와 샘플 모드(`samples: true`)를 함께 켜면 서버가 시작하지 않고 오류를 냅니다. 샘플 모드는
  데모 PIN을 전제로 하므로, 함께 쓰면 설정 실수로 보안이 약해질 수 있기 때문입니다.
- 로드맵의 "개인 모드 + 로컬 계정 1개"는 만들지 않는 것을 제안합니다. 혼자 쓰는 컴퓨터에서는 계정이 지켜
  주는 것이 거의 없고, 모드가 하나 늘면 테스트할 조합도 늘어납니다.
  **[결정 필요]** 개인 모드에 로컬 계정이 필요한 경우가 있는지.

## 3. 데이터 모델

### 3.1 새 테이블

```sql
CREATE TABLE users (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    id            TEXT NOT NULL UNIQUE,          -- "u<seq>"
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL,
    organization  TEXT,                          -- 소속 기관 (TTO 승인 판단 자료)
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL,                 -- developer | tto | admin  (실제로 가진 권한)
    requested_role TEXT NOT NULL,                -- developer | tto        (가입할 때 고른 것)
    tto_status    TEXT NOT NULL DEFAULT 'none',  -- none | pending | approved | rejected
    disabled      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE sessions (
    token_hash  TEXT PRIMARY KEY,                -- 쿠키 값의 sha256 (원래 값은 저장하지 않음)
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE audit_log (                         -- 누가 언제 무엇을 했는지 (F5, F3 활동 기록의 원천)
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    user_id     TEXT,                            -- 로그인 실패처럼 계정이 없을 수도 있음
    action      TEXT NOT NULL,                   -- 예: login, login_failed, case.create, case.view,
                                                 --     document.download, review.save, report.create,
                                                 --     feedback.create, user.approve_tto
    case_ref    TEXT,
    detail      TEXT                             -- JSON, 작게
);
CREATE INDEX audit_user ON audit_log (user_id, seq);
CREATE INDEX audit_case ON audit_log (case_ref, seq);
```

### 3.2 기존 테이블에 추가하는 열

| 테이블 | 열 | 뜻 |
| --- | --- | --- |
| `cases` | `owner_id TEXT` | 평가 건을 올린 계정. `off` 모드에서는 비어 있음(NULL) |
| `cases` | `reviewer_id TEXT` | 검토를 저장한 TTO 계정 (마지막으로 저장한 사람) |
| `feedback` | `author_id TEXT` | 피드백을 쓴 TTO 계정 |

- `uploaded_by`는 지우지 않습니다. `off` 모드는 지금처럼 이 값으로 화면을 나누고, `server` 모드에서는
  "TTO 전문가가 본인 이름으로 올린 건"인지 구분하는 기록으로 남습니다.
- F4에서 필요한 `review_requests`(누가 누구에게 어떤 건을 요청했는지)는 이번에 만들지 않습니다. 다만 5절
  권한 규칙에 "본인에게 검토 요청된 건" 자리를 비워 두어, F4에서 규칙 하나만 추가하면 되게 합니다.

### 3.3 마이그레이션

지금은 `CREATE TABLE IF NOT EXISTS`뿐이라, 이미 쓰고 있는 `trlens.db`에는 새 열이 생기지 않습니다.

- SQLite의 `PRAGMA user_version`으로 스키마 버전을 기록합니다 (현재 DB = 0, 이번 변경 = 1).
- `db.init()`에서 버전을 보고 `ALTER TABLE ... ADD COLUMN`과 새 테이블 생성을 한 트랜잭션으로 실행합니다.
- 계정 관련 테이블은 `off` 모드에서도 만듭니다 (비어 있을 뿐). 모드에 따라 스키마가 달라지면 나중에
  `off` → `server`로 바꿀 때 문제가 생기기 때문입니다.
- **`off` → `server`로 바꿀 때 기존 평가 건:** `owner_id`가 없는 건은 관리자만 볼 수 있습니다. 관리자가
  필요하면 관리 화면에서 소유자를 지정합니다. **[결정 필요]** 기존 건을 첫 관리자에게 자동으로 넘길지.

## 4. 인증 방식

| 항목 | 제안 | 이유 |
| --- | --- | --- |
| 세션 | 서버 세션 + 쿠키 `trlens_session` (`HttpOnly`, `SameSite=Lax`, `Secure`, `Path=/`) | 토큰을 브라우저 JS가 만질 수 없음. 로그아웃·강제 만료가 쉬움 |
| 쿠키 값 | `secrets.token_urlsafe(32)`, DB에는 sha256만 저장 | DB 파일이 새어도 세션을 바로 쓸 수 없음 |
| 만료 | 마지막 사용 후 `session_hours`(기본 12시간), 로그인 후 최대 7일 | |
| 비밀번호 해시 | 표준 라이브러리 `hashlib.scrypt` (n=2^15, r=8, p=1, 솔트 16바이트) | 새 의존성 없음. `requirements.txt`는 정확한 버전을 고정해 관리하고 있어 의존성 추가가 부담 |
| 비밀번호 규칙 | 10자 이상, 이메일과 같으면 거부 | 복잡도 규칙보다 길이가 효과적 |
| 로그인 시도 제한 | 이메일별·IP별로 15분에 10회 실패하면 15분 잠금 (메모리에 기록) | 서버 프로세스 하나 전제. 재시작하면 초기화되는 것은 허용 |
| CSRF | 상태를 바꾸는 요청(POST/PUT/PATCH/DELETE)은 헤더 `X-TRLens-CSRF`가 세션의 `csrf_token`과 같아야 함. 화면은 `/api/me`에서 값을 받아 `api.js`가 모든 요청에 붙임 | `SameSite=Lax`만으로는 오래된 브라우저 등에서 부족 |
| 오류 메시지 | 로그인 실패는 "이메일 또는 비밀번호가 맞지 않습니다" 하나로 통일 | 가입 여부를 알려 주지 않음 |

- **[결정 필요]** `hashlib.scrypt` 대신 argon2(`argon2-cffi`)를 쓸지. 보안상 둘 다 충분하며, 의존성을 늘리지
  않는 쪽을 기본안으로 했습니다.
- 비밀번호 찾기(이메일 발송)는 이번 범위에서 뺍니다. 메일 서버 설정이 필요하기 때문입니다. 대신 관리자가
  임시 비밀번호를 발급합니다.

## 5. 역할과 권한

### 5.1 역할

| 역할 | 얻는 방법 | 비고 |
| --- | --- | --- |
| `developer` | 가입하면 기본으로 받음 | |
| `tto` | 가입할 때 TTO를 고르면 `tto_status = pending`, 관리자가 승인하면 `role = tto` | 승인 전에는 `developer`로 동작 (로드맵 F2) |
| `admin` | 첫 관리자는 명령어로 만듦: `python -m app.accounts create-admin --email ...` | 화면에서 관리자를 만들 수 있는 길을 두지 않음 |

- 관리자는 TTO 권한도 가집니다 (작은 기관에서 한 사람이 둘 다 맡는 경우).
- TTO 승인 주체는 로드맵의 열린 질문입니다. 이 초안은 **관리자 수동 승인**만 구현하고, 기관 이메일 도메인
  자동 승인(`tto_auto_domains` 설정)은 나중에 추가할 수 있게 둡니다. **[결정 필요]**

### 5.2 평가 건 접근 규칙

한 함수 `can_view(user, case)`에 모아 두고 모든 API가 이것을 씁니다.

| 사용자 | 볼 수 있는 평가 건 |
| --- | --- |
| `developer` | 본인이 올린 건 (`owner_id = 본인`) |
| `tto` | 본인이 올린 건 + **(F4) 본인에게 검토 요청된 건** |
| `admin` | 전부 |

> **[결정됨: 임시 허용]** F4 전까지는 승인된 TTO 전문가(와 관리자)가 **모든 평가 건**을 볼 수 있습니다. 지금의
> `off` 모드처럼 "TTO가 모든 건을 검토"하는 흐름을 유지하기 위해서입니다. 코드에서는
> `accounts.TTO_SEES_ALL_CASES = True` 하나로 켜져 있고, F4에서 이것을 끄고 "검토 요청된 건" 규칙을 더합니다.
> 이 값을 끈 경우의 동작도 테스트(`test_without_see_all_a_tto_sees_only_its_cases`)로 확인해 두었습니다.
> 소유자가 없는 건(`off` 모드 때 올린 건)도 이 규칙에 따라 TTO와 관리자가 봅니다.

볼 수 없는 건은 `403`이 아니라 `404 NOT_FOUND`로 답합니다 (다른 사람의 평가 건 id가 있는지 알려 주지 않음).

### 5.3 API 권한 표 (`server` 모드)

| API | 로그인 없이 | developer | tto | admin |
| --- | --- | --- | --- | --- |
| `GET /`, `/about`, `/licenses`, `/static/*` | ○ (로그인 화면 포함) | ○ | ○ | ○ |
| `GET /api/settings`, `/api/gateway` | ○ (`accounts` 값 포함, 화면이 로그인 여부를 판단) | ○ | ○ | ○ |
| `POST /api/auth/signup`, `/api/auth/login` | ○ | | | |
| `POST /api/auth/logout`, `GET /api/me` | | ○ | ○ | ○ |
| `GET /api/me/dashboard` (F3) | | ○ (본인 건) | ○ (본인 건 + 검토 영역) | ○ |
| `GET /api/samples`, `POST /api/samples/{name}` | ✕ (401) | server 모드에서는 샘플 모드가 꺼져 있어 404 | 〃 | 〃 |
| `GET /api/cases` | | 볼 수 있는 건만 | 볼 수 있는 건만 | 전부 |
| `POST /api/cases` | | ○ (소유자=본인, `uploaded_by=tto`는 ✕) | ○ | ○ |
| `POST /api/cases/{id}/send` | | 소유자 | 소유자 | ○ |
| `GET /api/cases/{id}`, `.../documents/{doc}` | | `can_view` | `can_view` | ○ |
| `PATCH /api/cases/{id}` | | 소유자 | 소유자 | ○ |
| `DELETE /api/cases/{id}` | | 소유자 | 소유자 | ○ |
| `PUT /api/cases/{id}/review` | | ✕ | `can_view` | ○ |
| `POST /api/cases/{id}/reports` (`kind=self`) | | `can_view` | `can_view` | ○ |
| `POST /api/cases/{id}/reports` (`kind=reviewed`) | | ✕ | `can_view` | ○ |
| `GET /api/cases/{id}/reports[/{name}]` | | `can_view` | `can_view` | ○ |
| `GET /api/feedback`, `/api/feedback/export` | | ✕ | 본인이 볼 수 있는 건의 피드백 (`mine=1`: 본인이 쓴 것만) | 전부 |
| `POST /api/feedback` | | ✕ | 대상 건이 `can_view` | ○ |
| `PATCH`·`DELETE /api/feedback/{id}` | | ✕ | 본인이 쓴 것 | ○ |
| `GET/PATCH /api/admin/users...` (새로 추가) | | ✕ | ✕ | ○ |

- 로그인 없이 부르면 모든 `/api/*`(위 표에서 ○ 표시한 것 제외)는 `401`. 볼 수는 있지만 바꿀 권한이 없으면
  `403 OWNER_ONLY` / `TTO_ONLY` / `AUTHOR_ONLY`, 볼 수 없으면 `404`.
- `uploaded_by`(어느 화면에서 올렸는지)는 화면이 보내는 값이므로, `tto`는 TTO 계정만 보낼 수 있게 서버가 확인합니다.
- 이 표는 `web/tests/test_permissions.py`의 `TABLE`과 같습니다. 새 API를 추가하면 그 테스트가 표에 줄이 없다고
  실패하므로, 표(와 이 문서)를 함께 고쳐야 합니다.
- 구현은 FastAPI 의존성 `current_user(request)` 하나로 합니다. `off` 모드에서는 이 함수가 "모든 권한을 가진
  익명 사용자"를 돌려주므로 각 API의 코드는 모드를 몰라도 됩니다.
- **[결정 필요]** 개발자가 자기 평가 건의 피드백(TTO 메모)을 읽을 수 있어야 하는지. 지금 화면은 피드백을 TTO
  화면에서만 보여 줍니다. 기본안은 **F4에서 "소견 전달"로 따로 설계**하고 이번에는 막아 두는 것입니다.

### 5.4 감사 로그에 남기는 것

로그인 성공·실패, 로그아웃, 평가 건 생성·재전송·삭제, PDF 다운로드, 검토 저장(상태 포함), 보고서 생성, 피드백
생성·수정·삭제, TTO 승인·거절, 계정 비활성화. `off` 모드에서는 기록하지 않습니다. 평가 건 "열람"은 화면이 자주
다시 읽으므로 같은 사람·같은 건은 10분에 한 번만 기록합니다. 화면은 평가 건을 하나씩 부르지 않고 목록
(`GET /api/cases`)으로 모든 건의 결과를 함께 받으므로, 목록에 **다른 계정의 건**이 들어 있으면 그 건도 열람으로
기록합니다 (본인 건은 기록하지 않음).

TTO 목록과 보고서의 "올린 사람"에는 계정 이름(`owner_name`)을 함께 보여 줘서, F4 전까지 TTO가 모든 건을 보는 동안
누구의 건인지 드러나게 합니다. 대시보드(`GET /api/me/dashboard`)도 검토 영역에 다른 계정의 건을 보여 주므로 같은
규칙으로 기록합니다. 대시보드의 "최근 활동"은 이 로그에서 본인 것을 읽되, 열람(`case.view`)은 건마다 쌓여 다른
기록을 가리므로 빼고 보여 줍니다.

## 6. 화면 변경 (F2)

- **로그인/가입 화면:** `server` 모드에서 세션이 없으면 표시. 가입 양식은 이메일, 이름, 소속, 비밀번호,
  계정 유형(일반 / TTO 전문가). TTO를 고르면 "관리자 승인 후 TTO 기능을 쓸 수 있습니다" 안내.
- **상단 역할 버튼(`role.js`):** `server` 모드에서는 PIN 대화 상자 대신 계정 메뉴(이름, 역할, 승인 대기
  표시, 대시보드, 로그아웃). TTO 계정은 지금처럼 "TTO 화면 ↔ 개발자 화면" 전환을 유지 (TTO도 본인 기술을
  자체 평가할 수 있으므로). 단 서버가 권한을 확인하므로 화면 전환은 보이는 것만 바꿉니다.
- **관리 화면:** 승인 대기 TTO 목록(이름·소속·이메일, 승인/거절), 계정 목록(비활성화, 임시 비밀번호 발급).
- **i18n:** 새 문구는 `i18n_extra.js`에 4개 언어 모두 추가. `test_i18n.mjs`가 누락을 잡습니다.
- `off` 모드 화면은 바뀌지 않습니다.

## 7. 배포 전제 (`server` 모드)

- 앱 자체는 지금처럼 HTTP로 동작하고, 기관 서버의 리버스 프록시(nginx 등)가 HTTPS를 맡는다고 전제합니다.
  `Secure` 쿠키 때문에 HTTPS 없이는 로그인이 되지 않으며, 이것은 의도한 동작입니다.
- 지금 시작 스크립트는 `127.0.0.1`에만 열립니다. `server` 모드에서도 이 기본값은 유지하고 프록시가 같은
  컴퓨터에서 연결하도록 안내합니다 (앱을 외부에 직접 열지 않음).
- 서버 한 대, 프로세스 하나 기준입니다. SQLite(WAL)로 수십 명 규모는 충분하다고 보고, DB 교체는 범위 밖에
  둡니다 (로드맵 열린 질문).

## 8. F3 대시보드

### 8.1 데이터를 어디서 가져오나

대시보드 숫자는 모두 이미 저장된 값에서 계산하며, 새로 저장하는 데이터는 없습니다.

| 항목 | 출처 |
| --- | --- |
| 평가 건 상태 | `cases.status` → 진행 중(`submitting`, `queued`, `running`) / 완료(`completed`) / 판단 보류(`abstained`) / 실패(`failed`, `error`, `not_sent`) |
| AI TRL | `cases.job` → `result.predicted_trl` |
| 전문가 TRL | `cases.review` → `decision`이 `agree`이면 AI TRL과 같음, `different`이면 `review.trl`, `withhold`이면 표시 안 함 |
| 검토 진행 | `cases.review_state` (`none` / `in_progress` / `done`) |
| 부족한 근거 | `result.missing_evidence` (기준 id → 필요한 근거 설명), `result.criterion_status`의 `insufficient evidence` |
| 활동 기록 | `audit_log` (본인 것만) |

### 8.2 일반 사용자 대시보드

1. **요약 카드:** 전체 평가 건 수, 상태별 개수, 검토 완료된 건 수
2. **내 평가 건 표:** 제목, 올린 날, 상태, AI TRL, 전문가 TRL(있으면), 검토 진행. 정렬·상태 필터
3. **부족한 근거 모아 보기:** 여러 평가 건에서 `missing_evidence`에 나온 기준을 기준 id별로 묶고, 몇 건에서
   빠졌는지 표시. 기준 이름은 게이트웨이 설정(`/api/gateway`의 criteria)에서 가져옴
4. **최근 활동:** 내 감사 로그 최근 20개
5. **검토 요청 현황:** F4에서 채움. 이번에는 "검토 진행" 열(`review_state`)로 대신함

### 8.3 TTO 전문가 대시보드

1. **검토할 건:** 볼 수 있는 건 중 `review_state`가 `none`/`in_progress`인 것. (마감일 정렬은 F4의 검토 요청에
   마감일이 생긴 뒤 추가)
2. **내 검토·피드백 이력:** `reviewer_id = 본인`인 건, `author_id = 본인`인 피드백. 내보내기는 기존
   `/api/feedback/export`에 `mine=1`을 추가
3. **AI와 내 판단 비교:** 내가 `done`으로 끝낸 건에서 같음 / AI가 높음 / AI가 낮음 / 판단 보류 비율과 TRL 차이
   분포. 건수가 적으면(예: 5건 미만) 비율 대신 건수만 표시

### 8.4 API

```
GET /api/me/dashboard        → { summary, cases[], missing_evidence[], activity[], reviewer? }
GET /api/feedback/export?mine=1
```

- 계산은 서버에서 합니다. 평가 건 전체 JSON을 화면으로 보내 화면에서 세는 것보다 가볍고, 권한 규칙
  (`can_view`)을 한 곳에서 지킬 수 있습니다.
- `off` 모드에서도 대시보드를 엽니다 (**결정됨**, 11절 7번): 모든 평가 건 기준이고 활동 기록은 없습니다. 이렇게
  하면 데모에서도 대시보드를 보여 줄 수 있습니다. 샘플 모드에서는 화면 목록과 같이 샘플 건만 셉니다.
- 구현(6단계):
  - 계산은 `web/app/dashboard.py`. "내 평가 건"(요약 카드, 표, 부족한 근거)은 계정이 올린 건(`owner_id`)만,
    검토 영역(8.3)은 볼 수 있는 모든 건으로 계산합니다. 검토 영역은 TTO 기능이 있는 계정(승인된 TTO, 관리자)과
    `off` 모드에만 있습니다.
  - `off` 모드에는 `reviewer_id`가 없으므로 "내 검토"는 검토를 시작한 모든 건입니다.
  - 화면은 상단의 **대시보드** 버튼으로 페이지 대신 열립니다 (`web/static/js/dashboard.js`). 개발자 화면에서는
    8.2, TTO 화면에서는 8.3을 보여 주고, 표의 평가 건 제목을 누르면 그 건이 평가 화면에 열립니다.
  - AI TRL과 전문가 TRL은 보고서와 같은 색(AI 남색, TTO 초록)의 다른 열에 두고, AI 결과는 바꾸지 않습니다.
- 원칙(로드맵 F3): AI 결과와 사람의 입력은 대시보드에서도 열과 색으로 구분하고, AI 결과는 바뀌지 않습니다.

## 9. 테스트 계획

- **기존 테스트:** `off` 모드가 기본값이므로 `test_backend.py`, `e2e.mjs` 등은 수정 없이 통과해야 합니다.
- **새 백엔드 테스트 (`test_accounts.py`):**
  - 가입 → 로그인 → `/api/me` → 로그아웃, 만료된 세션 거부
  - TTO 가입은 승인 전 `developer`로 동작, 승인 후 `PUT /review` 가능
  - 5.3 권한 표를 표 그대로 매개변수화한 테스트 (역할 × API × 기대 응답 코드)
  - 남의 평가 건은 `404`, CSRF 헤더 없으면 `403`, 로그인 실패 10회 후 잠금
  - `server` + `samples` 동시 설정 시 시작 오류
  - 마이그레이션: 버전 0 DB 파일을 열면 열·테이블이 추가되고 기존 데이터가 남아 있음
- **대시보드 테스트:** 샘플 결과(`samples/*.json`)로 평가 건을 만들고 상태별 개수·부족한 근거 집계 확인

## 10. 구현 순서 (커밋 단위 제안)

| # | 내용 | 확인 |
| --- | --- | --- |
| 1 | `user_version` 마이그레이션, 새 테이블·열 | 기존 테스트 통과, 마이그레이션 테스트 |
| 2 | 설정 키(`accounts` 등), `current_user` 의존성 (`off`에서는 전체 권한) | 기존 테스트 통과 |
| 3 | 가입·로그인·로그아웃·세션·CSRF, 관리자 생성 명령 | 인증 테스트 |
| 4 | 모든 API에 권한 확인, 감사 로그 | 권한 표 테스트 |
| 5 | 화면: 로그인/가입, 계정 메뉴, 관리 화면, i18n | i18n 테스트, 수동 확인 |
| 6 | F3: `/api/me/dashboard`와 대시보드 화면 | 대시보드 테스트 |

1~4가 F2 + F5, 5가 화면, 6이 F3입니다. 4가 끝나기 전에는 `server` 모드를 켜도 안전하지 않으므로, 4까지는
`server` 값을 받으면 "개발 중" 경고를 띄우게 합니다.

## 11. 결정이 필요한 것 모음

| # | 질문 | 기본안 |
| --- | --- | --- |
| 1 | 개인 모드에 로컬 계정이 필요한가 (2절) | 필요 없음 (`off`/`server` 두 모드만) |
| 2 | `off` → `server` 전환 시 기존 평가 건 소유자 (3.3절) | 관리자만 볼 수 있음, 수동 지정 |
| 3 | 비밀번호 해시 (4절) | `hashlib.scrypt` (새 의존성 없음) |
| 4 | TTO 승인 주체 (5.1절) | 관리자 수동 승인만, 도메인 자동 승인은 나중에 |
| 5 | F4 전까지 TTO가 모든 건을 볼 수 있게 할지 (5.2절) | **결정됨:** 임시 허용 (화면 표시는 5단계) |
| 6 | 개발자가 자기 건의 TTO 피드백을 읽을 수 있는지 (5.3절) | F4에서 설계, 이번에는 막음 |
| 7 | `off` 모드에서 대시보드 제공 (8.4절) | **결정됨:** 제공 (6단계) |
