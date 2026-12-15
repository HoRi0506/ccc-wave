![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave · 0.0.2 미리보기

[English](README.md) · [릴리스](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.2)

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
