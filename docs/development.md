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

| 경로 | 첫 검토 | 두 번째 검토 |
|---|---|---|
| `ccc` | 계획 생성 직후 | 같은 명령이 실행 단계로 넘어갈 때 |
| `cready` → `cgo` | 계획 저장 전 | 저장한 계획을 실행할 때 |

현재 두 검토는 같은 계획을 별도 세션으로 보낸다. 실행 전후의 원본·역할·정책 변경은 CCC가 로컬에서도 대조한다. 두 번째 검토가 반려되면 작업자를 호출하지 않는다. 두 경로는 `tests/installed/installed_plan_review.py`로 비교할 수 있다.
