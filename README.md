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

**한국어** · [English](docs/README.en.md) · [日本語](docs/README.ja.md) · [변경 기록](docs/releases/README.md)

</div>

> [!WARNING]
> Codex CLI와 Claude Code 모두 구독과 로그인이 필요합니다. 병렬 작업과 교차 검수로 사용 한도가 더 빨리 소진되거나 요금제에 따라 추가 비용이 발생할 수 있습니다.

<p align="center">
  <a href="docs/assets/ccc-demo.mp4"><img src="docs/assets/ccc-demo.gif" alt="프로젝트 선택부터 병렬 작업과 교차 검수 완료까지" width="960"></a>
  <br>
  <sub>이 영상은 AI로 제작된 영상으로 실사용과는 다를 수 있습니다.</sub>
</p>

## 설치 및 업데이트

**macOS 15 이상 · Apple Silicon · Python 3.9 이상**

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

**Ubuntu 22.04 / 24.04 · ARM64 / x86-64 · 시스템 Python 3.10 이상**

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

격리된 Python 테스트는 macOS와 Ubuntu 22.04 / 24.04에서 지원합니다. [Linux 준비 사항](docs/guide.ko.md#linux-python-tests)

## 처음 사용하기

Codex 앱이나 CLI를 다시 열고 **작업할 프로젝트 폴더**에서 아래 요청을 순서대로 보내세요.

```text
$csetup 셋업해줘
```
<sub>프로젝트 디렉터리에서 실행하세요. 홈이나 상위 폴더에서 실행하면 불필요한 파일까지 조사해 사용량과 비용이 크게 늘 수 있습니다.</sub>

```text
$ccc 기존 온도 변환 함수에서 영하의 온도가 잘못 변환되는 문제를 고치고 테스트해 줘.
```
<sub>예시입니다. 설정이 끝나고 상황판이 연결되면 원하는 작업으로 바꿔 요청하세요.</sub>

## 스킬

| 스킬 | 용도 |
| --- | --- |
| `$csetup` | 프로젝트 도구 확인 및 상황판 연결 |
| `$ccc` | 계획부터 실행·교차 검수까지 한 번에 진행하거나 자료 조사 |
| `$cready` · `$crdy` | 실행 전에 작업 계획만 세우고 Claude 검토 받기 |
| `$cgo` | 같은 대화에서 검토를 통과한 계획 실행 |
| `$cclose` | 진행 중인 작업은 유지하고 상황판 연결만 해제 |

## 작업자 설정 확인·변경

기본값으로 바로 사용할 수 있습니다. 내 PC의 설정을 보려면 Codex에 요청하세요.

```text
$ccc 작업자 설정 파일 위치와 현재 작업자별 모델·추론 강도를 보여 줘. 설정은 변경하지 마.
```

<details>
<summary>터미널에서 확인하거나 설정 변경하기</summary>

```sh
"$HOME/.local/ccc-wave/bin/ccc-wave" wave policy
```

`path`에서 파일 위치를, `effective`에서 적용값을 확인하세요. 파일이 없으면 `defaults`가 적용됩니다.

Codex는 기본적으로 `gpt-6.1-sol`을 사용합니다. 모델을 지정하지 않았고 최근 로컬 목록에 적합한 6.1이 없으면 새 계획에서 `gpt-6.2-sol`도 선택할 수 있습니다. `codex.model`을 직접 지정하면 자동 전환하지 않습니다. 추론 강도는 Codex / Claude 순서로 `high / medium`(기본) 또는 `xhigh / high`를 지원합니다.

**변경 예시**

```text
$ccc 작은 작업을 기본적으로 Codex에 맡기도록 설정하고 적용값을 확인해 줘. 다른 설정은 유지해 줘.
```

> [!CAUTION]
> 기본값을 변경하면 오류가 발생할 수 있습니다. 새 계획을 시작하기 전에 적용값을 확인하세요.

</details>

---

CCC는 독립 프로젝트입니다. OpenAI나 Anthropic과 제휴 관계가 없으며 두 회사의 공식 지원을 받지 않습니다.
