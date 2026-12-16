<p align="center">
  <img src="docs/assets/ccc-banner.png" alt="CCC" width="560">
</p>

<h1 align="center">CCC</h1>

<p align="center"><strong>Codex와 Claude Code를 연결해 작업을 나누고 서로 검수합니다.</strong></p>

<p align="center">
  <a href="https://github.com/HoRi0506/ccc-wave/releases"><img src="docs/assets/badges/release.svg" alt="GitHub releases"></a>
  <a href="LICENSE"><img src="docs/assets/badges/license.svg" alt="MIT license"></a>
  <a href="docs/guide.ko.md"><img src="docs/assets/badges/docs.svg" alt="Guide"></a>
</p>

<div align="center">

**한국어** · [English](docs/README.en.md) · [日本語](docs/README.ja.md)

</div>

> [!WARNING]
> Codex CLI와 Claude Code 모두 구독과 로그인이 필요합니다. 병렬 작업과 교차 검수로 사용 한도가 더 빨리 소진되거나 요금제에 따라 추가 비용이 발생할 수 있습니다.

<p align="center">
  <a href="docs/assets/ccc-demo.mp4"><img src="docs/assets/ccc-demo.gif" alt="프로젝트 선택부터 병렬 작업과 교차 검수 완료까지" width="960"></a>
  <br>
  <sub>이 영상은 AI로 제작된 영상으로 실사용과는 다를 수 있습니다.</sub>
</p>

## 스킬

| 스킬 | 용도 |
| --- | --- |
| `$csetup` | 프로젝트 도구 확인 및 상황판 연결 |
| `$ccc` | 계획부터 실행·교차 검수까지 한 번에 진행하거나 자료 조사 |
| `$cready` · `$crdy` | 실행 전에 작업 계획만 세우고 Claude 검토 받기 |
| `$cgo` | 같은 대화에서 검토를 통과한 계획 실행 |
| `$cclose` | 진행 중인 작업은 유지하고 상황판 연결만 해제 |

## 설치 및 업데이트

**macOS** · Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

**Linux** · 0.0.13 배포 후 사용 · Ubuntu 24.04 ARM64 / x86-64 · 시스템 Python 3.10+ · 일반 개발과 조사 전용. macOS 전용 격리 작업대는 지원하지 않습니다.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

Codex 앱이나 CLI를 다시 열고 신뢰하는 프로젝트의 대화창에서 시작하세요.

```text
$csetup
$ccc 빈 장바구니에서도 결제 버튼이 활성화되는 문제의 수정안을 만들고 검수해 줘.
```

## 작업자 모델 설정

`~/Library/Application Support/CCC/worker-policy.json`에서 작업자 배정을 바꿀 수 있습니다. 파일이 없으면 Codex에서 `$ccc 현재 작업자 기본 설정으로 worker-policy.json을 만들고 설정을 확인해 줘`라고 요청하세요.

- **작업 배정** · 작은 작업도 Codex에 맡기려면 `"small": "claude"`를 `"small": "codex"`로 바꾸세요. 큰 작업은 `large`로 지정합니다.
- **추론 강도** · `codex.effort`와 `claude.effort`는 각각 `high / medium`(기본) 또는 `xhigh / high` 조합을 사용하세요. 현재 `model` ID는 고정입니다.

> [!WARNING]
> 기본 설정과 다르게 변경하면 오류가 발생할 수 있습니다. 저장 후 `$ccc 작업자 설정을 확인해 줘`로 검증하고 새 계획을 시작하세요.

---

CCC는 독립 프로젝트입니다. OpenAI나 Anthropic과 제휴 관계가 없으며 두 회사의 공식 지원을 받지 않습니다.
