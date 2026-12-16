---
name: cclose
description: Disconnect this Codex conversation from the CCC Wave dashboard. Keep jobs, history and folder selection.
---

현재 대화의 상황판 연결만 끊는다. 다른 세션을 지정하거나 프로세스나 기록을 삭제하지 않는다. 프로젝트 검사, 모델 호출, 설정 초기화를 하지 않는다.

    /usr/bin/python3 -EsB "$HOME/Library/Application Support/CCC/wave/current/scripts/ccc_preview.py" cclose

current가 disconnected인 경우만 연결 해제를 확인한다. 진행 중인 작업은 계속되며, 이 대화에서 $csetup을 다시 실행하면 연결된다. Anchor이면 확인되지 않은 이유를 전달한다. 대화 ID를 추정하거나 변경하지 않는다.
