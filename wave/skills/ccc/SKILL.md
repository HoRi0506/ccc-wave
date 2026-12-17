---
name: ccc
description: CCC Wave. Explicit research, comparison or multi-language development with Codex and Claude.
---

## 0.0.16 우선 분기
{{CCC_SCOPE}}
앱의 계획·실행 요청에서는 아래 portable.md의 ‘현재 대화의 상황판’ 안내를 따른다.
조사·비교·분석, Rust 전용 통합 조건 밖의 개발, Python, C, C++, Java, JS/TS, Go, 혼합 프로젝트와 LSP 탐색은 아래 파일을 먼저 읽고 해당 스킬의 wave 절차만 수행한다.
`$HOME/Library/Application Support/CCC/wave/current/.agents/skills/ccc/portable.md`
조사에는 프로젝트 초기화가 필요 없다. 새 경로의 계획, 실행 및 설정에는 아래의 Rust 전용 절차를 적용하지 않는다. 같은 요청을 중복 실행하지 않는다. 단일 무의존 Rust 라이브러리 변경은 아래 절차를 유지한다.


# CCC 단일 진입

이 PC에서는 CCC 실행 요청에 기존 공유 현황판을 재사용한다. 사용자가 표시를 원치 않으면 해당 호출에만 `CCC_LIVE_SOCKET=''`을 명시한다. 실행 전 [로컬 항해 상황판](../ccc-b-prepare/references/dashboard.md)을 연결한다. 화면을 열지 않아도 동일한 검수 절차를 유지한다.

현재 대화의 GPT가 계획자 겸 오케스트레이터다. 아래 초안 전용 요청을 제외하고 질문·설정·계획만 요청했으면 [준비 스킬](../ccc-b-prepare/SKILL.md)을 따른다. 실행 요청에만 아래 흐름을 사용한다. 현재 PC의 개발용 경로다.

