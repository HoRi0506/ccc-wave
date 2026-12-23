# CCC 실행 시 Python 사용 경로

기준은 `dev`의 제출 전 기록과 실행 상태 전환 작업이다. 이 문서는 CCC 자체의 실행 경로를 다룬다. 사용자가 선택한 프로젝트의 테스트와 언어 도구는 별도로 관리한다.

| 진입점 | 현재 실행 경로 | Python 사용 |
| --- | --- | --- |
| 토큰 전달 | `wave/usage/native_metrics.py` → `batch_counts.py` → `src/usage/counters.rs` | 비어 있지 않은 모든 행 묶음에서 Python이 정수와 행 모양을 검사하면서 Rust 입력 버퍼에 직접 기록한다. Rust는 무효화된 열을 건너뛴다. |
| 캐시 적중률 | `wave/usage/usage_totals.py`, `cache_report.py` → `src/usage/normalize.rs` | Rust가 문자열 변환 없이 Python과 같은 반올림 기준으로 사용량은 소수점 한 자리, 보고서는 두 자리까지 계산한다. 0건이면 미확인이다. 범위를 넘거나 지원하지 않는 경우 Python 계산을 유지한다. |
| 대량 사용량 요약 | `usage_totals.py` → `src/usage/counters.rs`, `normalize.rs` | 256행을 넘으면 최대 256행씩 넘기고 Rust가 입력·출력·캐시별 부분 합계를 합친다. 잘못된 값이나 상한 초과는 해당 열에만 영향을 준다. 마지막에 전체 적중률을 한 번 계산한다. |
| 캐시 쓰기량 | `wave/usage/cache_writes.py` → `src/usage/counters.rs`, `normalize.rs` | 256행씩 쓰기량을 집계하고 Rust에서 부분 합계를 합친다. 누락값과 0을 구별하며, 병합 함수를 지원하지 않으면 Python으로 원본을 다시 집계한다. |
| 실행 기록 | `wave/storage/run_resources.py` → `cache_writes.py`, `src/usage/counters.rs` | 공급자별 쓰기량 입력을 256행씩 만들어 부분 합계를 병합한다. 누락값과 합계 상한은 기존 기준을 따른다. |
| 이전 판본 비용 | `wave/usage/call_cost.py` → `src/usage/pricing.rs` | 측정 횟수와 정수 범위를 확인한 후 일반 목록에서는 버퍼 하나를 재사용해 Rust에서 최대 256개씩 합산한다. 비용 0과 미확인(-1)을 구분한다. 구버전에서는 Python으로 계산한다. |
| 오프라인 도구 | `tools/cache_analysis/cache_usage.py`, `tools/storage/storage_totals.py` → `native_metrics.sum_columns` | 선택적으로 Rust에서 열별 합계를 계산한다. 입력은 한 번만 읽고, 범위를 넘거나 결과가 유효하지 않으면 해당 묶음을 Python에서 계산한다. |
| 캐시 진단 | `wave/usage/cache_diagnosis.py` → `batch_counts.py` → `src/dashboard/status.rs` | Rust가 캐시 상태, 캐시에서 읽지 않은 입력량과 그중 캐시에 쓰지도 않은 입력량을 함께 계산한다. 쓰기 정보가 없으면 마지막 값은 미확인으로 남긴다. 구형 라이브러리는 기존 상태 함수와 Python 계산을 사용한다. |
| 공급자별 캐시 보고서 | `wave/usage/cache_report.py` → `wave/usage/batch_counts.py` → `src/usage/report.rs` | 256행부터 Rust가 두 공급자를 함께 집계한다. 한 번에 최대 256행을 전달한다. 짧은 보고서와 이전 라이브러리에서는 공급자별 집계를 사용한다. 누적 한도를 넘으면 Python에서 전체 값을 계산한다. |
| 응답의 입력 토큰 정규화 | `perf_observe.py` → `wave/usage/agent_cost.py` → `src/usage/normalize.rs` | Codex는 캐시가 입력을 초과하는지 확인한다. Claude는 확인된 Rust 연결에서 기본 입력·캐시 읽기·쓰기 합계를 사용한다. 연결이 없거나 응답을 신뢰할 수 없는 경우, 정수 범위를 벗어난 경우에는 Python으로 계산한다. |
| Claude 캐시 생성량 | `wave/usage/agent_cost.py` → `src/usage/claude_cache.rs` | Python이 응답에서 5분·1시간 기록량을 읽고 Rust가 두 값의 합과 전체 기록량이 일치하는지 검사한다. 기존 라이브러리와 정수 범위 밖의 입력에는 Python 처리를 유지한다. |
| 토큰 합계와 공급자별 캐시 | `wave/usage/usage_totals.py`, `provider_cache.py` → `batch_counts.py` → `src/usage/counters.rs` | Rust가 한 번에 여러 열을 집계한다. Python은 공급자별 상태와 비용, 적중률 표시를 담당한다. 새 함수가 없으면 열별 계산을 사용하고, 라이브러리를 사용할 수 없으면 Python으로 계산한다. |
| Codex 수정 작업 사용량 | `wave/usage/fork_usage.py` → `src/usage/fork_delta.rs` | Python이 응답을 읽고 부모 세션의 기준값을 한 번만 사용한다. Rust는 입력·캐시·출력 토큰의 증가분을 계산한다. 범위 밖 정수나 이전 라이브러리, 잘못된 계산 결과에는 기존 Python 계산을 사용한다. |
| 도움말, 버전, 로그 경로 | `src/main.rs` | 없음 |
| `logs`, `logs on/off`, `csetup logging [on/off]` | `src/logging/mod.rs`에서 설치 흔적과 사용자 전용 디렉터리 확인 후 설정 파일 처리 | 정상 명령에는 없음. 잘못된 인수는 기존 경로로 전달 |
| `doctor` | `src/diagnostics/doctor.rs` → 설치된 Rust 실행기의 CLI 버전 확인 → `src/diagnostics/viewer_probe.rs`와 `src/diagnostics/board_http.rs` | 진단 자체에는 없음. 다른 기능에서 필요한 Python 설치 여부는 계속 보고 |
| 신규 설치, 업데이트, 자동 재설치 | `src/install/runtime.rs` → `src/install/installer.rs` → `src/install/install_guard.rs`, `src/install/activate.rs`, `src/install/package_manifest.rs`, `src/install/package.rs`, `src/install/post_install.rs`, `src/logging/mod.rs` | Rust가 버전을 판정하고 설치된 Python 진입점의 실제 실행을 확인 |
| 상황판 초기화·갱신 | `src/install/viewer_setup.rs` → `src/install/viewer_update.rs` | 실행 중인 서버의 인계나 상태가 불확실한 경우 `viewer_upgrade.py`가 소켓과 복구를 처리하고 `src/dashboard/handoff.rs`가 다음 단계를 판정. `src/dashboard/viewer_busy.rs`가 작업 상태를 보고 교체 보류 여부를 판정 |
| `uninstall`, `rollback` | `src/install/runtime.rs` → `src/install/installer.rs` → `src/install/maintenance.rs` | 없음 |
| `doctor --repair`, 프로젝트 `csetup` | `src/setup/setup_health.rs` → `setup_health.py`, 필요시 재설치 → 명령별 진입점 | 구독 CLI 실행 및 응답 해석, 세션 복구, 프로젝트 검사와 도구 준비. `src/setup/setup_checks.rs`가 구독 상태 응답을 판정하고 `src/setup/setup_ready.rs`가 양쪽 구독, 모델 선택 및 세션 연결을 종합한다. Python은 판정 불일치나 구버전에서 기존 기준을 사용 |
| CLI 명령 분기 | `src/install/runtime.rs` → `src/install/entry.rs` → `entry_adapter.py` | `wave`, `cclose`, `csetup`의 도구 및 세션·저장소 명령 처리. 구 설치본이나 그 외 경로는 `ccc_preview.py` 유지 |
| Linux 디렉터리 변경 감시 | `linux_events.py` → `src/monitor/directory_watch.rs`, `linux_inotify.py` → `src/monitor/inotify.rs` | Linux ARM64·x86_64에서 Rust가 감시를 등록하고 읽은 버퍼를 해석한다. Python이 파일 디스크립터를 닫고, 미지원 입력과 기존 라이브러리를 처리한다. 등록에 실패하면 같은 시스템 호출을 반복하지 않는다. |
| Linux 이벤트 분류 | `linux_poll.py` → `src/monitor/poll_event.rs` | Rust가 이벤트 종류와 마스크를 판정한다. Python은 전체 입력을 검증한 뒤 종료 순서와 중복을 유지하며 프로세스 목록을 구성한다. 잘못된 이벤트가 있으면 소유자 연결 종료보다 먼저 보고한다. |
| 작업 종료 통지 | `exit_notice.py`, `linux_events.py` → `src/monitor/exit_registration.rs`, `src/monitor/exit_wait.rs` | Rust가 macOS ARM64의 kqueue와 Linux ARM64·x86_64의 pidfd에 종료 감시를 등록한다. Linux에서는 등록별로 핸들을 소유하고 해제한다. 최대 8개의 종료 통지를 시간 제한 없이 기다리며, 범위를 넘거나 기능이 없는 경우 Python 대기를 사용한다. Python은 대기 전후에 남은 작업을 확인한다. |
| Linux에서 그룹 대표만 먼저 종료 | `linux_events.py` → `_register_pid` | pidfd 등록이 EINVAL로 실패하면 대표가 사라졌음을 별도로 확인한 경우에만 해당 등록을 건너뛴다. 그룹에 작업이 남으면 회수를 보류한다. |
| 병렬 작업 중단 후 회수 | `child_watch.py` → `src/monitor/group_probe.rs`, `src/monitor/child_exit.rs` | 잠금과 잔여 상태 검사. Rust가 신호 0으로 프로세스 그룹의 존재를 확인한다. 잔여 작업이 사라지면 대기 전에 복구 상태를 다시 읽는다. macOS·Linux에서 종료 통지 뒤 상태 반영 지연만 최대 5회 재확인하며 잔여 작업이 있으면 보류 |
| `csetup sessions`, `cclose`, `wave focus` | `session_control.py` → `session_listing.py` → `src/dashboard/session_listing.rs` | 연결 정보 수신과 종료 요청. Rust가 고정 크기 배열에서 식별자 중복과 소속을 판정. Python은 정상 입력의 중복과 소속만 대조하고 불일치 시 전체 검증 |
| 상황판 시작과 세션 변경 | `ccc_preview.py` → `dashboard.py`, `session_control.py` 등 | 서버 실행과 연결 관리. 읽기 전용 진단과 구별 |
| 스킬과 작업 실행 | `portable.md` → `ccc_preview.py wave` → `controller.py` → 계획·실행·검수 | 명령 배정, 스레드와 프로세스 관리, 결과 저장, 복구 |
| 제공자 호출 | `peers.py` → `repair_session.py` → `cgo_peer.py` 또는 플랫폼별 수정 세션 → 전송 모듈 | 프로세스·스트림·세션 관리. Rust는 호출과 회수 조건을 판정 |

세션 소속, 상황판 인계 단계와 회수 대기 판단은 Python에서도 결과를 대조한다. 구 라이브러리에 해당 함수가 없거나 결과가 다르면 Python 판단을 유지한다.

실행 묶음에는 Python 파일 278개가 들어 있다. `wave/`의 250개와 나머지 28개다. 파일 수는 호출 횟수나 전환율을 뜻하지 않는다. `tools/packaging/`의 빌드 도구와 `tests/`의 검증 도구는 사용자 실행 의존성에서 제외한다.

## 확인 방법

`tests/installed/cli_native_parity.py`에 이전 CLI, 새 CLI, 기존 설치본의 `scripts` 디렉터리를 순서대로 전달한다. 스크립트는 임시 사용자 폴더에서 설정 파일과 출력을 대조한다. `--isolated-loopback`은 49364 포트가 비어 있는 격리된 Linux 시험 환경에서만 사용한다.

