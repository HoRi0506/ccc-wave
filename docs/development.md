# 개발 구조

| 위치 | 역할 |
|---|---|
| `src/` | Rust CLI, 설치와 진단 |
| `wave/controller.py` | 스킬과 CLI의 공통 명령 진입점 |
| `wave/planning/`, `wave/execution/` | 역할 카드, 계획, 배정, 실행 |
| `wave/review/`, `wave/recovery/` | 결과 검수, 중단 복구 |
| `wave/research/`, `wave/languages/` | 출처 수집과 검증, 언어 도구 |
| `wave/dashboard/`, `wave/sessions/` | 상황판 전달, 세션과 프로젝트 구분 |
| `wave/storage/`, `wave/usage/` | 보관 정책, 토큰과 비용 계산 |
| `wave/github/` | 다국어 커밋 제목 작성과 형식 검사 |
| `wave/skills/` | 설치되는 스킬 안내 원본 |
| `tests/unit/`, `tests/installed/` | 기능별 단위 시험과 설치본 동작 시험 |
| `tools/` | 패키징, 상황판 개발, 저장 공간과 캐시 분석 |
| `runtime/runtime.tar.gz` | CLI에 포함하는 실행 묶음 |

## 로컬 검증

```sh
python3 -B -m unittest discover -s tests
python3 -B -m unittest discover -s tools/cache_analysis
python3 -B tools/packaging/check_payload.py runtime/runtime.tar.gz --overlay-only
cargo test --locked
```

설치본은 기존 모듈 경로를 유지한다. 패키징과 단위 시험은 같은 파일 목록으로 모듈을 한 디렉터리에 배치하며 중복 이름은 거부한다. 실행 묶음에는 별도로 빌드한 상황판이 포함된다. 전체 대조 시에는 `--overlay-only` 대신 `--dashboard`와 해당 실행 파일 경로를 지정한다.

## 에이전트의 커밋 제목 작성

CCC는 커밋을 요청받을 때만 [GitHub 지침](../wave/skills/github/SKILL.md)을 읽는다. 유형은 영문 소문자로 유지한다. 에이전트가 사용자 지정 언어 또는 요청 언어로 변경을 요약하고 로컬 명령이 형식을 확인한다. 두 명령은 Git 상태를 변경하거나 모델을 호출하지 않는다.

```sh
ccc-wave wave commit-subject fix 'health device 전송 전 최신 상태를 받아올 수 있도록 수정'
ccc-wave wave check-commit 'fix: health device 전송 전 최신 상태를 받아올 수 있도록 수정'
```

## 실행 관찰 재개

실행 중인 단계가 끝날 때까지 기다리려면 `ccc-wave wave await-runner RUN`을 사용한다. macOS의 파일 변경과 프로세스 종료 알림을 사용한다. `idle`이면 해당 단계의 결과를 확인한다. `interrupted`이면 같은 요청의 `recover` 결과를 확인하고 하위 작업이 남은 경우 `await-children`을 사용한다. 전체 요청의 완료 여부는 최종 검수와 완료 기록을 대조해 판단한다.

## 계획 검수와 실행 직전 확인

현재 대화의 GPT가 작업 범위와 담당 조건을 정하고 CCC가 설정에 따라 배정표를 만든다. 이 단계에는 추가 모델 호출이 없다. Claude Odyssey는 이미 선택된 작업자·검수자·의존 관계를 독립적으로 검토한다.

새 배정표의 첫 판에서 small 작업 하나가 1순위로 파일 하나만 다루고 의존 작업·문맥·테스트 파일·workbench가 없으면 Odyssey가 한 번 검토한다. `ccc`와 `cready` → `cgo` 모두 실행 전에 원본, 역할, 정책, 세션과 승인 기록을 다시 대조한다. 변경되면 작업자를 호출하지 않는다. 구형 계획과 재계획, 복합 작업은 실행 직전에도 검토한다. 후보 검수와 통합 후 최종 검수는 유지한다.

## 비용 추정

`wave/usage/agent_cost.py`의 PRICES에 플랫폼과 모델 ID별로 입력 길이 구간과 단가를 등록한다. 새 모델의 호출 지원과 가격 등록은 별개다. 단가가 없으면 N/A다. 캐시 읽기와 쓰기는 전체 입력에서 빼고 해당 단가로 계산한다. Claude 보관 시간 미제공 시 5분으로 추정하며 Codex 미보고 쓰기는 일반 입력으로 본다. 표준 API 환산액은 구독료나 실청구액과 다르다.

## 실행 중 작업 추가

같은 대화·프로젝트의 일반 개발 작업이 실행 중일 때 `queue-assigned PLAN TABLE SHA 부모RUN`으로 독립된 배정표를 연결한다. 원래 계획은 그대로 보존한다. 각 추가 작업은 별도 심사와 검수 기록을 가지며, 상황판은 같은 부모 판본 아래 진행 상태와 각 흐름도를 표시한다. 구형 서버는 별도 요청으로 표시할 수 있다.

부모가 여러 작업을 돌리면 후보가 모인 뒤 연결한다. 추가 작업은 한 번에 하나, 부모 판본당 최대 8개다. 겹치는 파일과 다른 세션은 거부한다. `status 부모RUN`의 `additions`에서 결과를 회수하고 각각 검수한 뒤, 신뢰한 합본을 `test-additions-trusted 부모RUN 부모HEAD`로 시험해야 부모를 완료할 수 있다. 작업을 직접 변경하거나 자동 반영하지 않는다.

대기열에는 순서와 식별값을 남기고, 공개 작업명은 표시용 파일에 분리한다. 별도 대기 프로세스가 macOS kqueue 알림으로 실행 자리를 확인한다. `status 부모RUN`의 waiting은 대기 순서이고, 새 상황판은 같은 요청 아래에 공개 작업명과 Queued 순번을 표시하고 배정 후 실제 작업 단계로 전환한다. 대기 표시는 예약 상태만 뜻하며 대기 프로세스의 생존을 보증하지 않는다. 구형 서버는 대기 표시를 생략한다. `withdraw 부모RUN 식별값`은 대기 중인 항목만 철회한다. 대기 프로세스가 종료되면 같은 입력으로 다시 연결해야 한다. 즉시 실행 전용 `extend-assigned`는 대기 순서를 앞지를 수 없다.
