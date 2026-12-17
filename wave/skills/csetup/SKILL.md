---
name: csetup
description: Explicit $csetup request only. CCC 프로젝트 초기 설정 및 진단.
---
## 프로젝트 도구 확인 · 우선 실행

로그·상황판만 요청했다면 해당 명령만 수행한다. 일반 프로젝트 설정 요청은 Rust를 포함해 먼저 실제 프로젝트 절대경로 ROOT에서 아래 절차를 수행한다. 연구만 할 때는 도구를 설치하지 않는다.

셸 PATH에 설치 경로가 없어도 아래 절대 경로로 실행한다. `which ccc-wave` 실패만으로 미설치라고 판단하지 않는다. 일반 설정에서는 **매번** 신뢰하는 설치본 `"$HOME/.local/ccc-wave/bin/ccc-wave" doctor --repair`를 먼저 실행한다. 별도 설치 경로라면 확인된 사용자 설치본만 쓴다. 진단을 건너뛰지 않는다. 누락된 런타임 복구와 현재 대화 재연결은 각각 한 번만 허용한다. 구독 로그인 미확인, CLI 누락, 권한 제한, 복구 실패는 즉시 사용자에게 알리고 해당 문제의 해결 방법을 안내한다. CLI 누락 시 설치 경로 확인, 인증 문제는 해당 공식 CLI에서 로그인 후 다시 셋업하도록 한다. 비밀번호나 인증값을 요청하지 않는다. 모델 응답까지 검증했다고 말하지 않는다. 실패 시에도 가능한 로컬 도구 확인은 계속하되 전체 성공으로 표시하거나 진단을 반복하지 않는다. 실행 파일이 없으면 설치 안내 후 중단한다. S logging으로 현재 상태를 알려준다. 별도 요청이 없으면 기록을 켜지 않는다. 신규 설치 기본값은 off다. 프로젝트 안의 실행 파일은 사용하지 않는다.

    S() { /usr/bin/python3 -EsB "$HOME/Library/Application Support/CCC/wave/current/scripts/ccc_preview.py" csetup "$@"; }

0. 먼저 S scope로 이 대화의 범위를 확인한다. 특정 하위 폴더 설정 요청이면 상위 폴더를 검사하기 전에 S select ROOT 상대폴더... 로 지정한다. 실패하면 중지한다. 선택된 경우 아래의 ROOT는 각각의 선택 폴더이며 Rust도 portable.md만 사용한다. 여러 폴더의 설치 동의와 검사 결과는 섞지 않는다.
   - `$csetup 셋업해줘` 또는 스킬만 호출해도 현재 프로젝트의 설정과 상황판 연결을 함께 수행한다. 홈이나 파일 시스템 루트처럼 범위가 지나치게 넓으면 탐색 전에 프로젝트 경로를 확인한다. 선택된 범위를 우선한다.
   - 도구 설치 질문 전에 진단에서 connected 또는 reconnected가 확인된 경우에만 S dashboard로 원래 대화의 링크를 받는다. 성공하면 S sessions에서 current가 connected인지 확인하고 받은 링크를 사용자에게 보여준다. 앱에서 열 수 있으면 기존 상황판 탭을 재사용하거나 옆에 연다. 재연결이 필요하면 아래 지침을 따른다. 대화 ID가 없거나 연결 실패 시 성공으로 표시하지 않는다. 도구를 설치하지 않아도 연결은 유지한다.