## 설치 관리

- `ccc-wave rollback`은 현재 설치본과 이전 설치본의 연결을 서로 바꾼다. 이전 설치본이 없으면 중단한다. CLI 실행 파일의 버전은 그대로 유지된다.
- `ccc-wave uninstall`은 관리 대상 스킬 링크와 연결된 설치본만 제거한다. 프로젝트, 상황판 데이터와 기존 로그는 보존한다.
- `src/install/install_probe.rs`는 Python 버전을 확인하고 새 설치본의 `ccc_preview.py --help` 실행에 성공해야 전환을 허용한다. 상황판이 꺼져 있거나 macOS에서 실행 중인 서버와 새 서버가 같으면 Rust가 갱신을 생략할 수 있다. Linux에서 실행 중인 서버는 기존 인계 절차를 거친다.

## 설치 회귀 검사

`tests/installed/installer_parity.py OLD NEW`는 별도 임시 홈에서 이전 CLI와 새 CLI의 종료 코드, 표준 출력, 설치 파일 내용과 권한을 대조한다. `--upgrade RELEASED NEW`로 실행하면 실제 이전 설치본에서 두 번 업데이트하며 여섯 스킬과 상황판 정보, 로그 설정, 이전 버전 정리를 확인한다.

설치 잠금이 잡혀 있거나 정리할 이전 빌드가 사용 중이면 설치를 중단한다. 활성 링크를 바꾸기 전에 오류가 나면 이번 설치가 만든 스킬 링크를 제거하고 이전 링크를 원복한다. 전환 후의 오류에는 자동 원복을 보장하지 않는다. Rust가 담당하는 범위는 설치 경로·권한 검사, 잠금, 링크 전환과 실패 시 보상 처리, 오래된 빌드 정리까지다. 설치 묶음의 파일 목록과 SHA-256 대조, 파일 복사와 권한 보존, 설치 후 로그 설정과 호환성 안내도 Rust에서 처리한다. 해시 계산에는 macOS의 `shasum`과 Linux의 `sha256sum`을 사용한다.

전체 전환 완료 기준은 Python이 없는 macOS와 Ubuntu에서 설치·업데이트·복구·스킬 실행이 모두 통과하는 것이다. 현재 설치 및 복구에는 여전히 Python이 필요하다.

## 전환 검증

`cargo test --locked --test package_sources`는 하위 디렉터리를 포함해 저장소의 Rust 파일과 Cargo 패키지 목록을 비교한다. 설치 전용 테스트는 저장소에서 실행하며 배포 패키지에는 포함하지 않는다.

`tests/unit/execution/test_fork_replay.py`는 실제 대화 기록 없이 같은 합성 응답을 두 계산 경로에 재생한다. 일반 단위 시험에서는 모의 함수를 사용한다. 실제 라이브러리 검증에는 설치본의 함수 목록을 `run_replay(functions)`에 전달한다.

## 설치본 사용량 회귀 검사

`python3 -B -m unittest discover -s tests`가 `tests/unit/tooling/test_installed_usage.py`를 실행한다. 실제 설치 묶음에서 합성 응답을 재생하며 Mac 라이브러리의 경로도 확인한다. Linux ARM64와 x86_64에서는 Rust 도구가 있으면 설치용 라이브러리를 직접 빌드해 재생하고, Rust를 끈 경우도 대조한다. 공급자 계정이나 모델 호출은 필요하지 않다.

네이티브 라이브러리를 불러오는 환경에서는 적중률 321,680건을 Python의 `round`와 대조한다. 소수점 한 자리와 두 자리, 작은 입력의 모든 조합, 큰 정수 및 고정된 난수 표본을 포함한다. 합계 상한과 초과, 누락값도 확인한다.

## 오프라인 도구의 선택적 Rust 사용

기존 단독 실행 명령은 그대로 쓸 수 있다. 설치본의 `payload/scripts/wave` 디렉터리를 해당 명령의 `PYTHONPATH`에 포함하면 그 설치본의 Rust 라이브러리를 사용한다. 신뢰하는 설치본만 지정한다. 도구가 라이브러리를 직접 빌드하거나 설치하지 않는다.

저장 공간 집계의 256행 이내 묶음에 8개 이상 분류가 있으면 `src/usage/storage_groups.rs`에서 분류별 파일 수와 두 크기를 한 번에 계산한다. 부분 합계가 상한을 넘거나 설치본에 해당 함수가 없으면 기존 분류별 계산으로 돌아간다. 분류 수가 적거나 단독 실행하는 경우도 지원한다.

## 설치본 회귀 검사

저장소 루트에서 `python3 -B -m unittest discover -s tests -p test_installed_accounting.py`를 실행한다. 실제 설치 묶음의 이전 판본 비용과 공급자별 쓰기량을 합성 입력으로 검사한다. 지원되는 플랫폼에서는 Rust 함수 사용 여부도 확인한다. 구형 라이브러리와 라이브러리 누락은 별도 프로세스에서 모의한다.

## 보고서의 입력 형식과 실행 경로

일반 행과 한 번만 읽을 수 있는 입력은 `summarize_auto`에서 Python으로 직접 합산한다. 캐시 비교, 계획 재사용 분석, 저장 공간 보고서에 적용한다. 일반 행을 Rust 호출용 배열로 바꾸는 비용을 피하기 위해서다.

캐시 분석에서 이미 입력·캐시 읽기·출력 순서로 채운 8바이트 정수 배열(`array('q')`)을 전달하면 256행부터 `src/usage/cache_triples.rs`가 최대 256행씩 처리한다. 세 값이 한 행을 이루지 못하면 `ValueError`를 반환한다. 짧은 배열이나 이전 라이브러리에서는 Python으로 계산한다. 상한을 벗어난 Rust 집계 결과는 해당 묶음만 Python으로 다시 계산한다.

직접 `summarize`를 호출하는 기존 프로그램에서도 Rust 집계를 쓸 수 있다. 저장 공간 분류 합계는 전체 출력 검증 후 버퍼에서 직접 읽는다. 기존 어댑터가 전달받은 목록을 수정하지 않는다.

## 공급자별 사용량 보고서

`tools/cache_analysis/cache_report.py`는 공급자별로 256행 이상일 때 설치본에서 `ccc_provider_usage`를 찾아 최대 256행씩 검증하고 합산한다. 단계별 보고서에서는 단계와 공급자의 조합마다 이 기준을 적용한다. 입력 순서는 입력 토큰, 캐시 읽기, 출력 토큰, 캐시 쓰기다. 캐시 쓰기 정보가 없는 유효한 행은 합계에 포함하고 쓰기량과 쓰기 비율은 미상으로 유지한다.

구버전이나 단독 Python 환경, 잘못된 행, 범위 초과, 호출 실패 시 해당 공급자 전체를 기존 방식으로 다시 계산한다. 앞서 처리한 묶음의 합계를 중복 반영하지 않는다. 설치본의 캐시 3열 함수 선택과 구버전 호환성은 `tests/unit/tooling/test_installed_routing.py`에서 검사한다.

## Codex 재작업 사용량 판독

`wave/execution/codex_fork.py`가 부모와 자식 실행의 사용량 차이를 계산할 때 `wave/usage/fork_usage.py`의 `_counts`를 사용한다. 설치본의 `ccc_fork_json`은 1바이트부터 8 MiB까지의 원본 바이트를 빌려 UTF-8과 행별 JSON을 확인한다. 각 행을 별도 객체 트리로 만들지 않고 최상위 `turn.completed` 한 건의 입력·캐시 읽기·출력 토큰을 추출한다. 뒤쪽 행까지 검사한 뒤 결과를 사용한다.

기존 라이브러리, 지원하지 않는 입력 형식, 관련 키 중복, 범위를 벗어난 정수, 잘못된 반환값은 전체 입력을 기존 Python 경로로 다시 판독한다. Python의 중복 키 처리 및 큰 정수 동작을 보존한다. 부모 기록 소비와 만료, 차이 계산 및 응답 본문 해석은 기존 경로를 유지한다.

## 호출 비용과 응답 판독

상황판의 `pulse.measure`가 Codex와 Claude 사용량을 받을 때 `wave/usage/cost_pair.py`에서 모델, 토큰 범위와 호출 규격을 확인한다. Rust의 `src/usage/cost_pair.rs`는 기존 단가 계산을 그대로 사용해 캐시 적용 전후 추정액을 한 번에 반환한다. 차액은 음수도 보존한다. 구버전, 라이브러리 누락, 지원 범위 밖의 값은 기존 개별 계산으로 처리한다.

`response_decode.py`는 같은 호출과 스레드 안에서 동일한 바이트 객체, 판독 함수, 행 처리 방식일 때만 성공한 결과를 재사용한다. 입력 크기는 1바이트부터 8 MiB까지이며 호출이 끝나면 비운다. 응답 형식과 세션 검증은 기존 Python 코드에서 수행한다. 재작업에서 부모 사용량을 차감한 별도 입력은 다시 읽는다.

## 대용량 JSONL 처리

Codex 일반 실행과 재작업에서 `response_decode.py`가 줄별로 읽는 32 KiB~8 MiB의 바이트 응답은 `wave/usage/jsonl_lines.py`를 거쳐 Rust의 `ccc_jsonl_ends`를 호출한다. Rust는 입력을 복사하지 않고 행의 끝 위치를 기록한다. 1 MiB 미만에서는 입력 2,048바이트당 한 행을 담을 공간만 할당하고 1 MiB 이상에서는 최대 8,192행을 처리한다. 이 기준은 판독기의 내부 처리 범위이며 CLI 전송 한도를 변경하지 않는다. Python은 누락된 줄이나 잘못된 위치가 없는지 먼저 확인하고 한 줄씩 기존 판독기에 전달한다. 전체 행의 복사본을 동시에 보관하지 않는다.

CR이 포함된 입력, 지원 범위 밖의 크기나 행 수, 이전 라이브러리, 잘못된 반환값은 기존 `bytes.splitlines()` 처리를 사용한다. 판독이 시작된 뒤 발생한 오류는 재시도하지 않는다. JSON 내용, 응답 형식, 세션 검증은 기존 규칙을 유지한다.

## Codex 메시지 단계 분류

`wave/usage/message_phase.py`가 JSON 판독을 마친 에이전트 메시지를 단계별로 표시한다. Rust의 `ccc_message_phase`는 중간 설명 뒤에 최종 응답이 하나만 있는지 확인한다. 단계가 표시되지 않은 응답은 기존 순서를 유지한다. 단계가 섞이거나 잘못된 경우 기존 오류 판정을 유지한다. 구버전이나 지원 범위 밖 입력에서는 기존 Python 처리로 돌아간다.

## 완료 이벤트와 세션 오류

단계 분류 결과를 확인할 때 `message_phase.py`는 같은 바이트 배열을 Rust 호출과 결과 검증에 재사용한다. 단계가 없는 메시지도 기존 순서를 유지한다.

- Codex 이벤트가 17~8,192개인 일반 목록에서 `ccc_turn_index`가 완료 이벤트의 위치를 찾는다. `event_summary.py`는 그 위치가 유일한 완료 이벤트인지 확인하고 원본의 사용량 필드를 기존 판독기로 넘긴다. 중복된 완료 이벤트 중 하나를 임의로 선택하지 않는다.
- `ccc_reply_diagnostic`은 이미 거부된 응답에만 사용한다. 시작·종료 이벤트, 실패, 메시지 개수, 세션 ID, 답변 형식 순으로 원인을 구분한다. 표준 UUID와 하이픈 없는 32자리 형식을 처리하고, 중괄호나 URN 등 다른 형식은 기존 Python 진단으로 넘긴다.
- 두 함수는 각각 선택적으로 연결된다. 이전 라이브러리, 지원 범위 밖 입력, 호출 오류에는 기존 경로를 사용한다. JSON 본문 판독과 최종 승인 권한은 기존 코드에 남아 있다.

