# CCC 스킬 관리

사용자 진입점은 `ccc`, `csetup`, `cready`, `crdy`, `cgo`, `cclose`의 각 폴더에 있는 `SKILL.md`다. `ccc/portable.md`는 공통 실행 절차이고 `ccc/scope.md`는 패키징할 때 각 진입점의 `{{CCC_SCOPE}}`에 들어간다. GitHub 작업에는 [별도 지침](github/SKILL.md)을 사용한다. 사용자 명령을 추가하려면 CLI와 설치 대상에도 등록해야 한다.

## 에이전트 전용 스킬

1. [기존 예시](agents/test-design/SKILL.md)를 복사해 `agents/<id>/SKILL.md`를 만든다. ID는 영문 소문자로 시작하고 소문자, 숫자, 하이픈으로 48자까지 쓴다.
2. 첫 세 항목은 순서대로 폴더명과 같은 `name`, 한 줄 설명 `description`(160자 이내), 공백으로 구분한 `triggers`다. 지원 조건은 implement, repair, tests, context, multi다. 본문은 공백 정리 후 900자 이내다.
3. 새 설치본을 만들 때 폴더가 자동 수집된다. 삭제하려면 폴더를 제거하고 다시 묶는다. 설치할 때 사용자 스킬 목록에는 노출되지 않는다. 프로젝트에 있는 임의의 지침을 자동으로 읽지 않는다.
4. `wave agent-skills`로 설명을 확인한다. 계획의 작업에 `"skills":"auto"`를 쓰면 작업 종류, 참고 파일, 복수 파일 순으로 최대 3개를 선택한다. 특정 조합은 ID 배열로 지정한다. 같은 조건에서는 ID 순서가 적용된다. 선택한 지침이 달라지면 계획을 다시 검토한다.