1. 이어서 S tools ROOT를 실행한다. project_environment가 있으면 추가 지시를 기다리지 말고 루트별 환경 준비까지 제안한다. Python이 없으면 Python 환경을 만들지 않는다.
   - scan.test_readiness에서 누락 항목과 추가 확인할 테스트를 루트별로 안내한다. 설치된 도구와 프로젝트 테스트 등록 여부는 따로 표시한다.
   - configured는 기존 연결을 재사용하고 S verify-tools ROOT로 확인한다. planned이면 S tools ROOT project-env로 현재 선택을 확인한다. .venv 또는 venv가 있으면 재사용하고 없으면 uv 또는 표준 venv로 .venv를 만든다. Pyright는 Node.js 기반으로 환경 안의 ccc-node에 설치한다. pytest와 ruff는 프로젝트에서 필요한 경우에만 포함한다. 프로젝트 자체의 패키지나 설치 스크립트는 실행하지 않는다.
   - 전체 루트별 경로, 기존 환경 변경 여부, 필요한 도구·명령·네트워크 사용과 blocked를 함께 보여주고 설치 또는 기존 환경 연결 동의를 한 번에 받는다. 동의한 루트마다 S install-tools ROOT APPROVAL project-env를 수행한다. 다른 루트의 승인값을 쓰지 않는다. Node.js와 npm이 없으면 먼저 그 조건을 안내하고 준비 후 다시 조회한다. unsafe·불완전한 환경은 덮어쓰지 않는다. 실패해도 다른 루트의 결과와 설정을 유지한다.
   - 설치가 중단되면 다음 셋업에서 S tools ROOT project-env의 resume을 확인한다. 완료한 단계는 재사용하고 남은 도구만 제안한다. preserve는 CCC가 만든 미완성 폴더를 같은 루트의 .ccc-incomplete-로 시작하는 비공개 폴더에 보존한 후 해당 단계부터 다시 진행한다. 새 경로와 설치 범위를 설명하고 새 계획에 동의를 받는다. 설치 중이거나 대상이 교체됐거나 출처를 확인할 수 없으면 변경하지 않는다. 복구 후 preserved 경로와 검증 결과를 보고한다.
   - 바로 S verify-tools ROOT로 재검증하고 설치·재사용·미확인을 구분한다. project-env에 포함된 도구를 아래 공용 설치 목록에 중복으로 넣지 않는다. 기존 연결이 유효하지 않으면 다시 확인한다. 거절한 항목은 재요청하지 않는다. 나머지 도구는 아래 순서로 진행한다.
2. 누락 항목 중 자동 설치 가능한 ID로 S tools ROOT ID... 를 호출해 선택안을 준비한다. 명령과 위치, 용도, 공유 의존성·네트워크 사용을 설명하고 **이번 선택안에 대해 사용자에게 설치할지 질문하고 응답을 기다린다**. 전체 또는 일부 선택과 건너뛰기를 제공한다. 초기 설정 요청, 에이전트의 실행 권한, 과거 또는 포괄적 승인은 동의가 아니다. 다른 작업자가 대신 승인하지 않는다. 사용자가 일부만 선택하면 처음 안내한 명령과 범위에 속하는 선택만 다시 계산한다. 달라진 명령·추가 의존성은 다시 묻는다.
3. 이번 명시적 동의가 있을 때만 해당 선택안의 approval 값과 동일 ID들로 S install-tools ROOT APPROVAL ID... 를 실행한다. 서버나 도구가 내놓은 명령은 실행하지 않는다. 거부·무응답 시 설치하지 않는다. 거부하면 가능한 기능과 대체 검색을 안내하고 설정을 계속한다.
4. 설치 후 checked, after를 보고하고 S verify-tools ROOT 로 재검증한다. 명령 실패·변경된 계획·동의 범위 밖의 추가 도구는 anchor로 보고한다. 자동 재시도나 관리자 권한 요청, 전역 설정 변경은 하지 않는다. 준비가 필요한 도구는 별도 동의를 받는다. 이후 비 Rust는 portable.md의 설정과 탐색을 따르고, 지원하는 Rust 프로젝트는 아래 init-paired 절차를 보존한다.

연결 확인 후 이 컴퓨터의 상황판을 안내한다. Linux에서는 S dashboard가 출력한 비공개 링크를 사용자에게만 제공한다. macOS는 http://localhost:49364/ 도 사용할 수 있다. 대화 식별자가 없으면 등록을 보장하지 않는다.

dashboard-access-denied는 로컬 접근 제한이다. 완료된 폴더·도구 설정을 보존하고 상황판 미연결을 별도로 보고한다. 동일한 사용자와 원래 대화에서 허용된 로컬 소켓 접근으로 S dashboard만 재시도한다. 불가능하면 사용자에게 일반 터미널에서 `"$HOME/.local/ccc-wave/bin/ccc-wave" dashboard`로 열도록 안내한다. 외부 터미널 실행만으로 원래 대화가 등록되지는 않는다. 권한 완화, 관리자 실행, 임의 서버 종료는 하지 않는다.

S dashboard는 미전송 완료 기록을 최대 두 건 대조한다. 모델 호출은 없다. 재접속 시 기존 대화의 작업 권한은 가져오지 않는다. $cclose는 현재 대화만 Disconnected로 옮기며 기록은 유지한다.

## 로컬 기록 보관 기준