## 짧은 응답과 이벤트 정보 재사용

- `response_decode.select_turns`는 이벤트가 16개 이하인 기본 리스트를 Python에서 바로 선별한다. 짧은 목록에서 태그를 만들고 언어 간 호출을 하는 비용을 피한다. 16은 처리 방식의 경계이며 응답 크기 제한과는 무관하다.
- 완료 이벤트가 없거나 여러 개일 때 Rust가 반환한 0을 확인하고, 해당 호출에서 만든 0/1 표시로 선택 결과를 구성한다. 다음 호출로 목록이나 판정을 넘기지 않는다.
- `src/usage/reply_tags.rs`는 거부된 응답의 내부 이벤트를 한 번 순회해 미지원 태그, 잘못된 이벤트, 메시지 수를 집계한다. Python은 별도의 진단 태그로 결과를 대조한다. 세션 ID 검사는 유효한 메시지가 하나일 때만 진행한다.
- 설치본 점검은 저장소 루트에서 `python3 -B tests/installed/installed_event_summary.py /absolute/path/to/ccc-wave`를 실행한다. 로컬 빌드와 같은 플랫폼에서 임시 홈을 사용한다.

## 정상 응답에서 중간 설명 제거

- 완료 이벤트를 찾는 16개 기준은 유지한다. 이번 실측은 짧은 응답에 집중되어 있어 더 긴 응답의 최적 기준은 확정하지 않았다.
- 전체 이벤트가 32~63개이고 유효한 단계가 표시된 메시지가 2~3개인 경우에만 `ccc_phase_drop_mask`가 제거할 중간 설명의 위치를 계산한다. Python은 위치를 대조하고 나머지 이벤트의 순서와 객체를 유지한다. 이 함수가 없는 이전 라이브러리는 기존 단계 판정을 사용한다. 호출이 실패하거나 위치가 다르면 기존 Python 선별기로 돌아간다.
- `dev` 자동 검사에서 Apple Silicon은 현재 CLI를 빌드한다. Ubuntu 22.04와 24.04의 x86_64 및 ARM64 환경은 `install-linux.sh`가 체크섬을 확인한 배포본에서 오케스트레이터, 구조 검사기, 상황판 실행 파일을 가져온다. Python 코드와 Rust 라이브러리, CLI는 검사 대상 커밋에서 다시 빌드한다. Linux 검사는 GitHub 배포 자산을 내려받을 수 있어야 한다.
- 설치본 검사는 단일 응답과 중간 설명을 포함한 응답을 구분하고 31·32·63·64개 경계에서 실제 Rust 호출 여부를 확인한다.


## 긴 응답 처리와 Linux 검사

- 메시지 64개부터 위치를 정수 배열에 보관한다. 남길 구간을 복사할 때 임시 목록은 한 번에 최대 1,024개 항목을 담는다.
- 전체 이벤트가 65,536개 이하이고 유효한 메시지 64~8,192개가 전체의 25% 이상이면 기본적으로 Rust가 메시지 위치 배열을 직접 읽는다. 연속된 설명에는 `ccc_phase_indices`, 도구 호출로 나뉜 설명에는 `ccc_phase_keep`을 사용한다. 도구 호출로 구간이 나뉘면 도구와 최종 답변을 원래 순서로 남긴다. Python이 계산 결과를 확인하며 해당 함수가 없는 구형 라이브러리는 `ccc_phase_span` 등 기존 판정 경로를 쓴다.
- Ubuntu 검사에서 `tools/packaging/linux_pins.rs`가 `install-linux.sh`에 지정한 버전과 해당 릴리스의 `SHA256SUMS`를 대조한다. 두 Linux 아키텍처 중 하나라도 값이 다르면 설치 전에 멈춘다. 버전이나 체크섬을 자동으로 덮어쓰지 않는다.
- 설치 시험은 실행 환경이 보고하는 CPU 종류와 운영체제에서 확인한 값이 일치할 때만 해당 아키텍처의 묶음을 만든다.

## 짧은 응답과 오류 판정

- 메시지가 4~63개이면 위치 배열을 만들지 않고 `ccc_message_phase`를 쓴다. 중간 설명이 연속이고 메시지 비율이 25% 미만인 64~8,192개 응답도 `ccc_phase_indices`로 처리한다. 이벤트 65,536개 상한을 유지한다. 이전 라이브러리에 이 함수가 없으면 기존 메시지 판정으로 돌아간다.
- 거부된 응답에 이벤트가 64~8,192개 있고 시작 형식이 잘못됐거나 정상 완료로 끝나지 않으면 `ccc_reply_boundary`로 앞 두 이벤트와 마지막 이벤트만 확인한다. 시작 형식 오류가 실행 실패보다 우선한다. 정상 형식으로 끝난 경우에는 본문과 스레드 검사를 유지한다.
- macOS와 Ubuntu의 설치 시험은 짧은 응답, 메시지가 드문 응답, 도구 호출이 섞인 긴 응답, 실행 실패를 확인한다.
- 시작과 종료 형식이 올바른 64~8,192개 이벤트의 오류 진단에서는 첫 잘못된 본문 항목에서 멈춘다. Rust의 `ccc_reply_body`가 유효 항목 수와 메시지 수로 오류를 판정한다. 정상 메시지가 하나면 기존 스레드 ID 검사를 유지한다.
- 전체 본문을 순회할 때 유효한 메시지가 하나인 경우에만 태그 배열을 만든다. 이 경우 `ccc_reply_thread`가 스레드 ID를 판정한다. 이 함수가 없으면 기존 `ccc_reply_diagnostic`을 사용한다.

## 이전 버전 호환성 검사

GitHub 자동 검사는 두 기준 커밋의 Rust 라이브러리를 임시 폴더에서 각각 빌드해 현재 Python 코드와 조합한다. 로컬 기본 검사는 네트워크를 사용하지 않는다. 두 버전까지 확인하려면 저장소 루트에서 GitHub에 연결할 수 있는 상태로 다음 명령을 실행한다.

```sh
cargo build --release --locked
CCC_TEST_PRIOR=1 python3 -B tests/installed/installed_event_summary.py "$PWD/target/release/ccc-wave"
```

| 기준 커밋 | 본문 오류 | 스레드 ID |
| --- | --- | --- |
| `646d8d1` | 기존 통합 진단 | 기존 통합 진단 |
| `86c38ba` | 전용 본문 진단 | 기존 통합 진단 |
| 현재 개발본 | 전용 본문 진단 | 전용 ID 판정 |

기준 교체 시 [기준 목록](../tests/installed/metrics_baselines.py)의 전체 커밋 해시와 지원 기능을 함께 갱신한다. 두 기준 모두 ABI 1이어야 하며 본문 진단 도입 전후 두 경우를 유지한다. 새 기준이 스레드 ID 판정도 지원한다면 먼저 검사 조건과 표를 함께 변경한다. 각 운영체제에서 두 기준의 통과 로그를 확인한다.

### Rust 응답 진단 검사

- 64~8,192개 이벤트에서 본문 검사를 통과한 단일 메시지는 전용 Rust 스레드 판정 함수가 있을 때 태그 배열을 만들지 않는다. 이전 라이브러리에는 기존 배열을 전달한다.
- 시작, 턴 시작, 메시지, 턴 완료 순서의 네 이벤트는 메시지 개수를 다시 세지 않는다. 빈 ID도 Rust 판정과 결과 검사를 거친다.
- `cargo test --lib reply_exports`로 Rust의 `ccc_reply_*` 선언과 이전 버전 검사 목록을 비교한다. 새 함수를 추가할 때 [Rust 검사](../src/usage/reply_exports.rs)와 [이전 버전 검사](../tests/installed/prior_metrics.py)를 함께 확인한다. 이 검사는 일반적인 소스 선언 형식을 대상으로 하며 실제 설치본 검사를 함께 수행한다.

### 설치본의 함수 연결 검사

- Rust가 전체 태그와 집계값으로 받은 본문에 같은 판정 규칙을 적용한다. 알 수 없는 태그가 나오면 즉시 중단한다. 일반 오류 뒤에 우선순위가 더 높은 오류가 올 수 있으므로 그때는 계속 검사한다.
- 짧은 응답에는 Rust 판정 규칙에서 미리 계산한 [65개 조합](../wave/usage/reply_patterns.py)을 사용한다. 기존 31개 외에 본문 길이 1~3에서 0 또는 7이 한 번 섞인 34개를 포함한다. [생성기](../src/usage/reply_patterns.rs)를 변경할 때는 `cargo test --lib generated_patterns_match_checked_in_python`으로 생성 결과와 대조한다. 나머지 입력은 기존 계산을 유지한다.
- 저장소의 설치 시험은 [Rust 검사기](../tests/installed/binding_audit.rs)로 설치본의 `ccc_*` 공개 함수와 Python의 연결 목록을 비교한다. 개발 시험에는 Rust와 `/usr/bin/nm`이 필요하다. 일반 실행에는 검사기가 포함되지 않는다.
- Python이 선언한 인자 순서, 포인터 종류와 반환 구조체를 [ABI 1 기준](../tests/installed/signatures.rs)에 맞춰 검사한다. 현재 72개, 이전 두 기준은 각각 70개와 71개다. 이전 두 버전의 규격은 [독립된 목록](../tests/installed/prior_abi.rs)으로 고정한다. 새 함수는 현재 규격과 현재 시험 데이터에만 추가한다.
- [선언 검사](../tests/installed/source_abi.rs)는 임시 복사본에 함수 포인터 형식을 지정한 상수를 추가해 Rust 컴파일러로 대조한다. 현재처럼 함수 이름과 여는 괄호까지 한 줄에 선언해야 한다. 실제 바이너리에서 함수 원형을 복원하지 않으므로 기존 호출 시험도 함께 실행한다.
- [반환 구조체 검사](../tests/installed/return_layout.rs)는 다섯 구조체의 전체 크기, 정렬, 필드별 위치와 정수 타입을 확인한다. `ReportPairs`는 Rust와 Python의 필드 이름이 달라 저장 순서를 기준으로 대조한다.
- [오류 주입 시험](../tests/installed/source_mutations.rs)은 별도 폴더에 복사한 실제 코드에서 필드 순서 변경, 함수 누락, 미등록 함수, 중복 함수를 각각 재현한다. 설치 시험이 네 오류를 예상한 이유로 거부하는지 확인한다. 원본 선언의 이름이나 서식을 변경할 때는 변형 대상도 점검한다.

### 긴 응답의 처리 경로

