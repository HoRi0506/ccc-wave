<p align="center">
  <img src="docs/assets/ccc-banner.png" alt="CCC" width="560">
</p>

<h1 align="center">CCC</h1>

<p align="center"><strong>Codex와 Claude Code를 연결해 작업을 나누고 서로 검수합니다.</strong></p>

<p align="center">
  <a href="https://github.com/HoRi0506/ccc-wave/releases"><img src="docs/assets/badges/release.svg" alt="GitHub releases"></a>
  <a href="LICENSE"><img src="docs/assets/badges/license.svg" alt="MIT license"></a>
  <a href="README.ko.md"><img src="docs/assets/badges/docs.svg" alt="Guide"></a>
</p>

<div align="center">

**한국어** · [English](README.en.md) · [日本語](README.ja.md)

</div>

> [!WARNING]
> Codex CLI와 Claude Code 모두 구독과 로그인이 필요합니다. 병렬 작업과 교차 검수로 사용 한도가 더 빨리 소진되거나 요금제에 따라 추가 비용이 발생할 수 있습니다.

<p align="center">
  <a href="docs/assets/ccc-demo.mp4"><img src="docs/assets/ccc-demo.gif" alt="프로젝트 선택부터 병렬 작업과 교차 검수 완료까지" width="960"></a>
  <br>
  <sub>이 영상은 AI로 제작된 영상으로 실사용과는 다를 수 있습니다.</sub>
  <br>
  <sub>가상 프로젝트로 재구성한 영어 데모 · 31초 · 시간 압축 · <a href="docs/assets/ccc-demo.mp4">MP4</a></sub>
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

Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

Codex 앱이나 CLI를 다시 열고 신뢰하는 프로젝트의 대화창에서 시작하세요.

```text
$csetup
$ccc 빈 장바구니에서도 결제 버튼이 활성화되는 문제의 수정안을 만들고 검수해 줘.
```

---

CCC는 독립 프로젝트입니다. OpenAI나 Anthropic과 제휴 관계가 없으며 두 회사의 공식 지원을 받지 않습니다.
