![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave · 0.0.2 미리보기

[English](README.md) · [릴리스](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.2)

Codex가 작업을 나누고 Claude가 계획을 검토합니다. 각 작업이 끝나면 다른 플랫폼의 검수자가 결과를 확인합니다. 통합 검사 후 Codex가 결과를 정리합니다.

## 첫 설치

### Homebrew

Apple Silicon과 macOS 15 이상에서는 미리 빌드한 패키지를 사용합니다. 아래 저장소 등록은 처음 한 번만 필요합니다.

```sh
brew tap HoRi0506/ccc-wave https://github.com/HoRi0506/ccc-wave.git
brew install --formula HoRi0506/ccc-wave/ccc-wave
ccc-wave setup
```

### 업데이트

진행 중인 작업을 마친 뒤 실행하세요. 기존 설정과 진단 기록 선택은 유지됩니다.

```sh
brew upgrade ccc-wave
ccc-wave setup
```

Codex 앱이나 CLI를 완전히 다시 열고 **CCC Wave**를 선택하세요. 저장소 등록 없이 파일로 설치했다면 위의 저장소 등록을 한 번 실행하세요. 새 버전이 보이지 않으면 `brew update` 후 다시 시도하세요. `ccc-wave --version`과 `ccc-wave doctor`로 확인할 수 있습니다.

Homebrew는 저장소에서 제공하는 최신 패키지를 선택합니다. Codex와 Claude의 특정 패치 버전은 요구하지 않습니다. 진단 성공은 모든 버전의 기능 호환성을 보장하지 않습니다. 실행 중 CLI가 교체되면 새 계획으로 다시 확인하세요.

### Cargo 소스 설치

소스 설치는 Apple Silicon Mac과 macOS 13 이상, 최신 Command Line Tools, 시스템 Python 3.9 이상, Rust 1.90 이상과 Cargo, Clippy가 필요합니다. 먼저 외부 의존성이 없고 Cargo.lock이 있는 작은 Rust 라이브러리의 복사본으로 시험하세요.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --tag wave-cli-0.0.2 --locked ccc-wave
ccc-wave setup --logging on
ccc-wave doctor
```

진단 기록은 기본으로 꺼져 있습니다. 위 명령은 시험용으로 기록을 켭니다. 기록이 필요 없으면 `ccc-wave setup`만 실행하세요.

### 모델 연결

Codex와 Claude에 각각 로그인하세요. `ccc-wave doctor`는 두 CLI의 설치 방식과 버전을 확인합니다. 계정이나 모델 권한은 실제 작업에서 따로 확인합니다. 지원되는 설치는 공식 standalone, Apple Silicon Homebrew와 Codex의 표준 전역 npm 패키지입니다. 필요하면 실행 환경에서 `CCC_CODEX_BIN`, `CCC_CLAUDE_BIN`에 지원되는 실행 파일 절대 경로를 지정하세요. 경로 지정이 없으면 PATH, 기본 Homebrew 경로와 사용자 설치 위치를 확인합니다. 프로젝트 내부의 임의 실행기는 거부합니다.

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

삭제할 때는 `ccc-wave uninstall` 후 설치 방식에 따라 `cargo uninstall ccc-wave` 또는 `brew uninstall --formula ccc-wave`를 실행하세요. 진단 기록과 프로젝트 이력, 상황판 키는 남습니다.