- [Rust 태그 검사](../src/usage/reply_scan.rs)는 이미 태그 배열로 변환된 응답을 묶어서 처리한다. 올바르지 않은 태그 뒤에 더 높은 우선순위의 오류가 섞인 경우도 구분한다.
- [Python 어댑터](../wave/usage/reply_body.py)는 긴 응답에서 태그 배열 전체를 만들지 않고 집계값이나 스레드 ID만 전달할 수 있다. 이 경로의 시간은 Rust 함수 단독 측정과 구분한다.
- [Rust 분류 규칙](../src/usage/event_rules.rs)이 본문 전용 Python 변환기를 생성한다. `cargo test --lib event_rules`로 저장된 코드와 일치하는지 검사한다. 실행할 때는 이벤트마다 Rust를 호출하지 않는다.
- 길이 64~8,192의 일반 완료 응답은 확인한 경계를 재사용한다. 특수 타입, 교체된 태그 함수, 이전 도우미는 기존 경로를 유지한다. 길이가 도중에 달라지면 기존 호출에서 사용한 길이 기준을 보존한다.
- 설치 검사기는 컴파일러의 짧은 진단에서 오류 코드와 구조체 배치 표지를 대조한다. 경고에 인용된 오류와 다른 필드의 표지를 구분한다.
- Rust의 [경계 검사](../src/usage/header_rules.rs)와 [단일 메시지 태그 조립](../src/usage/packing_rules.rs) 규칙으로 Python 코드를 생성한다. Cargo 테스트에서 생성 결과를 대조한다. 구버전 호환 경로는 큰 응답에 같은 바이트 블록을 재사용한다.
- Linux에서는 Rust 1.90.0, 1.95.0, 1.99.1로 설치 검사기와 하위 컴파일러를 함께 검증한다.
- [완료 턴 선택](../src/usage/turn_selection.rs)과 [메시지 단계 판정](../src/usage/phase/phase_sequence.rs)은 Rust가 처리한다. Python은 외부 함수 반환값을 독립적으로 확인한다. 완료 턴은 첫 위치와 이후 중복을 확인하고 메시지 단계는 별도의 비교 버퍼 없이 검사한다.
- macOS와 Linux의 설치 검사기를 Rust 1.90.0, 1.95.0, 1.99.1에서 자동 검증한다.
- [완료 턴 준비 규칙](../src/usage/turn_rules.rs)은 Python 입력 검사와 태그 생성 코드를 검증한다. 객체 검사를 먼저 마치고 네이티브 함수의 서명을 확인한 뒤에만 값을 읽는다.
- [메시지 위치 저장 폭](../src/usage/phase/index_width.rs)은 64개 이상의 메시지에서 전체 프레임 수에 따라 16·32·64비트를 선택한다. 32비트 위치는 Python 내부에만 보관한다. 기존 16비트 인터페이스는 유지한다.
- macOS와 Linux의 [설치본 대조](../tests/installed/installed_usage_parity.py)는 사용량 모듈 4개의 바이트와 실제 Rust 함수 두 개의 반환값을 검사한다.
- [완료 턴 판정](../src/usage/turn_selection.rs)은 64개 이상일 때 Rust에서 태그 8개씩 비트마스크를 만든다. 중복이 있어도 잘못된 태그를 끝까지 검사한다. Python이 이벤트 객체에서 값을 읽고 입력 바이트를 만든다.
- [분산 메시지 필터](../wave/usage/message_phase.py)는 256개 이상이고 프레임 수가 메시지 수의 5배 이내인 경우에도 기존 Rust 유지 마스크를 사용한다. 16비트 위치만 지원하며 함수가 없는 구버전의 대체 경로를 보존한다.
- [설치본 응답 대조](../tests/installed/installed_reply_parity.py)는 응답 본문과 디코더 파일 및 두 Rust 진단 함수의 결과를 검사한다.
- [완료 턴 위치 수집](../src/usage/turn_positions.rs)은 1,024~8,192개 이벤트에서 완료 위치를 최대 4개까지 한 번에 반환한다. Python이 태그를 준비하고 위치를 재확인해 원래 객체를 돌려준다. 완료가 5개 이상이면 전체 선택을 유지하며, 새 함수가 없는 설치본은 기존 경로를 사용한다.
- [분산 필터](../wave/usage/phase_filter.py)는 Rust 유지 마스크를 검증한 뒤 큰 목록에 남을 원소 수를 알려 과다 할당을 줄인다.
- [설치본 경로 검사](../tests/installed/installed_route_parity.py)는 현재와 이전 두 버전의 함수 호출 횟수, 필터가 빠졌을 때의 대체 동작과 객체 동일성을 확인한다.
- [완료 턴 위치 수집](../src/usage/turn_positions.rs)은 1,024~8,192개 이벤트에서 완료 위치를 최대 4개까지 한 번에 반환한다. Python이 태그를 준비하고 위치를 재확인해 원래 객체를 돌려준다. 완료가 5개 이상이면 전체 선택을 유지하며, 새 함수가 없는 설치본은 기존 경로를 사용한다.
- [분산 필터](../wave/usage/phase_filter.py)는 Rust 유지 마스크를 검증한 뒤 큰 목록에 남을 원소 수를 알려 과다 할당을 줄인다.
- [설치본 경로 검사](../tests/installed/installed_route_parity.py)는 현재와 이전 두 버전의 함수 호출 횟수, 필터가 빠졌을 때의 대체 동작과 객체 동일성을 확인한다.

- [전처리 규칙](../src/usage/turn_rules.rs)은 객체마다 type과 dict를 전역에서 다시 찾는 비용을 줄이도록 Python 코드를 생성한다. 태그 생성 시 기존 예외 처리와 입력 순서를 보존한다.
- [완료 위치 판정](../src/usage/turn_positions.rs)은 64개부터 8바이트씩 검사한다. 완료가 다섯 개 이상이어도 잘못된 태그가 있는지 끝까지 확인한다.
- [결과 수집](../wave/usage/turn_positions.py)은 대량 완료 신호를 검증하고 모두 완료된 경우 목록을 얕게 복사한다. 밀집된 부분 결과는 목록 크기를 미리 알려 초과 할당을 줄인다.
- [완료 턴 위치 수집](../src/usage/turn_positions.rs)은 1,024~8,192개 이벤트에서 완료 위치를 최대 4개까지 한 번에 반환한다. Python이 태그를 준비하고 위치를 재확인해 원래 객체를 돌려준다. 완료가 5개 이상이면 전체 선택을 유지하며, 새 함수가 없는 설치본은 기존 경로를 사용한다.
- [분산 필터](../wave/usage/phase_filter.py)는 Rust 유지 마스크를 검증한 뒤 큰 목록에 남을 원소 수를 알려 과다 할당을 줄인다.
- [설치본 경로 검사](../tests/installed/installed_route_parity.py)는 현재와 이전 두 버전의 함수 호출 횟수, 필터가 빠졌을 때의 대체 동작과 객체 동일성을 확인한다.

- [전처리 규칙](../src/usage/turn_rules.rs)은 반복되는 객체 자료형 검사를 줄이도록 Python 코드를 생성한다. 태그 생성 시 기존 예외 처리와 입력 순서를 보존한다.
- [완료 위치 판정](../src/usage/turn_positions.rs)은 64개부터 8바이트씩 검사한다. 완료가 다섯 개 이상이어도 잘못된 태그가 있는지 끝까지 확인한다.
- [결과 수집](../wave/usage/turn_positions.py)은 대량 완료 신호를 검증하고 모두 완료된 경우 목록을 얕게 복사한다. 밀집된 부분 결과는 목록 크기를 미리 알려 초과 할당을 줄인다.

- [태그 재사용](../wave/usage/turn_positions.py)은 한 번의 호출에서 완료 위치를 원래 태그와 순서대로 대조한다. 호출 사이에는 이벤트가 바뀔 수 있어 값을 저장하지 않는다.
- [Rust 후반부 검사](../src/usage/turn_tail.rs)는 다섯 번째 완료를 포함한 블록을 처리한 뒤 남은 태그의 유효성만 검사한다.
- [연속 완료 구간](../wave/usage/turn_bulk.py)은 Rust 결과와 태그가 일치할 때 원본 객체를 슬라이스로 수집한다. 불연속 입력은 기존 선택 경로를 유지한다.

- [이벤트 분포 집계](../tools/cache_analysis/turn_distribution.rs)는 숫자 세 개(이벤트 수, 완료 수, 빈도)를 입력받아 구간별 빈도를 출력하는 독립 Rust 도구다. 상시 수집은 하지 않는다.
- [짧은 입력](../wave/usage/response_decode.py)은 Codex 사용량 계산에서 JSON으로 읽은 17~64개 이벤트를 Python에서 바로 선택한다. 공개 함수의 기존 기준은 유지한다.
- [단일 완료 판정](../src/usage/turn_selection.rs)은 두 번째 완료가 확인된 블록 이후 남은 태그의 유효성만 검사한다. [분산 입력](../wave/usage/turn_bulk.py)은 연속 구간이 아니라고 확인되면 즉시 기존 경로로 돌아간다.

- [Rust 줄 탐색](../src/usage/json/jsonl_scan.rs)은 32바이트씩 LF와 CR 후보를 확인하고 나머지는 8바이트 단위와 개별 바이트로 검사한다. [호출 경계](../src/usage/json/jsonl_lines.rs)는 기존 포인터, 용량, 길이 검사를 담당한다.
- [Python 검증](../wave/usage/jsonl_lines.py)은 원본에서 찾은 다음 줄 경계와 반환 위치를 비교한다. 잘못된 결과나 함수 누락 시 기존 splitlines 경로를 사용한다. JSON 해석과 오류 처리는 기존 디코더가 맡는다.
- [설치본 검사](../tests/installed/installed_jsonl_parity.py)는 실제 함수 호출과 반환값 사용을 구분해 현재 및 이전 두 라이브러리를 대조한다.

- [Rust 숫자 해석](../src/usage/json/fork_numbers.rs)은 작업 재개 시 사용량과 무관한 음수·소수·지수 표기를 확인한다. 토큰 필드는 기존 정수 조건을 유지한다. 처리할 수 없는 입력은 기존 Python 해석기로 넘긴다.
- [Python 재검사](../wave/usage/fork_usage.py)는 32KiB 이상인 일반 bytes 응답을 LF 기준으로 한 줄씩 읽어 전체 행을 동시에 복사하지 않는다.
- [설치본 검사](../tests/installed/installed_fork_numbers.py)는 실제 Rust 함수 사용과 Python 대체 처리의 횟수 및 결과를 확인한다.

- [대형 응답 재검사](../wave/usage/fork_usage.py)는 일반 bytes 입력에서 32KiB 이상인 행을 복사하지 않고 원본을 참조해 UTF-8로 해석한다. 이전 행에서 읽은 객체는 다음 행을 해석하기 전에 해제한다.
- [Rust 문자열 판정](../src/usage/json/fork_escapes.rs)은 이스케이프된 키와 이벤트 종류를 사용량 예약어와 비교한다. 문자열 문법과 UTF-8을 검사한 뒤 예약어 다섯 개와 같은 뜻인 키를 복사 없이 일반 키로 처리한다.
- [설치본 검사](../tests/installed/installed_fork_numbers.py)는 긴 응답과 이스케이프된 문자열에 대해 Rust 처리 결과와 Python 재검사 횟수를 대조한다.

- [중복 수치](../src/usage/json/fork_json.rs)는 같은 수치 키의 값이 모두 지원하는 정수이면 마지막 값을 쓴다. 지원하지 않는 수치가 앞에서 덮어써졌더라도 Python이 전체 입력을 다시 확인한다. [설치본 검사](../tests/installed/installed_fork_numbers.py)는 결과와 재검사 횟수를 함께 검사한다.
- [복구 후보 선택](../wave/recovery/recovery_target.py)은 명시한 토큰과 일치하는 위치를 최대 8개 후보에서 [Rust](../src/workflow/recovery/recovery.rs)로 판정한다. 입력 검증과 실행 중인 후보 제외는 Python에 남는다. 표시용 선택은 실행 권한을 부여하지 않는다.

## 남은 Python 경로

이번 전환 직전 소스 기준으로 `wave`에는 Python 215개 파일이 있고, 이 중 48개가 `native_metrics`를 직접 언급한다. 간접 호출과 예외 처리가 있어 파일 수로 전환율을 계산하지 않는다. `tools`의 27개 파일은 패키징과 분석 등 개발 도구로 별도 집계한다.

| 경로 | Python 파일 | 다음 판단 기준 |
| --- | ---: | --- |
| 실행 | 46 | 결과 회수 순서, 중단과 실패의 우선순위 |
| 사용량 | 31 | 응답 크기와 실제 Python 재검사 횟수 |
| 복구 | 24 | 활성 작업 제외, 모호한 후보 거부 |
| 그 외 | 114 | 계획·상황판·저장 등 기능별 호출 빈도와 부작용 |

## 결과 회수와 이벤트 처리

