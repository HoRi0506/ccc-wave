![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave · 0.0.6 미리보기

[English](README.md) · [릴리스](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.6)

Codex가 작업을 나누고 Claude가 계획을 검토합니다. 각 작업이 끝나면 다른 플랫폼의 검수자가 결과를 확인합니다. 통합 검사 후 Codex가 결과를 정리합니다.

## 미리보기 설치와 업데이트

Apple Silicon Mac, macOS 15 이상, 시스템 Python 3.9 이상이 필요합니다. 작업을 마친 후 첫 설치와 업데이트에 같은 명령을 실행하세요. [설치 스크립트](https://github.com/HoRi0506/ccc-wave/blob/main/install.sh)는 약 3.3 MB의 배포 파일을 내려받아 SHA-256과 버전을 검사하고 자동으로 설정합니다. 설치 시 컴파일이나 관리자 권한이 필요하지 않습니다.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

Codex 앱 또는 CLI를 완전히 다시 열고 **CCC Wave**를 선택하세요. 이전 설치본은 그대로 둡니다. 전환 중에는 `ccc-wave uninstall`을 실행하지 마세요. 진단 기록은 기본으로 꺼져 있으며 업데이트 시 기존 설정을 유지합니다.

터미널에서는 아래 경로로 새 버전을 직접 확인합니다. 평소 `ccc-wave`로 실행하려면 `export PATH="$HOME/.local/ccc-wave/bin:$PATH"`를 셸 설정에 한 번 추가하세요. 설치 프로그램은 셸 설정을 수정하지 않습니다.

```sh
~/.local/ccc-wave/bin/ccc-wave doctor
```

시스템 Python이 실행되지 않으면 시스템 설정 → 일반 → 소프트웨어 업데이트에서 개발 도구를 확인하세요. Rust 프로젝트 통합 검사에는 Cargo와 Clippy가 필요합니다.

## 하나의 상황판에서 여러 대화 보기

각 Codex 대화에서 `$csetup`을 실행하세요. 흐름도 위에서 대화를 선택하면 해당 대화의 요청 기록을 볼 수 있습니다. Waiting은 설정을 마치고 아직 표시할 요청이 없는 상태입니다. 대화별로 사용할 하위 폴더를 지정하고 코드 작업 계획은 선택한 폴더별로 작성하세요.

업데이트 후 Codex를 다시 여세요. 이전 상황판 서버가 실행 중이면 다음 서버 시작 때 새 화면이 적용됩니다. 이전 화면이 계속 보이면 진행 중인 작업을 마친 뒤 Mac을 재시동하고 각 대화에서 `$csetup`을 다시 실행하세요.

## 프로젝트 도구 점검

Codex에서 신뢰하는 프로젝트를 열고 `$csetup 이 프로젝트에 필요한 개발 도구를 확인하고, 설치 전에 물어봐 줘.`라고 요청하세요. 언어와 빌드 파일로 후보를 찾습니다. 명령과 설치 위치를 확인하고 필요한 항목만 선택하거나 모두 건너뛸 수 있습니다. 예를 들어 Python에서 Pyright만 선택하면 pytest와 Ruff는 설치하지 않습니다.

셸에서 `ccc-wave csetup`은 현재 폴더를 점검만 합니다. `ccc-wave csetup verify-tools "$PWD"`는 임시 예제에서 LSP 심볼 응답과 개발 도구 실행을 확인합니다. 설치 동의는 대화에서 받고, 계획 해시는 선택과 명령이 그대로인지 확인합니다. npm 도구와 Python 도구는 사용자 전용 폴더를 사용합니다. 공유 도구는 의존성도 설치할 수 있으며 설치 관리자가 없으면 수동 설정을 안내합니다. 프로젝트의 라이브러리 전체를 설치하지 않습니다.

Live Flow에서 Main Orchestrator 아래의 요청을 선택할 수 있습니다. 자동 추적은 진행 중인 요청이 끝나면 다음 활성 요청으로 이동합니다. Codex는 청록, Claude는 코랄, 메인은 파랑, 자체 검사는 은백색으로 표시합니다. 실행 중인 상황판은 다음 서버 시작 때 새 화면이 적용됩니다.

상황판을 열면 현재 CLI의 구독 등급과 가려진 계정명을 조회합니다. Show를 누르면 15초 동안 전체 계정명이 보입니다. 계정 정보는 최대 5분 동안 메모리에 유지되며 작업 기록에는 넣지 않습니다. 개인 상황판 링크를 가진 사람은 계정명을 볼 수 있으니 공유하지 마세요.

## 0.0.6에서 할 수 있는 일

```text
$csetup 현재 프로젝트의 언어와 사용 가능한 언어 서버를 확인해줘.
$ccc Python 함수 한 곳의 경계값 처리를 수정 제안하고 반대 플랫폼에서 검수해줘. 원본은 유지해줘.
$ccc 물체 탐지 모델 두 가지의 구동 조건을 공식 자료로 조사해줘. 조건이 다른 수치는 순위를 매기지 마.
```

- 탐색은 Python, C, C++, Java, JavaScript, TypeScript, Rust, Go를 구분합니다. 신뢰하는 프로젝트에서만 언어 서버를 사용하세요. 설치된 pyright-langserver, clangd, jdtls, typescript-language-server, rust-analyzer, gopls를 필요할 때 실행합니다. 서버가 없거나 결과가 없으면 일반 텍스트 검색으로 표시합니다. 설치 스크립트는 언어 서버를 설치하지 않습니다.
- Java는 서버에 맞는 JDK를 선택하세요. JDT LS 1.64.0은 JDK 25에서 정의 조회를 확인했습니다. JDK 21에서는 서버가 시작되지 않았습니다. JDK 25가 설치된 Mac에서는 `export JAVA_HOME="$(/usr/libexec/java_home -F -v 25)"`와 `export PATH="$JAVA_HOME/bin:$PATH"`를 적용한 환경에서 실행하세요. Codex 앱에서도 같은 환경이 보이는지 확인하세요.
- JavaScript와 TypeScript 정의 조회는 typescript-language-server 6.1.0과 TypeScript 6.0.3 조합으로 확인했습니다. 시험한 TypeScript 7.0.2 패키지에는 tsserver.js가 없어 텍스트 검색으로 전환됐습니다.
- 다중 언어 개발은 작업자 최대 2명이 서로 겹치지 않는 기존 파일의 변경안을 만듭니다. 반대 플랫폼 검수 후 신뢰한 코드만 임시 복사본에서 테스트할 수 있습니다. 테스트가 통과하면 통합본도 검수합니다. 테스트가 없거나 도구가 누락되면 완료로 보지 않습니다. 자동 반영과 새 파일 생성은 이 경로에서 지원하지 않습니다. 복사본은 보안 격리 환경이 아닙니다.
- 조사에서는 대화 중인 GPT가 웹 또는 사용자 자료로 확인한 공개 출처를 제공합니다. 작업자는 제공된 근거에서 주장을 추출합니다. 일반 조사는 메인이 검토하며 비교는 충돌·중요 항목을, 전체 검수는 모든 주장을 반대 플랫폼에서 확인합니다. 결과에 불확실성과 비교 조건을 남깁니다. 웹 접근은 호스트 기능에 따라 달라집니다.
- 새 경로는 고정 모델 구성을 사용합니다. 프로젝트별 모델 설정과 자동 대체는 지원하지 않습니다. 계획과 결과는 비공개 실행 폴더에 저장되며 코드나 발췌문이 포함될 수 있습니다. 공유 전 내용을 확인하세요.

```sh
~/.local/ccc-wave/bin/ccc-wave wave scan "$PWD"
~/.local/ccc-wave/bin/ccc-wave wave query "$PWD" src/example.py definition 3 5
```

두 번째 명령은 실제 상대 파일명과 1부터 시작하는 줄·UTF-16 열로 바꾸세요.

### 모델 연결

Codex와 Claude에 각각 로그인하세요. `ccc-wave doctor`는 두 CLI의 설치 방식과 버전을 확인합니다. 계정이나 모델 권한은 실제 작업에서 따로 확인합니다. 지원되는 설치는 공식 standalone, Apple Silicon 패키지 관리자 설치본과 Codex의 표준 전역 npm 패키지입니다. 필요하면 실행 환경에서 `CCC_CODEX_BIN`, `CCC_CLAUDE_BIN`에 지원되는 실행 파일 절대 경로를 지정하세요. 경로 지정이 없으면 PATH, 표준 설치 경로와 사용자 설치 위치를 확인합니다. 프로젝트 내부의 임의 실행기는 거부합니다.

내부 준비 스킬의 이전 관리 링크만 정리합니다. 다른 설치본의 스킬은 보존합니다. 현재 모델은 GPT-6.1 Sol과 Claude Opus 5.5입니다.

## Codex에서 사용

앱이나 CLI를 다시 열고 프로젝트에서 아래 요청을 한 줄씩 보내세요.

```text
$csetup 이 프로젝트 설정과 모델 배정을 확인해줘.
$ccc 경계값 테스트를 제안하고 교차 검수해줘. 원본에는 반영하지 마.
```

계획만 검토하려면 `$cready` 또는 `$crdy`를 쓰고, 통과한 계획을 실행할 때 `$cgo`를 쓰세요. `ccc-wave dashboard`로 개인 상황판 주소를 확인할 수 있습니다. 주소와 키는 공유하지 마세요.

## 개인정보와 삭제

설치 시 모델을 호출하지 않습니다. 실제 작업에서는 프로젝트 자료가 OpenAI와 Anthropic에 전달되고 구독 사용량이 차감될 수 있습니다. 진단 기록은 자동 전송되지 않습니다. `ccc-wave logs path`로 위치를 확인하고 내용을 검토한 뒤 공유하세요. `ccc-wave logs off`는 이후 기록을 끕니다.

삭제할 때는 `~/.local/ccc-wave/bin/ccc-wave uninstall`을 실행한 뒤 해당 실행 파일을 삭제하세요. 진단 기록과 프로젝트 이력, 상황판 키는 남습니다.