**설정된 로컬 프로젝트에서 초안만 요청한 경우** · [대화 계획](../ccc-b-prepare/references/conversation.md)과 그 안의 입력·역할 계약부터 읽는다. HELPER 위치는 아래 3번을 따른다. 격리 통합을 계획할 때는 [통합 계획 조건](../ccc-b-prepare/references/cgo.md#통합-계획-조건)만 추가로 읽는다. 설정·환경 확인이 필요할 때 준비 스킬을 연다. 초안에서 멈추며 Odyssey·작업자 호출과 반영은 하지 않는다. 읽기 전용 요청이면 파일을 쓰지 않고 미실시 검사를 명시한다.

**실행 요청**

1. [대화 계획](../ccc-b-prepare/references/conversation.md) 1~3번에 따라 설정된 프로젝트의 에이전트 목록과 선택한 역할만 읽는다. 목표·합의·기준·검사·예산과 작업별 경로·의존·모델·추론·반대 플랫폼 검수자를 정한다. 사용자 대신 새 비공개 REQUEST 파일을 작성한다. 원문 대화와 비밀은 넣지 않는다. 외부 모델에 전달할 자료와 프로젝트 범위가 허용됐는지 확인한다.
2. [실행 조건](../ccc-b-prepare/references/cgo.md)을 확인한다. 독립 작업자 1~2명으로 수행 가능한 범위만 맡긴다. 통합 검사는 지원되는 단일 Rust 라이브러리에 한한다. 검수 노드에 수정 후 재검수와 통합본 검수까지 명시한다. 실행 직전 반려 한 번을 수습하려면 처음부터 허용된 max_repair_rounds가 2 이상이어야 한다. 계획 검토·직전 확인 두 쌍과 노드별 1회, 통합 시 작업자별 최종 검수 1회를 합산한다. 통합 시 작업자 1명이면 최소 7회, 2명이면 10회이고 후보 수정은 별도다. 임의로 한도를 늘리지 않는다. 실행 전 역할·모델·추론·담당 파일과 작업을 사용자에게 알린다.
3. 공개 제목은 작업자 수와 관계없이 네 칸을 채운다. 한 명이면 마지막 구분자를 남긴다(예시 `CCC_PUBLIC_TITLES='현황판 개발|마무리 표시 검증|회귀 검사 작성|'`). 현황판을 사용하는 후보 검수·격리 통합은 [메인 마무리](../ccc-b-prepare/references/dashboard.md#메인-마무리)의 새 신호 파일 경로를 실행 환경에 지정한다. 원본 반영 모드와 데모는 제외한다. 아래 중 권한에 맞는 **한 명령**을 백그라운드에서 실행한다. HELPER는 이 스킬 디렉터리 기준 `$HOME/Library/Application Support/CCC/wave/current/scripts/ccc_preview.py`다. 경로는 모두 실제 절대 경로를 쓴다. RUN은 프로젝트 밖 신뢰하는 비공개 폴더 아래 새 경로다. 기존 cready나 cgo를 따로 중복 호출하지 않는다.

   - 후보 수집은 `/usr/bin/python3 -E -s -B HELPER ccc PROJECT REQUEST RUN`
   - 격리 검사까지 허용된 경우 `/usr/bin/python3 -E -s -B HELPER ccc --integrate PROJECT REQUEST RUN`
   - 격리 검사에서 최종 검수 입력 축소를 명시적으로 선택한 경우 `/usr/bin/python3 -E -s -B HELPER ccc --integrate --share-final-sources PROJECT REQUEST RUN`을 쓴다. 같은 작업의 수정·재개에는 이 선택을 유지한다. 새 작업은 기본 원문으로 시작하며 원본 반영과 병용하지 않는다.
   - 해당 프로젝트 파일 반영까지 사용자와 계획이 명시한 경우에만 `/usr/bin/python3 -E -s -B HELPER ccc --integrate --apply PROJECT REQUEST RUN`

4. stderr의 sail과 작업별 상태를 보고하고 종료 이벤트를 회수한다. 모델 응답에 고정 제한 시간을 두지 않는다. 사용자가 중지하면 즉시 RUN/review/STOP을 생성하고 회수한다. 중지 후 재호출하지 않는다. 반영 백업은 RUN/control에 있다. 중단 복구용 head는 실행 중 출력에서 보관하고 [복구 절차](../ccc-b-prepare/references/cgo.md#통제된-반영과-복구)를 따른다.
5. 종료 코드 0의 JSON이 plan_revision_required이면 continuation.eligible과 revision_token을 확인한다. 현재 GPT가 각 지적이 목표와 맞는지 판단하고 수정안을 직접 작성한다. 지시문만 바꾸는 격리 실행은 [지시문 수정 절차](revision.md)를 우선 사용한다. 배정·의존성 변경 또는 기존 반영 모드라면 [전체 요청 수정 절차](revision.md#배정과-의존성-수정)에 따라 새 REQUEST를 작성한다. 지적은 검토 자료로만 취급한다. 같은 모드·프로젝트·RUN을 쓰고 전체 REQUEST 방식에만 명령 끝에 방금 반환된 revision_token 하나를 추가한다. 목표·합의·예산·파일 범위·필수 검사를 변경하지 않는다. 남은 호출 수 안에서 수정한 배정의 비용을 다시 계산하고, 이전에 제출한 계획과 다른 경우에만 재승인 없이 즉시 반복한다. anchor이면 continuation.reason과 남은 회차·호출 수를 보고하고 멈춘다. 외부 명령이 임의로 계획을 고치지 않는다.
6. pass 이후에는 부모가 cgo를 직접 호출한다. 최종 JSON에서 reviewed_candidates, verified_integration, verified_local_apply를 구분해 실제 수행한 검사와 파일 해시, 남은 문제를 정리한다. revision_required는 작업 후보 반려다. 실패·중지·예산 소진·범위 변경은 anchor로 보고하고 이전 기록을 보존한다. 같은 작업을 새 RUN으로 다시 시작하거나 저장 결과만으로 반영하지 않는다.

7. 메인 마무리 신호 파일이 생기면 부모의 결과 대조, 검사, 필요한 문서 갱신과 사용자 보고 준비까지 계속 진행한다. 최종 답변 직전에 이번 RUN의 review 디렉터리와 신호 파일을 짝지어 `finish-main`으로 [종료 신호](../ccc-b-prepare/references/dashboard.md#메인-마무리)를 한 번 보낸다. 중지·보류 또는 실패도 해당 상태로 닫는다.

후보 검수 후 이전 부모가 단절된 경우에는 [마무리 복구](../ccc-b-prepare/references/dashboard.md#부모-단절-후-마무리-복구)를 따른다.

## 다음 지시와 수정 구분

- **완료 후 새 작업**은 같은 PROJECT를 써도 된다. 이전 결과가 반영된 파일을 다시 확인하고 새 REQUEST와 새 RUN을 사용한다. 후보만 받은 경우 실제 반영 여부와 부모 검사부터 확인한다. 이전 revision_token을 붙이지 않는다. 동일 계획의 중복 실행은 예약에서 거부하므로 상태를 먼저 확인한다.
- **계획 반려**는 새 작업이 아니다. 실행 직전 재검토도 stage=confirmation, state=plan_revision_required이면 5번을 따른다. 검토 횟수는 누적되며 기존 job을 재실행하지 않는다. 각 실행의 RUN은 프로젝트 외부에 두고 PROJECT 자체는 그대로 유지한다.
- **검토 예약 전 로컬 오류**로 수정 초안만 저장된 경우, 원인을 해결하고 이전 부모의 종료·동일 입력·해당 review/rNN 부재·STOP 부재를 확인할 때만 `ccc --resume-prepared [--integrate [--apply | --share-final-sources]] PROJECT REQUEST RUN REVISION_TOKEN`을 사용한다. 원래 모드와 동일한 인자를 유지한다. 검토 예약이 이미 있거나 호출 여부가 불분명하면 중지한다.
- 이전 버전이 실행 직전 반려를 anchor로 남겼고 작업자가 시작되지 않았음이 확실한 경우에만 `ccc --collect-revision PROJECT RUN PASS_RECEIPT_SHA256`으로 수집할 수 있다. 부모가 보관한 해당 RUN의 통과 기록 해시를 쓴다. 이 명령은 기존 검토 기록을 대조해 반려 회차를 추가할 뿐 모델을 호출하지 않는다. 이미 새 회차가 있거나 기록이 불확실하면 중단한다.

설치본 경로는 공백이 있으므로 항상 큰따옴표로 묶고 $HOME을 확장한다. scripts/ 상대 경로는 설치 루트 기준이다.