- **이전 구현** · [동시 완료 순서](../src/workflow/collect_order.rs)는 완료한 작업 번호를 오름차순으로 반환한다. [실행 대기열](../tests/oracle/ready_queue.py)은 한 작업만 완료됐을 때는 이 함수를 호출하지 않는다. 두 작업이 함께 끝나면 임시 사전과 반복문 없이 Rust가 돌려준 두 번호를 검증해 기존과 같은 리스트로 반환한다. 여러 작업이 완료됐을 때는 번호의 누락·중복과 순서를 확인하고, 함수가 없거나 결과가 잘못되면 Python 정렬을 사용한다. 첫 실패를 보존하고 실행 중인 작업을 회수한 뒤 취소보다 실패를 먼저 보고한다.
- [이벤트 종류](../src/usage/json/fork_json.rs)는 일반 키와 이스케이프된 키를 합쳐 `type`이 중복되면 마지막 값을 적용한다. 이스케이프된 `turn.completed` 값도 판별한다. 일반 키와 이스케이프된 키가 섞여도 마지막 `usage` 값을 적용한다. 완료 이벤트가 여러 개이거나 마지막 사용량이 유효하지 않으면 Python에서 전체 입력을 다시 확인한다.
- [긴 문자열 검사](../src/usage/json/fork_string_scan.rs)는 긴 일반 구간을 묶어서 읽고 따옴표, 역슬래시, 제어 문자와 마지막 조각은 기존 문법에 따라 처리한다.

- [회수 판정](../src/workflow/collect_order.rs)은 여러 작업이 동시에 완료되면 성공·실패 및 이전 오류 유무에 따른 네 가지 규칙을 한 번에 반환한다. 정렬 호출은 별도다. 실행기는 각 결과를 순서대로 읽고 기존 첫 오류를 유지한다. 한 작업만 끝나면 기존 단일 판정을 사용한다. 새 함수가 없거나 값이 잘못되면 같은 규칙을 Python으로 적용한다.

### 대기열 복구와 사용량 재검사

- [대기열 복구](../src/workflow/recovery/queue_recovery.rs)는 대기 여부, 점유 상태, 승인 여부와 계획 일치 여부로 다섯 상태를 판정한다. 네 입력이 모두 참·거짓일 때만 Rust에 전달한다. 기존 Python 판정과 다르거나 구버전 라이브러리를 사용하면 Python 결과를 유지한다. 잠금과 실행 권한은 기존 실행기가 관리한다.
- **이전 구현** · [완료 회수](../tests/oracle/ready_queue.py)는 실제 Future 하나만 들어 있는 일반 집합에서 정렬을 생략한다. 동시 완료 시에는 기존 순서와 첫 오류를 유지한다.
- [사용량 해석](../src/usage/json/fork_numbers.rs)은 정수 표기 `-0`을 0으로 처리한다. 소수·지수 표기와 범위 밖의 수치는 기존 재검사 경로를 유지한다.
- [관측](../wave/usage/fork_usage.py)은 `with observe_counts() as report:` 범위에서만 Rust 처리와 Python 재검사 사유별 횟수를 모은다. 원문이나 경로를 저장하지 않는다.

### 대기 작업 선택과 복구 비용

- [Rust 실행 자리 판정](../src/workflow/planning/queue_slot.rs)은 대기 순번과 현재 실행 수, 상위 작업의 분기 수와 결과 수집 여부, 중지 상태를 받는다. 상위 작업이 하나이거나 결과가 수집됐을 때 두 자리를 허용한다. 기존 `ccc_admit` 규칙으로 맨 앞 작업이 시작 가능한지 판정한다.
- [실행기](../wave/execution/queue/addition_queue.py)는 상태를 기존 순서대로 읽고 [정책 모듈](../wave/execution/queue/queue_policy.py)을 호출한다. Rust 응답이 올바르지 않거나 이전 라이브러리를 사용하면 Python 규칙을 유지한다. 파일 잠금, 재검사와 실제 배정은 실행기가 담당한다.
- [복구](../wave/execution/queue/queue_recovery.py)는 참·거짓 네 값의 조합별 기대 상태를 미리 계산한다. 호출마다 Rust 결과를 확인하고, 이전 응답을 재사용하지 않는다.

### 대기표와 실행 상태 전환

[세 가지 Rust 판정](../src/workflow/planning/queue_transitions.rs)은 외부 동작을 직접 수행하지 않는다. 실행기는 응답이 잘못됐거나 새 함수가 없는 경우에도 기존 Python 규칙을 적용한다.

- **취소·재접속** — [대기표](../wave/execution/queue/resume_ticket.py)의 원문 대신 일치 위치를 비트로 전달한다. 명시적 취소는 해당 항목만 제거하고, 감시 프로세스의 자동 재접속은 강제 종료된 첫 시도에서 대기표가 여전히 유효할 때만 허용한다.
- **이전 구현** · **회수 후 재배정** — [실행 대기열](../tests/oracle/ready_queue.py)은 매번 의존성과 완료·실행 상태를 다시 읽는다. Rust에서 실행 가능한 전체 목록과 가장 낮은 순번을 한 번에 반환한다. Python에서 둘 모두 대조한다.
- **실행 상태** — [실행기 상태 조회](../wave/recovery/runner_state.py)는 실행 표시와 잠금 상태를 읽고 Rust에서 대기·실행·중단을 구분한다. 감시 등록, 잠금 획득, 중단 기록과 실제 재시작은 기존 실행기가 담당한다.

### 대기열 점유와 종료 후 복구

- [점유 판정](../wave/execution/queue/queue_claim.py)은 새 작업과 재개 요청을 구분한다. 다른 작업자가 이미 점유했다면 둘 다 거부한다. 실제 잠금과 소유권 재확인은 실행기가 맡는다.
- [자동 복구](../wave/recovery/auto_recovery.py)는 인계하지 못한 추가 작업이 있으면 보류한다. 실행기 종료와 자식 작업이 남아 있지 않음을 확인하고, 다음 실행 기록이나 인계 가능한 대기열이 있을 때만 재계획을 진행한다. 기존 중지·승인·재시도 조건도 그대로 적용한다.
- 두 경로는 [Rust 함수](../src/workflow/recovery/queue_ownership.rs)의 결과와 독립적인 Python 판정을 대조한다. 함수 누락이나 잘못된 응답으로 허용 범위가 넓어지지 않는다.
- **이전 구현** · [의존성 변환](../tests/oracle/ready_queue.py)은 매번 최신 목록을 읽어 8개 행을 두 정수로 묶어 Rust에 전달한다. 준비 목록과 선택 순번을 모두 검증한다.

### 완료 작업 재사용과 대기표 인계

- [완료 작업 선택](../wave/recovery/reuse_rule.py)은 두 작업 중 한쪽만 검수를 통과한 경우 반대편의 실패·중단 여부와 선행 순서를 확인한다. 결과를 재사용하기 전에 기존 승인 기록과 작업 계약을 다시 검사한다.
- [자식 작업 집계](../wave/recovery/child_hold.py)는 파일 잠금 확인 결과를 최대 32개씩 묶는다. [종료 확인](../wave/recovery/child_watch.py)은 잠금이 남아 있으면 프로세스 그룹을 추가로 조회하지 않는다. 남은 작업이 있으면 복구를 보류한다.
- [대기표 인계](../wave/execution/queue/addition_queue.py)는 잠금 안에서 대기열 선두와 등록 세대를 다시 확인한다. 인계받은 등록 정보가 없거나 이전 세대에 해당하면 점유를 거부한다.
- [Rust 판정](../src/workflow/recovery/recovery_decisions.rs)은 정수만 받는다. 구버전 라이브러리나 잘못된 응답은 Python의 독립 판정으로 처리한다. 파일과 프로세스 관리, 실행 권한은 기존 실행기가 담당한다.

### 검수 직후 중단과 대기열 복원

- 이전 구현(현재 비교 시험 전용) · [다중 재사용](../tests/oracle/multi_reuse.py)은 선행 작업 집합을 한 번 모아 기존 Rust 판정과 Python 대조에 함께 쓴다. Rust가 돌려준 순서는 현재 의존성과 대조하고, 이후에는 검증한 승인 목록을 비트 마스크로 보존한다. 순환이나 승인되지 않은 선행 작업은 계속 거부한다.
- [중단 확인](../wave/recovery/pending_carry.py)은 검수 직후 다음 작업이 이미 시작된 흔적이 없는지 확인한다. 첫 흔적에서 탐색을 멈추며 깨진 심볼릭 링크도 흔적으로 인정한다.
- [대기열 복원](../wave/recovery/queue_handoff.py)은 등록 순서와 복원 대상이 일치할 때만 임시 폴더에 기록한다. 완료된 폴더를 공개한 뒤에도 실제 인계 전에 순서와 세대를 다시 검사한다.
- [Rust 함수](../src/workflow/recovery/resume_checks.rs)는 숫자만 받는다. 라이브러리가 없거나 응답이 틀리면 기존 Python 판단을 사용한다.
- 두 작업이 반드시 필요한 재사용 설치 시험에서만 병렬 슬롯을 보장한다. 제품의 메모리 제한과 세션 간 슬롯 공유는 유지한다.

### 공유 슬롯과 검수 중단 복구

- [슬롯 재시작 시험](../tests/unit/execution/test_session_restart.py)은 별도 프로세스로 슬롯을 점유하고 재시작한 세션이 기존 잠금을 존중하는지 확인한다. 소유자가 비정상 종료된 뒤에는 운영체제가 해제한 잠금을 다시 사용할 수 있다.
- [검수 기록 판정](../wave/recovery/review_gap.py)은 요청 전, 결과 저장, 결과 불명 상태를 구분한다. 결과가 불명확하면 자동 재요청을 막고, 기록이 있더라도 기존 내용 검사를 통과해야 한다.
- [등록 정보 검증](../wave/execution/queue/queue_cleanup.py)은 대기표의 감시 정보가 일치하고 기존 회수 조건을 충족하는 경우에만 등록 세대를 반환한다.
- [Rust 판정](../src/workflow/recovery/resume_evidence.rs)은 상태 숫자만 받는다. 파일과 프로세스 확인은 Python이 맡으며 Rust 응답이 없거나 예상과 다르면 기존 판정을 사용한다.

### 대기열 일괄 회수와 검수 기록 복구

- [회수 대상 선별](../src/workflow/recovery/cleanup_selection.rs)은 대기열 폭과 위치별 회수 가능 여부, 이전 요청에서 넘겨받은 위치만 사용한다. Rust에 대기표의 내용이나 프로세스 번호는 전달하지 않는다.
- [미리보기와 철회](../wave/execution/queue/queue_cleanup.py)는 잠금 안에서 등록 세대를 다시 읽는다. 미리보기 이후 대기표가 바뀌면 철회를 거부한다. Rust 응답이 없거나 Python과 다르면 Python 결과를 사용한다.
- [경합 시험](../tests/unit/execution/test_cleanup_race.py)은 같은 미리보기로 중복 철회를 시도하거나 대기표를 다시 등록한 경우를 검증한다.
- [설치본 중단 시험](../tests/installed/installed_checkpoint.py)은 모의 검수 결과를 쓰기 직전과 직후에 시험 실행기를 종료한다. 결과를 알 수 없으면 자동 재요청을 막고, 저장된 결과는 기존 검증을 거쳐 재사용한다.

### 불완전한 검수 기록과 회수 후 화면 복원

- [기록 형식 판정](../src/workflow/recovery/receipt_shape.rs)은 읽기 실패와 잘못된 형식, 필수 항목 누락을 구분한다. [실행 검증](../wave/execution/review/execution_check.py)은 검수자와 요청, 실행 순서 및 응답을 계속 대조한다.
- [대기표 선별](../wave/execution/queue/queue_cleanup.py)은 세대 목록의 반복 검사를 줄인다. 실제 철회 전에는 등록 상태를 다시 읽는다.
- [상황판](../wave/dashboard/queue_display.py)은 회수 저장 직후 중단되어 표시한 대기표와 저장한 대기표가 달라졌을 때, 같은 세션의 현재 판본을 다시 조회하면 대기열을 갱신한다. 화면 기록은 실행 권한을 부여하지 않는다.

