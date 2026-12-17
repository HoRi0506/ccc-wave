"""CCC orchestrator decision support."""


def notice():
    """Return the orchestrator delegation policy notice as a constant string."""
    return (
        "메인 오케스트레이터의 직접 구현·수정·대체 패치 작성을 금지한다. "
        "계획 반려, 작업 실패, 검수 반려, 로그인 만료, 실행기 오류에도 예외가 없다. "
        "진행 중인 작업을 회수하고 동일 요청 안에서 허용된 수정은 작업자에게만 재배정한다. "
        "계획 변경은 Odyssey 재검수 후에만 실행한다. "
        "한도 초과나 실행 불가 시 anchor로 중지하고 원인과 다음 조치를 보고한다. "
        "메인은 계획·배정·추적·검증과 승인된 범위의 검수 통과 산출물 원문 반영만 담당한다. "
        "직접 구현으로 전환하거나 미검수 결과를 clear 처리하지 않는다."
    )
