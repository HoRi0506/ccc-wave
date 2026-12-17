# CCC 실행 시 Python 사용 경로

기준은 `dev`의 Rust 전환 7단계 첫 변경이다. 이 문서는 CCC 자체의 실행 경로를 다룬다. 사용자가 선택한 프로젝트의 테스트와 언어 도구는 별도로 관리한다.

| 진입점 | 현재 실행 경로 | Python 사용 |
| --- | --- | --- |
| 도움말, 버전, 로그 경로 | `src/main.rs` | 없음 |
| `logs`, `logs on/off`, `csetup logging [on/off]` | `src/logging.rs`에서 설치 흔적과 사용자 전용 디렉터리 확인 후 설정 파일 처리 | 정상 명령에는 없음. 잘못된 인수는 기존 경로로 전달 |
| `doctor` | `src/doctor.rs` → 설치된 Rust 실행기의 CLI 버전 확인 → `viewer_probe.rs`와 `board_http.rs` | 진단 자체에는 없음. 다른 기능에서 필요한 Python 설치 여부는 계속 보고 |
| 신규 설치, 업데이트, 제거 | `install.sh` 또는 `install-linux.sh` → `src/runtime.rs` → `manage.py` | 설치 검사, 파일 무결성, 잠금, 링크 전환과 원복, 서버 갱신 |
| `doctor --repair`, 프로젝트 `csetup` | `src/setup_health.rs` → `setup_health.py`, 필요시 재설치 → `ccc_preview.py` | 세션 복구, 프로젝트 검사, 도구 준비 |
| 상황판 시작과 세션 변경 | `ccc_preview.py` → `dashboard.py`, `session_control.py` 등 | 서버 실행과 연결 관리. 읽기 전용 진단과 구별 |
| 스킬과 작업 실행 | `portable.md` → `ccc_preview.py wave` → `controller.py` → 계획·실행·검수 | 명령 배정, 스레드와 프로세스 관리, 결과 저장, 복구 |
| 제공자 호출 | `peers.py` → `repair_session.py` → `cgo_peer.py` 또는 플랫폼별 수정 세션 → 전송 모듈 | 프로세스·스트림·세션 관리. Rust는 호출과 회수 조건을 판정 |

실행 묶음에는 Python 파일 229개가 들어 있다. `wave/`의 201개와 나머지 28개다. 파일 수는 호출 횟수나 전환율을 뜻하지 않는다. `tools/packaging/`의 빌드 도구와 `tests/`의 검증 도구는 사용자 실행 의존성에서 제외한다.

## 확인 방법

`tests/installed/cli_native_parity.py`에 이전 CLI, 새 CLI, 기존 설치본의 `scripts` 디렉터리를 순서대로 전달한다. 스크립트는 임시 사용자 폴더에서 설정 파일과 출력을 대조한다. `--isolated-loopback`은 49364 포트가 비어 있는 격리된 Linux 시험 환경에서만 사용한다.

전체 전환 완료 기준은 Python이 없는 macOS와 Ubuntu에서 설치·업데이트·복구·스킬 실행이 모두 통과하는 것이다. 현재는 로그 설정과 상태 진단만 독립적으로 시험했다.
