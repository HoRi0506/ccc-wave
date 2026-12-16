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