S storage auto on 또는 off는 사용자의 요청이 있을 때만 사용한다. 기본은 꺼짐이다. 활성화 이후 finish 또는 finish-trusted로 전달이 확인된 실행 경로를 비공개 대기 목록에 최대 512개 보관한다. 최근 32건을 보호하고 완료할 때마다 최대 4건의 오래된 검증 기록에 한해 용량 범위 내 압축 사본을 만든다. 원본 삭제는 없다. 자동 보관 결과에서 waiting은 최근 32건을 제외한 대기 수다. dropped_from_queue가 true이면 오래된 항목 하나를 추적 목록에서만 제외했음을 알린다. archive_bytes와 limit_bytes가 있으면 사본 폴더의 현재 크기와 한도도 함께 안내한다. 기간이나 한도 변경 시 자동 보관은 다시 꺼진다.

일반 설정 시 S storage를 조회해 사용자별 최소 경과 일수와 용량 경고 기준, 자동 삭제 꺼짐과 선택 정리(compact_selected) 상태를 안내한다. 보관 설정만 요청한 경우 프로젝트 탐색 없이 이 절차만 사용한다. 기본값은 30일과 512MiB이며 조회만으로 파일을 만들지 않는다. 사용자가 변경을 지시한 경우만 S storage set DAYS LIMIT_MIB로 저장하고 다시 조회한다. DAYS는 0~36500, LIMIT_MIB는 1~1048576의 정수다. 이 설정은 사용자가 선택한 기록의 보관 미리보기에 적용된다. 다른 대화의 기록이나 폴더를 자동으로 수집하지 않는다.


선택한 기록의 원본 정리는 기본 꺼짐이다. 사용자가 명시적으로 요청할 때만 S storage compact on 또는 S storage compact off로 바꾼다. 최소 보관 기간은 1일이다. 기간이나 용량 한도를 변경하면 다시 꺼진다. 켜도 전체 기록을 검색하거나 백그라운드에서 지우지 않는다. 별도로 원본 정리를 요청한 기록만 portable.md의 archive-compact 절차를 따른다.

## 0.0.15 우선 분기
{{CCC_SCOPE}}
조사·비교·분석, Rust 전용 통합 조건 밖의 개발, Python, C, C++, Java, JS/TS, Go, 혼합 프로젝트와 LSP 탐색은 아래 파일을 먼저 읽고 해당 스킬의 wave 절차만 수행한다.
`$HOME/Library/Application Support/CCC/wave/current/.agents/skills/ccc/portable.md`
조사에는 프로젝트 초기화가 필요 없다. 새 경로의 계획, 실행 및 설정에는 아래의 Rust 전용 절차를 적용하지 않는다. 같은 요청을 중복 실행하지 않는다. 단일 무의존 Rust 라이브러리 변경은 아래 절차를 유지한다.

현재 요청은 csetup이다. 설치된 아래 지침과 관련 참조를 읽고 요청 범위에서 프로젝트 초기 설정 및 진단을 수행한다.
`$HOME/Library/Application Support/CCC/wave/current/.agents/skills/ccc-b-prepare/SKILL.md`
프로젝트 작업 폴더에서 다음 helper를 사용한다.
`/usr/bin/python3 -E -s -B "$HOME/Library/Application Support/CCC/wave/current/scripts/ccc_preview.py" csetup`
로깅 옵션은 csetup logging [on|off]로 조회 또는 명시 변경한다. 기본값은 off다.
설정 요청에서는 ccc-b-prepare의 일반 초기화 순서 대신 이 순서를 우선한다. 먼저 지정된 프로젝트가 실제 Rust 프로젝트이며 홈이나 상위 프로젝트가 아닌지 확인한다.
신규 프로젝트에 .ccc-b/model-routing.toml이 없으면 반드시 csetup init-paired PROJECT부터 실행한다. 설정 전 workspace나 인자 없는 csetup을 실행하면 일반 설정이 생성되므로 금지한다.
.ccc-b/agents.toml이 없으면 csetup agents-init PROJECT를 실행한다. 그 뒤 csetup workspace PROJECT로 루트를 확인한다.
로그 설정만 요청받은 경우 프로젝트를 초기화하거나 모델을 부르지 않고 csetup logging on 또는 off만 사용한다.
기존 설정은 보존한다. csetup check PROJECT 및 csetup agents PROJECT 결과를 확인한다. 위에서 확인한 상황판 링크는 사용자에게만 알려준다.
설정·계획·실행을 구분하고 모델·인증 오류를 성공으로 간주하지 않는다.