### 실행 단계 계산

[스케줄링](../wave/execution/scheduling/)에서 검증한 작업 최대 8개의 선행 관계를 [Rust](../src/workflow/planning/stage_plan.rs)에 한 번에 전달한다. Python은 단계 번호와 모든 선행 관계를 대조한다. 구버전 라이브러리, 순환, 호출 오류 또는 불일치에는 기존 단계별 처리로 돌아간다. 실제 작업 시작은 개별 선행 작업의 검수 통과와 가용 슬롯에 따른다.

### 병렬 제출과 검수 시작

**이전 구현** [Rust 후보 선택](../src/workflow/planning/dispatch_pair.rs)은 최대 두 개의 실행 후보를 돌려준다. [제출 대기열](../tests/oracle/dispatch_batch.py)은 현재 선행 조건과 실행 상태가 그대로일 때만 다음 후보를 사용한다. 각 제출 전 취소, 실패, 메모리 압력과 공유 슬롯을 확인한다.

두 번째 작업이 자원 부족으로 대기하면 [검수 시작 신호](../wave/execution/scheduling/dispatch_signal.py)를 받아 재평가한다. 신호는 작업 완료를 의미하지 않는다. 자원이 계속 부족하면 검수가 끝날 때까지 기다린다. 검수 도중 자원 변화만으로 즉시 깨우는 기능은 없다.

### 변경분 응답

[작업자 응답 복원](../wave/execution/review/repair/worker_delta.py)은 수정이 허용된 배정 작업의 첫 요청에서 원문을 확인할 수 있는 4,096~81,920바이트 파일에 한해 정확한 문자열 한 구간의 변경을 받는다. 일반 전체 파일 응답도 허용한다. 별도 작업대, 수정 세션 분기 및 재시도에는 기존 방식을 유지한다.

원본 해시와 교체 위치를 확인하고 전체 파일로 복원한 뒤 기존 검수와 저장 절차를 적용한다. 허용된 파일의 변경분이 유효하지 않으면 기존 형식 수정 기회를 사용한다. 범위 밖 경로는 거부한다.

### 병렬 흐름도

선행 작업 위치의 평균을 기준으로 화면의 작업 열을 정렬한다. 같은 위치에서는 기존 순서를 유지한다. 두 방향의 연결선이 같은 구간에서 겹치면 굽는 높이를 달리한다. 작업 번호와 의존 관계, 실행 순서에는 영향을 주지 않는다.

### 자원이 돌아왔을 때

[자원 감시](../wave/execution/capacity/events/resource_watch.py)는 두 번째 독립 작업이 실제 공유 슬롯 경합으로 대기할 때 잠금 해제를 기다린다. macOS에서는 메모리 압력 정상화도 감시한다. Linux의 메모리 압력은 검수 시작과 완료 시 다시 확인한다. 알림은 재검사만 요청하며 기존 메모리·동시 실행 제한과 선행 조건은 유지한다.

[상황판](../wave/dashboard/wait_display.py)은 지원하는 화면에서 실행 중인 작업의 설명 앞에 팀 대기 사유를 잠시 표시한다. [완료 기록 복구](../wave/dashboard/pending_delivery.py)는 재연결 중 사라진 항목을 건너뛰고 다음 기록을 확인한다.

### 완료와 중단 판정

**이전 구현** [Rust 완료 판정](../src/workflow/completion/settle.rs)은 한 번에 완료된 한두 작업의 성공 순서와 첫 오류, 취소 여부에 따른 다음 조치를 계산한다. [Python 연결부](../tests/oracle/settle_batch.py)는 결과를 검증하고 실제 작업 객체를 회수한다. 지원하지 않는 입력과 이전 설치본, 잘못된 반환값에는 기존 경로를 유지한다.

### 응답 방식 비교

[오프라인 비교 도구](../tools/cache_analysis/transfer_report.py)는 같은 작업의 전체 응답과 변경분 허용 응답을 제공사별로 비교한다. 입력은 모듈 설명의 JSON 배열이며 표준 입력으로 전달한다. 비용은 API 기준 추정치이고 구독 청구액과 다를 수 있다. 작업 원문은 입력에 포함하지 않는다.

### 제출과 회수

[상태 판정](../src/workflow/scheduling/dispatch_state.rs)은 제출 전후의 취소·실패, 메모리와 슬롯 거부, 재시도, 대기 중 완료와 취소가 겹치는 경우를 처리한다. [Python 어댑터](../wave/execution/scheduling/policy/dispatch_rules.py)는 선택 함수가 없는 설치본에서도 같은 규칙을 적용한다. 잠금과 작업 객체 수명은 기존 실행기가 관리한다.

[Linux 메모리 감시](../wave/execution/capacity/events/linux_memory_wake.py)는 cgroup v2의 제한·이벤트 파일이 바뀌면 여유를 다시 확인한다. 메모리 사용량 감소만으로는 알림이 오지 않을 수 있어 검수와 완료 신호도 유지한다. macOS에서는 설치 시 상황판 서버 디렉토리 권한을 0700으로 맞춘다.

### 실행 규칙 일괄 조회

**이전 구현** [일괄 규칙](../src/workflow/scheduling/dispatch_rules.rs)은 제출 가능 여부와 대기 중 회수·취소, 종료 상태를 판정하는 조합을 한 번에 제공한다. [실행기](../tests/oracle/ready_queue.py)는 실제 작업 상태를 확인할 때 이 규칙을 적용한다. 기존 설치본에서는 개별 함수를 사용한다.

[캐시 조건 비교](../tools/cache_analysis/cache_matched.py)는 transfer_report와 같은 입력을 받아 제공사별 캐시 토큰 수가 일치하는 쌍만 비용 비교에 포함한다. 적중 수가 같아도 문맥과 과금 조건은 다를 수 있다.

### 완료 회수와 다음 작업

**이전 구현** [통합 함수](../src/workflow/completion/settle_next.rs)는 성공한 작업을 회수한 뒤 실행할 수 있는 후보 두 개까지 함께 반환한다. [실행기](../tests/oracle/ready_queue.py)는 계산에 사용된 상태와 실제 상태를 대조해 후보를 한 번만 사용한다. 취소와 자원 확인은 제출할 때마다 거친다. 이전 설치본은 기존 개별 판정을 유지한다.

[Linux 대기 처리](../wave/execution/capacity/events/linux_memory_wake.py)는 메모리 부족으로 대기할 때 파일 변경 알림을 받는다. 사용량 감소는 알림 없이도 일어나므로 0.25초부터 최대 4초까지 간격을 늘려 여유를 확인한다. 작업 실행 시간에는 제한을 두지 않는다.

### 실패와 부분 완료 처리

**이전 구현** [완료 판정](../src/workflow/completion/effects.rs)은 성공한 결과의 저장, 첫 오류의 보존, 후속 오류의 처리를 작업별로 결정한다. [실행기 연결](../tests/oracle/settle_batch.py)은 최대 256가지 입력 조합의 검증값만 보관한다. Rust 판정은 매번 호출하며 모든 필드를 확인한 뒤 결과를 회수한다. 실패와 취소가 겹치면 실패를 먼저 보고한다. 실행 중인 작업을 마저 회수하는 동안에는 취소 상태를 다시 읽지 않는다. 새 함수가 없거나 반환값이 맞지 않으면 기존 회수 경로를 사용한다.

[자원 감시](../wave/execution/capacity/events/resource_watch.py)는 대기마다 별도 프로세스를 유지하며 사용자 환경의 Python 패키지를 불러오지 않는다. 한 감시를 끝내도 다른 대기에는 영향을 주지 않는다.

## 복구와 작업자 선택

- 이전 구현(현재 비교 시험 전용) · [복구 이력](../src/workflow/recovery/retry_lanes.rs)은 3~8개 작업의 승인·실패 상태를 한 번에 계산한다. [Python 연결부](../tests/oracle/retry_lanes.py)는 결과를 대조한다. 이력 형식이 다르거나 함수가 없거나 값이 다르면 기존 개별 판정을 사용한다. 의존 관계와 원본 반영 권한은 그대로 유지한다.
- [작업자 배정](../wave/planning/routing/worker_tier.py)은 새 계획에서 단순 작업에만 `tier: auto`를 지정한다. 기존 계획은 Sol·Opus를 유지한다. 경량 작업에만 Terra high 또는 Sonnet 5.6 medium을 배정하며 검수자 등급은 유지한다. Terra 지원 여부를 확인하지 못하면 계획에서 Sol을 유지한다.
- [검수 입력](../wave/usage/stable_context.py)은 큰 원본 묶음의 읽기 전용 파일을 먼저 보낸다. 같은 앞부분을 재사용할 여지가 커지며 실제 캐시 적중은 제공자 상태에 따라 달라진다.

### 재개 순서와 배정 예외

- 이전 구현(현재 비교 시험 전용) · [Rust 재개 순서](../src/workflow/recovery/resume_order.rs)가 3~8개 작업의 선행 관계를 검사하고, [연결부](../tests/oracle/resume_order.py)는 각 작업이 선행 작업 뒤에 한 번씩 나타나는지 확인한다. 확인할 수 없으면 기존 순환 검사를 적용한다. 독립적인 작업들의 실제 병렬 실행 순서는 바꾸지 않는다.
- [경로 기준](../wave/planning/routing/sensitive_paths.py)에 걸리는 인증·결제·복구 등은 가벼운 작업으로 표시해도 일반 모델에 맡긴다. 파일 이름만으로 모든 위험을 잡을 수 없으므로 계획자는 변경 내용을 확인해야 한다.
- [최종 검수](../wave/usage/final/prefix_order.py)는 Claude 검수와 두 작업 이상을 다루는 Codex 검수에서 별칭이 없는 큰 원본 묶음을 지시보다 앞에 배치한다. 검수 계약은 맨 앞에 유지하며, 원본은 계속 사용자 입력으로 취급한다. 입력 순서만으로 실제 캐시 적중이 보장되지는 않는다.

## 코드 그래프 1단계

계획자는 [code-graph](../wave/skills/agents/code-graph/SKILL.md)를 지정하기 전에 `W preview-map --impact ROOT BYTES 대상파일... -- 후보파일...`로 영향 후보를 확인한다. 기존 `preview-map`은 그대로 사용한다. 영향 조회는 대상 포함 1~12개 파일로 한정하며 별도 서버나 DB를 요구하지 않는다.

[기존 지도](../wave/planning/repo_map.py)가 경로·크기·해시를 검사하고 파일별 관계를 추정한다. [Rust 탐색기](../src/workflow/planning/code_graph/impact.rs)는 파일 이름이나 내용 없이 번호와 관계만 받아 각 대상에서 양방향으로 탐색한다. [연결부](../wave/planning/code_graph/impact_preview.py)는 Rust 반환값을 대조하며 함수가 없거나 결과가 맞지 않으면 Python으로 판정한다. `engine`으로 실제 사용 경로를 확인한다.

예를 들어 UI → Client → API → Store에서 API가 대상이면 Store는 직접 의존 파일, Client와 UI는 각각 직접·간접 영향 후보다. 대상은 결과에서 제외하며 가장 짧은 경로로 구분한다. 결과는 입력한 파일에 한정된 힌트다. 함수 호출의 증명이나 쓰기 권한으로 해석하지 않는다. 해시 변경 시 다시 조회하며 서버에 자료를 저장하지 않는다.

<a id="graph-evidence"></a>
### 코드 그래프 2단계

계획자가 검색 후보와 파일 해시를 고정하고 필요한 결과만 에이전트에게 전달한다. 세 명령은 모델을 호출하지 않는다.

