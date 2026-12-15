![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave · 0.0.1 미리보기

[English](README.md) · [릴리스](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.1)

Codex가 작업을 나누고 Claude가 계획을 검토합니다. 각 작업이 끝나면 다른 플랫폼의 검수자가 결과를 확인합니다. 통합 검사 후 Codex가 결과를 정리합니다.

## 첫 설치

### 가벼운 Homebrew 설치 · Apple Silicon, macOS 15 이상

3.3MB 파일에 실행 도구와 런타임이 들어 있습니다. 전체 저장소를 복제하거나 Rust와 LLVM을 새로 빌드할 필요가 없습니다. 기존 탭을 등록한 상태에서도 사용할 수 있습니다. 자동 업데이트는 이 설치 명령에서만 생략합니다. 실행에는 시스템 Python 3.9 이상, Rust 프로젝트 검사에는 Cargo와 Clippy가 필요합니다.

```sh
(
  set -eu
  cd "$(mktemp -d)"
  file=ccc-wave-0.0.1.arm64_sequoia.bottle.tar.gz
  curl -fLsS "https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-0.0.1/$file" -o "$file"
  echo "19eb0f843b8e9de29d5aa66babc12c51ae4789c13c7267978c23b11985d27b98  $file" | shasum -a 256 -c -
  HOMEBREW_NO_AUTO_UPDATE=1 brew install "./$file"
)
```

설치에 성공하면 `ccc-wave setup`과 `ccc-wave doctor`를 실행하세요. 진단 기록은 기본으로 꺼져 있습니다. 시험 중 기록을 켜려면 `ccc-wave setup --logging on`을 사용하세요. 이 방식은 지정한 버전을 설치합니다. 다음 버전의 파일과 해시는 릴리스 안내에서 확인하세요.

### Cargo 소스 설치

소스 설치는 Apple Silicon Mac과 macOS 13 이상, 최신 Command Line Tools, 시스템 Python 3.9 이상, Rust 1.90 이상과 Cargo, Clippy가 필요합니다. 먼저 외부 의존성이 없고 Cargo.lock이 있는 작은 Rust 라이브러리의 복사본으로 시험하세요.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --tag wave-cli-0.0.1 --locked ccc-wave
ccc-wave setup --logging on
ccc-wave doctor
```

진단 기록은 기본으로 꺼져 있습니다. 위 명령은 시험용으로 기록을 켭니다. 기록이 필요 없으면 `ccc-wave setup`만 실행하세요.

### Homebrew로 설치하기

Cargo와 Homebrew 중 한 가지를 선택하세요. 아래 탭 명령은 바이너리 설치식이 main에 반영된 뒤 사용하세요. 현재는 위의 직접 다운로드를 권장합니다.

```sh
brew tap HoRi0506/ccc-wave https://github.com/HoRi0506/ccc-wave.git
brew install --formula --force-bottle HoRi0506/ccc-wave/ccc-wave
ccc-wave setup --logging on
ccc-wave doctor
```

기존 탭으로 설치했다면 작업을 마치고 `brew uninstall --formula HoRi0506/tap/ccc-wave`와 `brew untap HoRi0506/tap`을 순서대로 실행한 후 위 명령을 사용하세요. 전환 중에는 `ccc-wave uninstall`을 실행할 필요가 없습니다. 이후 업데이트는 `brew update`, `brew upgrade HoRi0506/ccc-wave/ccc-wave`, `ccc-wave setup` 순서로 진행하세요.

### 모델 연결

두 CLI에 각각 로그인한 뒤 PATH 맨 앞에 `~/.local/bin`을 두세요. 이곳의 codex와 claude가 각각 `~/.codex/packages/standalone/releases`와 `~/.local/share/claude/versions` 아래의 공식 설치본을 가리켜야 합니다. doctor는 경로를 확인합니다. 실제 작업에는 GPT-6.1 Sol과 Claude Opus 5.5 사용 권한이 필요합니다.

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
