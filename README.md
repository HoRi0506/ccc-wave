<div align="center">

![CCC](docs/assets/ccc-banner.png)

# CCC

**Codex에서 한 번 요청하면, Codex와 Claude가 작업을 나누고 서로의 변경안을 검수합니다.**

![OpenAI Codex](https://img.shields.io/badge/OpenAI-Codex-48d8be?style=flat-square&labelColor=101820)
![Anthropic Claude Code](https://img.shields.io/badge/Anthropic-Claude_Code-ed997a?style=flat-square&labelColor=101820)
[![MIT License](https://img.shields.io/badge/license-MIT-9db9ff?style=flat-square&labelColor=101820)](LICENSE)

**한국어** · [English](README.en.md) · [日本語](README.ja.md)

</div>

> [!WARNING]
> Codex CLI와 Claude Code 모두 구독과 로그인이 필요합니다. 병렬 작업과 교차 검수로 사용 한도가 더 빨리 소진되거나 요금제에 따라 추가 비용이 발생할 수 있습니다.

<!-- Demo video -->

## 스킬

| 스킬 | 용도 |
| --- | --- |
| `$csetup` | 프로젝트 도구 확인 및 상황판 연결 |
| `$ccc` | 계획부터 실행·교차 검수까지 한 번에 진행하거나 자료 조사 |
| `$cready` · `$crdy` | 실행 전에 작업 계획만 세우고 Claude 검토 받기 |
| `$cgo` | 같은 대화에서 검토를 통과한 계획 실행 |
| `$cclose` | 진행 중인 작업은 유지하고 상황판 연결만 해제 |

## 설치 및 업데이트

Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

Codex 앱이나 CLI를 다시 열고 신뢰하는 프로젝트의 대화창에서 시작하세요.

```text
$csetup
$ccc 빈 장바구니에서도 결제 버튼이 활성화되는 문제의 수정안을 만들고 검수해 줘.
```

[사용 가이드](README.ko.md) · [Releases](https://github.com/HoRi0506/ccc-wave/releases) · [License](LICENSE)