- `W preview-map --split ROOT BYTES 수정파일... -- 후보파일...`은 수정 대상 1~8개, 전체 최대 12개를 받는다. Rust 영향 탐색기 또는 Python 대체 경로로 각 대상과 그 직간접 사용자를 구한다. 사용자가 겹치는 대상은 연쇄적으로 묶는다. 같은 라이브러리를 읽는 것만으로 합치지는 않는다. 불확실한 파일이 있으면 한 그룹으로 제안한다. 동시 실행 권고는 최대 두 그룹이다.
- `W preview-symbol --graph ROOT FILE LINE COLUMN -- 후보파일...`은 대상 외 1~11개 후보에서 언어 서버가 확인한 위치를 반환한다. 줄과 열은 1부터 세며 열은 UTF-16 단위다. 앞 100건까지 확인한다. 문자열 검색 결과와 의미상 참조를 구분하고 불완전한 결과는 직접 재확인한다.
- `W preview-context --scip ROOT FILE LINE COLUMN -- 후보파일...`은 [SCIP](https://github.com/sourcegraph/scip/blob/main/scip.proto)에서 추출한 UTF-8 JSON 일부를 표준 입력으로 받는다. 전체 12파일, 1 MiB, 발생 위치 4,096개 이내로 제한한다. documents에 relativePath, 현재 파일과 일치하는 text, positionEncoding 2, occurrences를 넣는다. symbol과 symbolRoles, 0부터 세는 단일 행 범위 [행, UTF-16 시작, 끝 제외]가 필요하다. 정의 위치를 1부터 지정하면 같은 심볼의 참조를 최대 100개 반환한다. 바이너리 인덱스의 직접 로딩과 전체 저장소 색인은 지원하지 않는다.

예를 들어 가격과 제목 모듈이 공통 상수를 읽고 테스트가 분리돼 있으면 두 작업을 제안한다. 두 모듈을 함께 사용하는 테스트가 후보에 있으면 한 그룹으로 묶는다. 누락된 호출자나 동적 접근이 있을 수 있어 계획 검수와 통합 시험을 유지한다.

### 병렬 분할과 증분 분석

[분할 엔진](../src/workflow/planning/code_graph/split.rs)이 수정 대상별 역방향 영향 범위와 충돌 쌍, 연결된 그룹을 한 번에 계산한다. [연결부](../wave/planning/code_graph/parallel_preview.py)는 기존 판정으로 결과를 대조한다. 새 함수가 없거나 판정이 다르면 기존 결과를 쓴다. engine 값은 기존 Rust 영향 분석만 성공해도 rust일 수 있다.

계획에 내부 code-graph 스킬을 선택하면 `preview-grouping`이 [분할 권고](../wave/planning/code_graph/graph_advice.py)를 덧붙인다. 여러 파일을 맡는 작업을 포함해 수정 대상 합계 8개, 선언된 tests와 context까지 최대 12개를 분석한다. 파일 그룹이 같은 작업을 공유하면 연쇄적으로 합쳐 task_groups와 동시 실행 권고 한도를 산출한다. 예를 들어 A가 두 파일을 맡고 B와 C가 각각 한 파일씩 영향을 받으면 세 작업이 한 그룹이 된다. 지시문에 인용된 파일과 목록 밖 호출자는 자동으로 포함되지 않는다. 배정표, 승인, 호출 상한, 실행 순서는 바꾸지 않는다.

[증분 저장](../wave/planning/code_graph/graph_cache.py)은 프로젝트와 세션별로 파일 내용과 경로를 대조한다. 변경된 파일을 다시 분석하고 전체 연결을 다시 계산한다. 원문 대신 해시를 저장하며 저장 실패 시 기존 분석을 계속한다. cache_hits는 재사용한 파일 수다. 모델 입력 캐시 적중량과 구분한다.

[Rust 분석기](../src/workflow/planning/code_graph/rows.rs)는 파일의 참조와 다른 파일의 정의를 해시로 대조한다. 기존 캐시 키와 현재 키를 비교해 재사용할 파일과 저장 필요 여부를 결정한다. 순서만 바뀌어도 키 집합이 같으면 쓰기를 생략한다. [연결부](../wave/planning/code_graph/native_rows.py)는 이전 방식과 대조하고 네이티브 함수가 없거나 결과가 다르면 Python 계산을 사용한다. 소스 구문 분석과 권한 검사, 캐시 파일 읽기 및 원자적 교체는 Python이 담당한다.

### 작업자에게 선택적 참조 전달

배정표 v3의 일반 코드 작업에서 `skills`에 `code-graph`를 명시하고 `graph_candidates`에 프로젝트 기준 상대 경로를 나열하면 배정 시 자동 선별한다. 예를 들어 `files`가 `["src/order.rs"]`이면 `graph_candidates`에 `["src/price.rs","src/labels.rs"]`를 줄 수 있다. 후보는 작업당 최대 120개이며 대상과 합쳐 최대 128개, 파일당 80 KiB, 전체 2 MiB다. 계획의 병렬 분할 권고 한도와는 별개다.

[입력 선별](../wave/planning/code_graph/worker_graph.py)은 직접·간접 참조와 역방향 참조, 불확실한 후보를 고려한다. 질문에는 길이 한도 안에서 경로와 심볼을 요약하고 후보 본문이나 쓰기 권한을 추가하지 않는다. 반드시 읽어야 하는 자료를 선택적 후보로 대체하지 않는다. 누락 여부를 확인하고 필요한 경우 후보를 좁힌다. 후보 해시가 바뀌면 배정표를 다시 준비한다.

[어휘 분석기](../src/workflow/planning/code_graph/lex.rs)는 ASCII 단어 위치와 선언을 반환한다. [언어별 처리](../wave/planning/code_graph/graph_lex.py)는 Python import 분석, C 계열 헤더와 함수, Java 네이티브 경계 등을 처리한다. 비ASCII 입력이나 지원하지 않는 설치본 등은 기존 방식으로 분석한다. 구문 트리 전체가 Rust로 이전된 것은 아니다.

[검수 입력](../wave/usage/transport_order.py)은 검수 데이터의 값을 보존하면서 자주 바뀌는 배정 정보를 뒤로 옮긴다. 실제 캐시 사용량은 플랫폼 응답에서 확인한다.

### 반복 분석과 모델 입력 재사용

- Python 파일은 [Rust 선언 분석기](../src/workflow/planning/code_graph/lex.rs)에서 이름의 위치만 받는다. [연결 모듈](../wave/planning/code_graph/python_decls.py)이 기존 정규식과 모든 위치를 대조한다. 비ASCII 입력과 지원하지 않는 설치본은 정규식으로 처리한다.
- 일반 그래프의 파일이 12개를 넘으면 [분석 캐시](../wave/planning/code_graph/analysis_cache.py)가 같은 프로세스와 세션에서 분석 결과를 재사용한다. 매번 경로와 파일 내용을 다시 확인하고 연결 관계를 새로 계산한다. 원문을 디스크에 저장하지 않는다. 최대 256개이며 추정 보관량은 8 MiB 이하다.
- 일반 Claude 호출은 [작업 폴더](../wave/execution/transport/peer_cwd.py)의 경로가 같아도 호출마다 빈 디렉터리를 새로 만든다. 이미 사용 중이거나 격리 조건이 맞지 않으면 임의 경로를 사용한다. 대화 이력 재개와 별개이며 캐시 적중을 보장하지 않는다.

### 배정 순서와 복구

[실행 순서](../src/workflow/planning/lane_policy.rs)는 한두 작업의 첫 그룹을 판정하고, 재계획 때 검수에 통과한 작업과 실패한 작업이 참조하는 선행 작업을 모은다. 배정표 검증과 실행 권한은 기존 경로에 남는다. 실행 단계 계산은 기존 Rust 호출을 한 번만 사용한다.

### Python 구문과 메모리

[단순 Python 구문](../src/workflow/planning/code_graph/python_plain.rs)은 빈 줄, 주석, 단독 `pass`, 밑줄 이름이나 대문자 상수에 대한 일부 정수 대입과 한 줄짜리 함수·클래스 선언을 다룬다. 예를 들어 `LIMIT = 3`, `def _start(): pass`, `def _size(): return 3`과 `class _Tag: pass`가 해당한다. 이 범위를 벗어나거나 확인 결과가 다르면 기존 Python AST 분석을 사용한다. 그래프 캐시에서 한 건만 빼면 되는 경우는 즉시 처리한다. 여러 건은 [일괄 회수](../src/workflow/planning/code_graph/eviction.rs)로 가장 오래된 항목부터 최대 128개씩 확인한다.

### 역할별 캐시

`wave resources RUN`의 `role_cache`는 플랫폼별로 작업, 검수, 최종 검수, 계획 검수의 입력과 캐시 읽기를 집계한다. `complete`가 거짓이면 관측한 부분만 보여 준다. 기존 기록을 0으로 채우지 않는다. 작은 재검수 요청은 공통 원문과 작업 지시를 먼저 보내며 매번 달라질 수 있는 배정 해시와 수정안은 뒤쪽에 둔다. 실제 캐시 적중은 모델과 실행 조건에 따라 달라진다.

재검수에서 동일한 수정 내용이 여러 파일에 있으면 두 플랫폼 모두 입력을 줄일 수 있을 때 수정안 쪽에 중복 경로를 기록한다. 원본과 수정안의 중복 여부는 각각 판정한다. 파일마다 독립적으로 검토하며, 수정안 변경으로 공통 지시가 달라지지 않도록 한다. 검수 입력을 만들 때 같은 원문의 크기는 한 번 계산해 해당 요청에서만 재사용한다. 전송하는 바이트와 순서는 유지한다. 이 최적화는 모델의 캐시 적중을 보장하지 않는다. CLI 대화 보관은 기본적으로 꺼져 있다.

### 배정·대기열·복구

[작업 배정](../wave/planning/assignment.py)은 최대 8개 작업의 의존성을 [Rust 단계 계산](../src/workflow/planning/stage_plan.rs)에 한 번 전달한다. Python은 반환된 단계가 의존성과 일치하는지 확인한다. 지원 범위를 벗어나거나 응답이 유효하지 않으면 실행 준비 단계와 같은 대체 경로를 사용한다.

[대기열](../src/workflow/scheduling/dispatch_rules.rs)은 제출과 중간 점검 규칙을 컴파일 시점에 계산한다. Python은 실행마다 받은 표를 검증하고, 표를 사용할 수 없으면 기존 개별 호출과 호환 규칙을 사용한다. [재계획](../src/workflow/recovery/retry_lanes.rs)에서는 대기·승인·단일 실패 기록을 먼저 구분하고 나머지 이력의 순서와 형식을 검사한다.

[LaneGraph](../src/workflow/planning/lane_graph.rs)는 한 번의 호출에서 최대 8개 작업의 의존성을 한 번 풀어 검사한다. 실행 계획에서는 같은 단계의 작업을 모두 선택한다. 복구 순서를 정할 때는 실행할 수 있는 가장 낮은 번호 하나를 먼저 선택한다. 작업 하나를 완료할 때마다 새로 실행할 수 있는 작업을 확인한다.

[연결 코드](../wave/execution/scheduling/policy/native_decision.py)는 역할 배정과 복구에 사용하는 Rust 함수의 반환 형식을 검사한다. Python은 실행 기록과 승인 범위, 의존 조건을 대조하며 Rust 함수를 사용할 수 없거나 판정이 유효하지 않으면 호환 경로를 사용한다. 실제 프로세스 시작과 결과 회수는 여전히 Python이 담당한다.

## 현재 배정과 복구 경로

1. [실행 호스트](../wave/execution/scheduling/queue_host.py)가 입력과 외부 자원을 연결한다. [Rust 엔진](../src/workflow/scheduling/engine.rs)이 의존성과 완료·실행 마스크, 동시 실행 상한에서 다음 작업과 종료 상태를 결정한다. Python은 반환값과 관찰된 작업 객체의 일치 여부를 확인하며 정상 경로에서 후보를 다시 검색하지 않는다.
2. 새 라이브러리와 실행 폴더가 있는 배정은 [저널](../src/workflow/scheduling/journal.rs)에 먼저 제출을 기록한다. 같은 폴더를 다시 열어 작업을 새로 시작할 수 없다. 프로세스가 종료되면 완료 상태와 진행 중 상태는 복원되지만, 외부 호출의 실제 종료 여부를 확인하기 전에는 재제출하지 않는다. 기록만으로 외부 결과를 복구할 수 없다.
3. 이전 설치본이나 실행 폴더가 없는 호출은 사용 가능한 인터페이스에 따라 메모리 재생 또는 호환 경로를 쓴다. 저널 오류가 발생한 실행은 호환 경로로 재시도하지 않는다. 이전 대기열·회수·배정 구현은 비교 시험 전용이며 실행 패키지에는 넣지 않는다.

### 재계획 시 재사용 결정

- 이전 구현(현재 비교 시험 전용) · [재사용 연결부](../tests/oracle/reuse.py)는 승인 이력과 작업 계약, 실행 폴더의 증거를 확인한다. 3~8개 작업의 정형 입력은 [Rust 복구 판정](../src/workflow/recovery/retry_plan.rs)이 의존성 순환, 단계별 승인과 실패, 선행 조건 충족 여부를 한 번에 판단한다. 반환된 작업 번호를 Python에서 다시 선택하지 않는다.
- 이전 구현(현재 비교 시험 전용) · [이력 변환](../tests/oracle/retry_lanes.py)은 새 함수가 없는 설치본이나 지원하지 않는 입력 형식에 한해 기존 분류를 사용한다. 새 함수가 잘못된 정수나 형식을 반환하면 재사용을 거부한다. 두 작업인 경우의 판정과 중단 시점의 증거 검증은 아직 이 경로로 합치지 않았다.
- 기준 커밋 `b14690c` 대비 실행용 `wave/**/*.py`는 23,704행에서 23,424행으로 줄었다. `NextBatch`는 별도 파일이 아니라 기존 `dispatch_batch.py`에 있던 클래스다. 세 파일 총 602행을 비교 시험으로 분리했고 새 실행 호스트와 호환 코드를 포함한 순감소는 280행이다.

## 다음 전환 순서

1. 저널의 미완료 제출을 실제 작업자 종료 증거 및 검수 결과와 대조해 재시작 후 안전한 자동 재개 범위를 넓힌다.
2. 두 작업 재사용 판정과 계약 대조를 Rust로 옮기고 기존 설치본의 최소 지원 범위를 검증한 뒤 호환 코드를 줄인다.
3. 제출 전 기록과 장애 복구 보장을 유지하면서 저널을 다시 여는 횟수와 동기화 비용을 줄인다.

### Python 의존성 분석

[연결부](../wave/planning/python_edges.py)는 첫 줄의 import 뒤에 단순 상수 선언이 이어지면 [Rust 검사기](../src/workflow/planning/code_graph/python_plain.rs)로 나머지 구문을 확인한다. 의존성을 추가하지 않는다고 확인된 부분만 생략한다. 판정할 수 없으면 원문 전체를 Python AST로 분석한다.

### 대기열과 복구 상태의 소유 범위

- [Rust 대기열](../src/workflow/scheduling/queue_engine.rs)은 같은 스레드에서 [직전 배정의 예상 상태](../src/workflow/scheduling/resident.rs)를 보관한다. 작업 수, 의존성, 완료·실행 상태가 다음 호출의 입력과 일치할 때만 재사용한다. 프로세스를 다시 시작하면 사라진다. 한 번에 두 작업까지 고르고, 세 번째 작업은 앞선 두 작업이 실제로 실행 중이며 상태가 일치할 때만 그 예측을 재사용한다. 실패와 취소 신호는 예측을 폐기한다. Python은 호출 사이에 실행 중인 작업과 결과를 보관하고 실제 제출·회수, 취소 알림, 슬롯 해제를 맡는다.
- [실행 규칙](../src/workflow/scheduling/dispatch_rules.rs)의 선택 함수 `ccc_queue_cycle`은 제출 이후의 대기·알림·중단·종료 조합을 제공한다. 이전 설치본에서 함수가 없거나 반환값이 잘못되면 호환표를 쓴다. 상태 판정용 Python 연결부는 [dispatch_rules](../wave/execution/scheduling/policy/dispatch_rules.py)에 통합했다.
- [복구 이력 분류](../src/workflow/recovery/retry_lanes.rs)는 정규 이력을 판정한다. 이전 설치본과 비정형 입력에는 Python 호환 경로가 남는다.
- 최종 검수에서는 변경 앞뒤의 동일 행을 원본에서 복원할 수 있고 전체 전송 크기가 줄어들 때만 중복을 제거한다. 기본적으로 검수마다 새 세션을 사용한다.
- 작업 검수에서만 `CCC_CLAUDE_REVIEW_FORK=1` 또는 `CCC_CODEX_REVIEW_FORK=1`로 [재검수 세션 분기](../wave/execution/review/repair/review_session.py)를 켤 수 있다. 수정 요청 후 같은 작업과 원본을 확인하면 수정본 전체를 다시 검수한다. 작업자와 검수자는 세션을 공유하지 않는다. 각 CLI에 대화 이력이 남을 수 있다.
- 상황판은 실행 요청에서 확인한 모델과 리즈닝을 표시한다. 계획과 다르면 세부 정보에서 비교할 수 있다. 공급자 내부 라우팅은 확인할 수 없으며 버전이 없는 과거 기록은 그대로 둔다.

### 병렬 실행과 재검수

- [작업자 수](../wave/execution/capacity/session_capacity.py)는 계획과 실행 단계에서 각각 확인한다. CPU가 3개 이상이면 일반 코드 작업을 최대 3개까지 배정할 수 있다. 메모리 압력, 다른 세션이 보유한 추가 슬롯, 의존성에 따라 실제 실행 수는 줄어든다. 구독 잔량은 자동으로 조회하지 않는다.
- [완료 순서](../src/workflow/collect_order.rs)는 완료된 작업만 순회한다. [복구 판정](../src/workflow/recovery/retry_lanes.rs)은 두 작업이 같은 유형으로 수정 후 승인된 경우도 한 번에 처리한다. 실행 중인 작업 객체, 잠금과 재시작 후 기록 확인은 Python이 관리한다.
- [검수 세션](../wave/execution/review/repair/review_session.py)은 원본과 작업뿐 아니라 배정 정보도 확인한다. 배정이 달라지거나 입력에 중복 키 또는 유한하지 않은 숫자가 있으면 세션을 이어 쓰지 않는다. 작업자와 검수자는 세션을 공유하지 않는다.

### 복구와 실행 기록의 현재 경계

[이전 대상 목록](python-inventory.md)에서 실행 경로와 도구를 구분한다. [복구 연결부](../wave/recovery/carry_io.py)는 정규 이력 2~8개를 [Rust 복구 판정](../src/workflow/recovery/retry_plan.rs)에 보낸다. 두 작업은 선행 그룹과 승인 및 반려 이력을 확인하며 세 작업 이상은 의존성도 검증한다. 기존 비교 구현은 tests/oracle에서만 읽는다. 계약 비교, 파일 증거와 아직 제출하지 않은 작업의 판별, 구형 라이브러리 호환 경로는 Python에 남는다.

[실행 기록 소유자](../src/workflow/scheduling/retained.rs)는 한 실행 동안 스레드별 잠금과 상태를 보유한다. 생성 시 파일과 디렉터리를 동기화하고 매 이벤트를 디스크에 반영한 뒤 응답한다. 재개 시 실행 중 표식만으로 다시 제출하지 않는다. [실행 연결부](../wave/execution/scheduling/queue_host.py)는 여전히 작업자 호출, 대기와 결과 회수를 담당한다. [이벤트 전달](../wave/execution/scheduling/dispatch_signal.py)은 구형 라이브러리에서 기존 단건 호출을 사용한다.

다음 전환은 작업 계약과 증거를 검증하는 Rust 인터페이스, 작업자 생존 확인과 재시작 후 회수, 자원 알림과 실행 반복문 순으로 진행한다. 이전 버전과 장애 시 동등성을 확인한 뒤 호환 코드를 제거한다.

[실행 엔진](../src/workflow/scheduling/engine.rs)은 생성·재개 시에만 저장된 이력을 재생한다. 이후 [실행 기록](../src/workflow/scheduling/journal.rs)은 현재 상태의 복사본에 다음 이벤트 하나를 적용하고 저장과 동기화가 성공한 뒤에만 새 상태를 공개한다. 잘못된 전이는 기존 상태를 바꾸지 않으며 기록 실패 시 다시 열어 확인한다. 디스크 형식은 그대로 유지한다.

## 기록을 사용하는 배정 작업과 복구

새 라이브러리가 제공하는 [ccc_queue_drive](../src/workflow/scheduling/driver.rs)는 기록을 사용하는 배정 작업의 반복문을 실행한다. 작업 시작을 기록하고 완료 이벤트를 받아 다음 작업을 선택한다. 실패·취소 시 이미 시작한 작업을 회수한다. [콜백](../wave/execution/scheduling/queue_callbacks.py)이 스레드, 자원 획득과 반환, 작업자 호출 및 대기를 연결한다. 라이브러리에 이 함수가 없거나 기록이 없는 실행은 기존 반복문을 사용한다.

두 작업 중 한쪽의 검수가 끝나고 다음 작업 제출 전에 중단된 경우 [Rust 이력 판정](../src/workflow/recovery/pair_history.rs)이 검수 이력, 최초 배정 그룹과 양쪽 실행 파일의 존재 여부를 함께 확인한다. Python은 중단 표식과 계획 일치 여부를 확인하고 파일 정보를 전달한다. 구버전과 표현할 수 없는 이력에는 기존 판정이 필요하다.

### 남은 실행 책임

- 실행 중인 외부 작업자의 프로세스 그룹과 잠금 확인, 자원 예약과 검수 통지는 Python에서 처리한다. 실행 중 표식만 보고 동일한 호출을 다시 시작하지 않는다.
- 계약과 승인 증거 대조, 재개 요청과 구버전 복구는 아직 Python이 필요하다. 구버전 기록, 변형된 입력, 강제 종료 사례를 포함한 동등성 시험을 통과한 기능부터 이전한다.
- 독립 실행 검사는 Python이 없는 환경에서 설치부터 실행, 강제 종료 후 회수, 검수까지 성공해야 한다. 현재 이 조건을 충족하지 않는다.

### 요청별 역할 설정

승인 전 v3 계획의 최상위에 `"role_overrides": {"codex_worker": {"effort": "xhigh"}, "claude_worker": {"effort": "high"}, "odyssey": {"effort": "xhigh"}}`를 추가하면 해당 요청만 변경된다. `codex_reviewer`와 `claude_reviewer`도 지정할 수 있다. 변경할 키만 전달하고 배정표에서 실제 선택된 역할을 확인한다. 예를 들어 Codex 작업자 모델만 지정할 때는 `"role_overrides": {"codex_worker": {"model": "gpt-6.2-sol"}}`을 사용한다.

명시한 Codex 모델은 로컬 목록과 검수 정책을 모두 만족해야 한다. 현재 지원하는 후보는 Sol 6.1·6.2와 Claude Opus 5.6이다. 검수자는 각각 xhigh와 high를 유지한다. Odyssey는 Claude high 또는 xhigh다. 기존 승인본을 편집하지 않고 새 계획에서 다시 검수받는다. 선택되지 않은 역할, 자동 등급과의 혼용 및 지원 범위 밖의 설정은 거부한다. 계정의 실제 사용 가능 여부는 호출 결과로 확인한다.
