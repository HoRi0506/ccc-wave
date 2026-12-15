<div align="center">

![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Codex에서 한 번 요청하면, Codex와 Claude가 작업을 나누고 서로의 변경안을 검수합니다.**

[![Preview 0.0.9](https://img.shields.io/badge/preview-0.0.9-e5bf84?style=flat-square&labelColor=101820)](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.9)
![macOS 15+ Apple Silicon](https://img.shields.io/badge/macOS_15%2B-Apple_Silicon-48d8be?style=flat-square&labelColor=101820)
[![MIT License](https://img.shields.io/badge/license-MIT-9db9ff?style=flat-square&labelColor=101820)](LICENSE)

**한국어** · [English](README.en.md) · [日本語](README.ja.md)

</div>

CCC Wave는 Codex 앱과 CLI에서 쓰는 작업 조율 도구입니다. 대화 중인 Codex가 계획을 세우고 Claude가 검토합니다. 독립적인 작업은 병렬로 진행하고, 한쪽이 끝나는 대로 다른 플랫폼의 에이전트가 검수를 시작합니다. **Live Flow**에서 누가 무엇을 하고 있는지 실시간으로 확인할 수 있습니다.

> [!WARNING]
> **Codex와 Claude 양쪽의 구독 및 모델 이용 권한이 필요합니다.** Codex CLI와 Claude Code에 각각 로그인하세요. 이 버전은 GPT-6.1 Sol과 Claude Opus 5.5를 사용합니다.
>
> 계획 검토, 병렬 작업, 수정과 재검수마다 모델을 호출하므로 한도를 더 빨리 소진할 수 있습니다. 추가 사용량에 과금되는 요금제라면 비용이 늘어날 수 있습니다. 작업 자료가 OpenAI와 Anthropic에 전달될 수 있으니 양쪽에 공유해도 되는 자료만 사용하세요.

<!-- Demo video -->

## 어떤 스킬을 쓰면 되나요?

아래 예시는 **Codex 대화창**에 한 줄씩 입력하세요. 처음에는 `$csetup`으로 프로젝트를 연결합니다. 한 번에 맡기려면 `$ccc`를, 계획을 먼저 확인하려면 `$cready`를 쓰고 같은 대화에서 `$cgo`로 이어가세요.

| 스킬 | 용도 | 요청 예시 |
| --- | --- | --- |
| `$csetup` | 프로젝트 도구 점검 및 상황판 연결 | `$csetup 필요한 개발 도구를 확인하고 설치 전에 물어봐 줘.` |
| `$ccc` | 계획부터 작업과 검수까지 진행하거나 자료 조사 | `$ccc 장바구니가 비었을 때 결제 버튼이 활성화되는 문제의 수정안을 만들고 검수해 줘.` |
| `$cready` · `$crdy` | 작업 분담과 검수 순서만 계획하고 Claude 검토 받기 | `$cready 결제 오류 수정과 회귀 테스트를 나눠서 계획만 세워 줘.` |
| `$cgo` | 검토를 통과한 계획 실행 | `$cgo 방금 검토한 계획을 실행하고 테스트 결과를 알려 줘.` |
| `$cclose` | 현재 대화를 상황판에서 분리하되 작업은 계속 진행 | `$cclose 이 대화만 상황판에서 분리해 줘.` |

## 설치와 업데이트

**Apple Silicon Mac · macOS 15 이상 · 시스템 Python 3.9 이상**에서 사용할 수 있습니다. 실행 중인 작업을 마친 뒤 터미널에서 아래 명령을 실행하세요. 처음 설치할 때와 업데이트할 때 명령은 같습니다.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
~/.local/ccc-wave/bin/ccc-wave doctor
```

[설치 스크립트](install.sh)가 배포 파일의 SHA-256과 버전을 확인한 뒤 스킬을 등록합니다. 컴파일이나 관리자 권한은 필요 없습니다. `doctor`는 CLI 설치 상태와 버전을 확인합니다. 로그인과 모델 사용 권한은 실제 요청에서 확인됩니다.

Codex 앱이나 CLI를 완전히 종료했다가 다시 열고 신뢰하는 프로젝트에서 **CCC Wave**를 선택하세요.

```text
$csetup 이 프로젝트의 도구와 모델 배정을 확인하고 상황판 링크를 알려 줘.
```

## 첫 요청에서 확인할 것

**코드 작업** · 0.0.9 미리보기에서는 서로 겹치지 않는 기존 파일에 최대 두 개의 변경안을 만듭니다. 교차 검수 후 임시 복사본에서 테스트하고 통합 결과를 다시 검수합니다. 새 파일 생성과 원본 자동 반영은 지원하지 않습니다. 임시 복사본에서도 프로젝트 코드가 실행되므로 신뢰하는 프로젝트에서만 테스트하세요.

**자료 조사** · Codex가 확보한 근거를 작업자들이 나눠 분석합니다. 일반 조사는 Codex가 검토하고, 비교 조사에서는 의견이 갈리거나 중요한 주장을 다른 플랫폼에서 확인합니다. 모든 주장의 검수를 요청할 수도 있습니다. 새 출처를 찾으려면 대화 환경에서 웹 검색이 가능해야 합니다.

```text
$ccc 두 물체 탐지 모델의 메모리 요구량을 공식 문서로 비교해 줘. 측정 조건이 다르면 따로 표시해 줘.
```

**상황판** · `~/.local/ccc-wave/bin/ccc-wave dashboard`로 개인 링크를 다시 확인할 수 있습니다. 블록을 누르면 담당 모델과 검수자, 경과 시간이 보입니다. **Clear**는 최종 확인 완료, **Anchor**는 확인 보류입니다. 원본 반영 여부는 별도로 확인하세요. 링크로 계정명을 볼 수 있으니 공유하지 마세요.

<details>
<summary>진단 기록과 삭제</summary>

진단 기록은 기본으로 꺼져 있고 자동 전송되지 않습니다. `~/.local/ccc-wave/bin/ccc-wave setup --logging on`으로 켜고, `~/.local/ccc-wave/bin/ccc-wave logs path`로 위치를 확인하거나 `~/.local/ccc-wave/bin/ccc-wave logs off`로 기록을 중지할 수 있습니다. 공유 전에 코드와 개인정보가 포함됐는지 확인하세요.

삭제하려면 `~/.local/ccc-wave/bin/ccc-wave uninstall`을 실행한 뒤 해당 실행 파일을 삭제하세요. 프로젝트 이력과 상황판 키, 진단 기록은 남습니다.

</details>

[프로젝트 설정과 문제 해결](README.ko.md) · [에이전트 작업 흐름](wave/portable.md) · [실행기 소스](src) · [외부 소프트웨어 고지](THIRD_PARTY.txt)
