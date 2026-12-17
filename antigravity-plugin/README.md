# CCC Wave · Antigravity Plugin Adapter

Antigravity와 중복되는 기능(Codex 오케스트레이션, Codex 세션 바인딩, 고정 2자 워커 풀)을 제외하고, `ccc-wave`의 **중복되지 않는 모든 고유 기능**을 Antigravity 네이티브 확장(Plugin + 로컬 MCP 서버 + MCP App 사이드 패인)으로 제공하는 어댑터 레이어입니다.

원본 `wave/` Python 모듈(198개 파일)을 수정하지 않고 그대로 임포트하므로 `HoRi0506/ccc-wave`의 업데이트를 계속 병합(merge)할 수 있습니다.

## 기능 매트릭스 (포함 vs 제외)

### 포함된 고유 기능 (19개 MCP 도구 + MCP App 대시보드)
| 영역 | MCP 도구 | 역할 |
| --- | --- | --- |
| **환경·도구 관리** | `wave_doctor`, `wave_scan`, `wave_tools_inspect`, `wave_tools_verify`, `wave_tools_install` | 언어·LSP·테스트 준비도 스캔, 누락 도구 진단, 임시 샘플 실제 검증, SHA-256 승인 기반 안전 설치 |
| **LSP·컨텍스트 패킹** | `wave_query`, `wave_preview_map`, `wave_preview_context`, `wave_preview_symbol` | LSP 의미 조회(+`rg` 폴백), 바이트 예산 의존성 선별, Python import 도달성, 심볼 참조 분류 |
| **DAG·작업 지침** | `wave_preview_graph`, `wave_agent_skills` | 작업 의존성 사이클·병렬 레벨 시뮬레이션, 8종 전문 엔지니어링 지침 카드 자동 매칭 |
| **격리 검사·커밋** | `wave_run_checks`, `wave_commit_subject` | 비밀/빌드 제외 임시 복사본에서 `overrides` 적용 후 오프라인 테스트, 커밋 제목 생성·검증 |
| **근거 고정 리서치** | `wave_resolve_docs`, `wave_public_search`, `wave_research_merge` | GitHub 커밋+줄번호 고정 문서·Wikipedia 리비전·Crossref DOI 수집, 주장 충돌·중복·벤치마크 조건 불일치(`incomparable`) 자동 판정 |
| **교차 검수·대시보드** | `wave_cross_review`, `wave_list_reviews`, `wave_get_review`, `wave_dashboard` | Antigravity ↔ Claude/Codex 교차 검수 게이트, 영수증 저장·조회, Antigravity 사이드 패인 MCP App(`ui://ccc-wave/dashboard.html`) |

### 의도적으로 제외한 중복·Codex 전용 기능
- Codex 전용 대화 오케스트레이션 스킬(`$ccc`, `$csetup`, `$cready`, `$cgo`, `$cclose`) → Antigravity 자체 오케스트레이션(`/plan`, `/teamwork`, 서브에이전트)과 중복
- Codex 세션 추적(`CODEX_THREAD_ID`, `presence.py`, `session_control.py`) 및 외부 브라우저용 `ccc_dashboard` 바이너리 → Antigravity MCP App(`aux_pane`)으로 대체
- 고정 Codex+Claude 워커 풀 실행기(`flow.py`, `peers.py`, `ccc-orchestrator` 바이너리, 대기열 감시자) → Antigravity의 `invoke_subagent` / `swarm` / `run_workflow`와 중복

## 설치 및 테스트

```sh
# 1) (UI 수정 시에만) MCP App 대시보드 번들 재빌드
npm --prefix antigravity-plugin/ui run build

# 2) 로컬 Antigravity 플러그인 설치 (~/.gemini/config/plugins/ccc-wave)
python3 antigravity-plugin/scripts/install_local.py

# 3) 테스트 실행
python3 -B -m unittest discover -s antigravity-plugin/tests -v
```

## Upstream(`HoRi0506/ccc-wave`) 동기화

```sh
git remote rename origin upstream
git remote add origin https://github.com/<내계정>/ccc-wave.git
git fetch upstream && git merge upstream/main
```
