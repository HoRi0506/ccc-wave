# CCC 스킬 관리

사용자 진입점은 `ccc`, `csetup`, `cready`, `crdy`, `cgo`, `cclose`의 각 폴더에 있는 `SKILL.md`다. `ccc/portable.md`는 공통 실행 절차이고 `ccc/scope.md`는 패키징할 때 각 진입점의 `{{CCC_SCOPE}}`에 들어간다. GitHub 작업에는 [별도 지침](github/SKILL.md)을 사용한다. 사용자 명령을 추가하려면 CLI와 설치 대상에도 등록해야 한다.

## 에이전트 전용 스킬

1. [기존 예시](agents/test-design/SKILL.md)를 복사해 `agents/<id>/SKILL.md`를 만든다. ID는 영문 소문자로 시작하고 소문자, 숫자, 하이픈으로 48자까지 쓴다.
2. 첫 세 항목은 순서대로 폴더명과 같은 `name`, 한 줄 설명 `description`(160자 이내), 공백으로 구분한 `triggers`다. 자동 배정 조건은 implement, repair, tests, evidence, navigation, mapping, context, multi다. 본문은 공백 정리 후 900자 이내다.
3. 새 설치본을 만들 때 폴더가 자동 수집된다. 삭제하려면 폴더를 제거하고 다시 묶는다. 설치할 때 사용자 스킬 목록에는 노출되지 않는다. 프로젝트에 있는 임의의 지침을 자동으로 읽지 않는다.
4. `wave agent-skills`로 설명을 확인한다. 계획의 작업에 `"skills":"auto"`를 쓰면 작업 종류, 검증 근거, 언어 서버 탐색, 코드 지도, 참고 파일, 복수 파일 순으로 최대 3개를 선택한다. 특정 조합은 ID 배열로 지정한다. 같은 조건에서는 ID 순서가 적용된다. 선택한 지침이 달라지면 계획을 다시 검토한다.

테스트와 수정 작업에는 [검증 근거](agents/verification-evidence/SKILL.md)를 우선 배정한다. 대상과 참고 파일이 합쳐서 둘 이상이면 [코드 지도](agents/repo-map/SKILL.md)를 고려하고, 그중 .py, .rs, .c, .cpp, .java가 있으면 [언어 서버 탐색](agents/lsp-navigation/SKILL.md)을 먼저 고려한다.

상황판 노드 상세의 ‘작업자 배정 스킬’은 해당 작업자의 지시문에 포함된 스킬이다. 실제 도구 호출 여부나 검수자의 스킬을 나타내지 않는다. 구형 서버이거나 전송 용량이 부족하면 표시를 생략한다.

## 코드 그래프

[code-graph](agents/code-graph/SKILL.md)는 변경 영향 분석이 필요할 때 계획자가 명시하는 내부 스킬이다. [실행 지침](ccc/portable.md)에 따라 제한된 파일에서 의존성과 역방향 영향을 조회하고 해당 작업에 필요한 요약만 전달한다. 기본 자동 배정과 사용자 명령은 그대로 유지한다.

여러 참조 후보가 있는 일반 수정 작업에서는 `graph_candidates`로 [작업자 입력 선별](../../docs/python-runtime.md#작업자에게-선택적-참조-전달)을 사용한다. 선택적 후보의 원문은 전송하지 않는다.

## 계획자가 지정하는 전문 스킬

전문 스킬은 `triggers: specialist`만 단독으로 사용한다. `auto`에는 포함되지 않는다. 계획자는 작업별로 기존 필수 스킬을 포함해 최대 3개를 선택한다. 예를 들어 오류 복구를 고칠 때는 `"skills": ["systematic-debugging", "verification-evidence", "silent-failure-review"]`로 지정할 수 있다. 명시한 목록은 자동 선택을 대체한다.

| 선택 시점 | 내부 스킬 | 기대 결과 |
| --- | --- | --- |
| 여러 설계가 가능한 변경 | [architecture-design](agents/architecture-design/SKILL.md) | 최소 수정안과 구조 변경안을 비교하고 범위가 바뀌면 재계획 |
| 실패를 숨길 수 있는 예외 처리 | [silent-failure-review](agents/silent-failure-review/SKILL.md) | 오류가 사라지는 경로와 근거 |
| 테스트 적정성 검토 | [test-coverage-review](agents/test-coverage-review/SKILL.md) | 검증하지 못한 동작과 경계값 |
| 타입과 인터페이스 변경 | [type-design-review](agents/type-design-review/SKILL.md) | 불변 조건과 직렬화 호환성 |
| 복잡한 변경 검토 | [code-simplification](agents/code-simplification/SKILL.md) | 동작을 보존하는 단순화 제안 |
| Git 작업 인계 | [github-handoff](agents/github-handoff/SKILL.md) | 커밋·PR 초안과 확인 가능한 CI 상태, 정리 후보 |

검수 지침은 기존 작업자와 반대 플랫폼 검수자가 공유한다. Git 인계는 제공된 자료를 이용한 초안 작성으로 제한하며 실제 실행에는 [기존 GitHub 지침](github/SKILL.md)을 적용한다.

## 개발 규칙을 찾는 곳

개발 작업은 선택한 스킬 본문을 작업 지시에 포함한다. 구현자와 반대 플랫폼 검수자는 동일한 작업 지시를 받는다. 제약을 추가할 때는 해당 스킬 한 곳에서 관리한다. 선택 조건이 겹치면 배정표의 실제 선택 목록을 확인한다.

| 작업 | 에이전트용 규칙 | 확인할 내용 |
| --- | --- | --- |
| 구현 | [implementation](agents/implementation/SKILL.md) | 파일 크기, 기능별 모듈, 함수와 상태의 경계 |
| 오류 수정 | [systematic-debugging](agents/systematic-debugging/SKILL.md) | 원인, 최소 수정, 재발 방지 |
| 테스트 | [test-design](agents/test-design/SKILL.md) | 책임별 분류, 경계 조건 |
| 검증 | [verification-evidence](agents/verification-evidence/SKILL.md) | 검사 근거와 크기 예외 |
| 파일 배치 | [repo-map](agents/repo-map/SKILL.md) | 기능별 디렉터리와 의존 방향 |
| 병렬 분할 검토 | [code-graph](agents/code-graph/SKILL.md) | 여러 파일을 맡은 작업의 그룹과 공통 호출자, 심볼 참조, [조회 한계](../../docs/python-runtime.md#graph-evidence) |
| 여러 파일 변경 | [interface-change](agents/interface-change/SKILL.md) | 호출부, 공개 인터페이스, 호환성 |

직접 작성한 코드의 250줄 기준은 구조 검토에 사용한다. 저장소가 정한 엄격한 제한은 그대로 적용한다. 새 파일이나 디렉터리가 필요하지만 배정 범위를 벗어날 때는 오케스트레이터가 범위를 다시 계획하고 검토받는다. 기존 승인에 다른 지침을 끼워 넣지 않는다.

[OmO의 조건별 규칙 적용 방식](https://github.com/code-yeongyu/oh-my-openagent/blob/dev/docs/reference/features.md)을 참고했다. CCC는 패키지에 포함된 스킬만 선택한다.
