![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave · 0.0.2 미리보기

[English](README.md) · [릴리스](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.2)

Codex가 작업을 나누고 Claude가 계획을 검토합니다. 각 작업이 끝나면 다른 플랫폼의 검수자가 결과를 확인합니다. 통합 검사 후 Codex가 결과를 정리합니다.

## Cargo 설치와 업데이트

Apple Silicon Mac, macOS 13 이상, Rust 1.90 이상과 Cargo, 작동하는 macOS Command Line Tools, 시스템 Python 3.9 이상이 필요합니다. Rust 프로젝트 통합 검사에는 Clippy도 필요합니다. 개발 도구 오류가 나면 시스템 설정 → 일반 → 소프트웨어 업데이트에서 먼저 업데이트하세요.

첫 설치와 업데이트에 같은 명령을 사용합니다. 실행 중인 작업을 먼저 마치세요. Cargo는 GitHub 기본 브랜치에서 실행기를 빌드합니다. 엔진은 미리 빌드되어 있습니다.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --locked
ccc-wave setup
```

기존 설치본이 있다면 먼저 `command -v ccc-wave`로 실행 경로를 확인하세요. 기본 Cargo 설치 위치는 `$HOME/.cargo/bin`입니다. 이전 버전이 먼저 실행되면 `export PATH="$HOME/.cargo/bin:$PATH"`를 실행하고 셸 설정에도 반영한 뒤 setup을 다시 실행하세요. 전환 중에는 `ccc-wave uninstall`을 실행하지 마세요.

`ccc-wave --version`과 `ccc-wave doctor`로 확인한 후 Codex 앱 또는 CLI를 완전히 다시 열고 **CCC Wave**를 선택하세요. 진단 기록은 기본으로 꺼져 있으며 업데이트 시 기존 설정을 유지합니다. 켜려면 `ccc-wave logs on`을 실행하세요.

### 모델 연결

Codex와 Claude에 각각 로그인하세요. `ccc-wave doctor`는 두 CLI의 설치 방식과 버전을 확인합니다. 계정이나 모델 권한은 실제 작업에서 따로 확인합니다. 지원되는 설치는 공식 standalone, Apple Silicon 패키지 관리자 설치본와 Codex의 표준 전역 npm 패키지입니다. 필요하면 실행 환경에서 `CCC_CODEX_BIN`, `CCC_CLAUDE_BIN`에 지원되는 실행 파일 절대 경로를 지정하세요. 경로 지정이 없으면 PATH, 표준 설치 경로와 사용자 설치 위치를 확인합니다. 프로젝트 내부의 임의 실행기는 거부합니다.

업데이트 뒤 `ccc-wave setup`을 실행하고 Codex를 완전히 다시 시작하세요. 스킬 목록에서 **CCC Wave**를 선택합니다. 내부 준비 스킬의 이전 관리 링크만 정리합니다. 다른 설치본의 스킬은 보존합니다. 현재 모델은 GPT-6.1 Sol과 Claude Opus 5.5입니다.

## Codex에서 사용

앱이나 CLI를 다시 열고 프로젝트에서 아래 요청을 한 줄씩 보내세요.

```text
$csetup 이 프로젝트 설정과 모델 배정을 확인해줘.
$ccc 경계값 테스트를 제안하고 교차 검수해줘. 원본에는 반영하지 마.
```

계획만 검토하려면 `$cready` 또는 `$crdy`를 쓰고, 통과한 계획을 실행할 때 `$cgo`를 쓰세요. `ccc-wave dashboard`로 개인 상황판 주소를 확인할 수 있습니다. 주소와 키는 공유하지 마세요.

## 개인정보와 삭제

설치 시 모델을 호출하지 않습니다. 실제 작업에서는 프로젝트 자료가 OpenAI와 Anthropic에 전달되고 구독 사용량이 차감될 수 있습니다. 진단 기록은 자동 전송되지 않습니다. `ccc-wave logs path`로 위치를 확인하고 내용을 검토한 뒤 공유하세요. `ccc-wave logs off`는 이후 기록을 끕니다.

삭제할 때는 `ccc-wave uninstall` 후 `cargo uninstall ccc-wave`를 실행하세요. 진단 기록과 프로젝트 이력, 상황판 키는 남습니다.
