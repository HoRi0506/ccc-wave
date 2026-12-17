---
name: cready
description: Explicit $cready request only. CCC 계획 작성과 Odyssey 검토.
---

## 0.0.15 우선 분기
{{CCC_SCOPE}}
앱의 계획·실행 요청에서는 아래 portable.md의 ‘현재 대화의 상황판’ 안내를 따른다.
조사·비교·분석, Rust 전용 통합 조건 밖의 개발, Python, C, C++, Java, JS/TS, Go, 혼합 프로젝트와 LSP 탐색은 아래 파일을 먼저 읽고 해당 스킬의 wave 절차만 수행한다.
`$HOME/Library/Application Support/CCC/wave/current/.agents/skills/ccc/portable.md`
조사에는 프로젝트 초기화가 필요 없다. 새 경로의 계획, 실행 및 설정에는 아래의 Rust 전용 절차를 적용하지 않는다. 같은 요청을 중복 실행하지 않는다. 단일 무의존 Rust 라이브러리 변경은 아래 절차를 유지한다.

현재 요청은 cready이다. 설치된 아래 지침과 관련 참조를 읽고 요청 범위에서 계획 작성과 Odyssey 검토을 수행한다.
`$HOME/Library/Application Support/CCC/wave/current/.agents/skills/ccc-b-prepare/SKILL.md`
프로젝트 작업 폴더에서 다음 helper를 사용한다.
`/usr/bin/python3 -E -s -B "$HOME/Library/Application Support/CCC/wave/current/scripts/ccc_preview.py" cready`
설정·계획·실행을 구분하고 모델·인증 오류를 성공으로 간주하지 않는다.
