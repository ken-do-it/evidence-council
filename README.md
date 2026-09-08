# Evidence Council

Codex CLI와 Claude Code가 저장소를 독립 분석하고, 상대 주장을 교차 검토한 뒤 **인용 근거·불일치·미검증을 분리한 보고서**를 만드는 로컬 CLI입니다.

현재 버전: **0.1.0 MVP**. Python 3.11 이상. 웹서비스나 MCP 서버가 아닙니다.

## 빠른 시작

```powershell
uv venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/evidence-council.exe demo
.venv/Scripts/evidence-council.exe doctor
.venv/Scripts/evidence-council.exe review "인증 구현에서 오류와 반례를 찾아줘" --repo C:/projects/my-app
```

일반 Python 환경에서는 `python -m pip install -e ".[dev]"`로 설치한 뒤 `evidence-council` 또는 `python -m evidence_council`을 실행할 수 있습니다. macOS/Linux의 가상환경 실행 경로는 `.venv/bin/evidence-council`입니다.

- `demo`: 가상 인증 함수를 생성하고 사전 작성한 분석으로 전체 흐름을 실행합니다. 로그인·네트워크·모델 사용량이 필요 없습니다. 보고서에 DEMO를 표시합니다.
- `doctor`: CLI 버전과 필요한 옵션을 점검합니다. 로그인 성공이나 모델 접근 권한을 보장하지는 않습니다.
- `review`: 사용자가 별도로 설치하고 로그인한 두 공식 CLI를 실행합니다. Git 저장소가 필요합니다. 모델과 사용량은 각 CLI 계정의 설정·제한을 따릅니다. Codex는 안전을 위해 사용자 구성 파일을 무시하므로 사용자 지정 모델 설정도 적용되지 않습니다.

```powershell
evidence-council review "개인정보 삭제 경로를 검토해줘" --repo . --rounds 1 --timeout 180
evidence-council review "예외 처리를 검토해줘" --output .aireview
```

`--rounds`는 교차 검토 횟수(1 또는 2)입니다. 독립 분석 2회와 합쳐 총 4~6회 모델 호출이 발생합니다. CLI는 순차 실행하지만 첫 분석에는 상대의 답변을 전달하지 않습니다. `--timeout`은 호출당 초 단위 제한이며, 중단·시간 초과 시 해당 프로세스 트리를 종료합니다.

## 결과

기본 저장 위치는 `platformdirs`의 사용자 데이터 디렉터리 아래 `evidence-council/runs/<repository-hash>/<run-id>`입니다. Windows에서는 일반적으로 `%LOCALAPPDATA%/evidence-council/runs/...`입니다. `--output`을 지정하면 그 아래에 고유 실행 폴더를 만듭니다. 기존 결과를 덮어쓰지 않습니다.

| 파일 | 내용 |
|---|---|
| `report.md` | 사람이 읽는 최종 보고서 |
| `report.json` | 주장, 상대 검토, 인용 검사 결과 |
| `run.json` | 실행 상태, 정확한 세션 ID, 종료 이유, 오류 |
| `independent-A/B.json` | 정규화한 독립 분석 |
| `cross-N-A/B.json` | 라운드별 교차 검토 |
| `schema.json` | 두 CLI에 전달한 동일한 JSON Schema |
| `*.raw.json`, `*.stderr.log` | 진단용 CLI 출력 |

모델에는 `Participant A/B`와 주장 ID만 전달합니다. 브랜드 이름을 메타데이터로 넘기지 않지만, 문체나 인용 내용으로 작성자를 추정하는 것까지 방지하는 익명화는 아닙니다.

보고서에는 인용 근거가 확인된 합의, 불일치, 소수 의견·미해결, 미검증 주장을 표시합니다. **파일 인용 일치는 그 위치에 그 문구가 있다는 뜻이며, 결론의 참이나 버그 재현을 보장하지 않습니다.** 모델이 `verified`를 반환해도 자기 평가로만 표시합니다. 명령과 테스트 근거는 실행하지 않고 미확인으로 남깁니다. 서로 다른 표현의 유사 주장을 임의로 하나로 합치지 않습니다.

한 CLI가 실패하면 가능한 분석을 보존하고 `partial` 보고서를 만듭니다. 둘 다 실패하면 `failed`입니다. 종료 코드는 성공 0, 실패 1, 부분 성공 2, 취소 130입니다. 실패한 실행은 자동 재시도하지 않습니다. 다시 실행하면 별도의 실행 폴더와 세션으로 시작합니다.

## 실행 경계와 데이터

- Codex: 명시적인 `read-only` 샌드박스, 승인 `never`, 사용자 구성·실행 규칙 무시. Claude: `Read,Grep,Glob`만 제공하고 `dontAsk`, safe mode, 외부 MCP 비활성화 적용.
- 세션은 실행별 정확한 ID로만 재개합니다. `--last`와 `--continue`는 사용하지 않습니다.
- 명령은 인자 배열과 `shell=False`로 실행하고 프롬프트는 표준 입력으로 전달합니다. Windows의 npm 래퍼는 직접 실행 가능한 바이너리나 Node 진입점으로 해석합니다.
- 이 프로그램이 인증 파일을 읽거나 복사하지는 않습니다. 공식 CLI가 각자의 인증을 사용하며, 질문과 읽은 코드가 해당 공급자에게 전송될 수 있습니다. 로컬 실행이 오프라인 모델 실행을 뜻하지는 않습니다.
- 보고서와 원시 출력에는 코드·경로 등 민감한 내용이 포함될 수 있습니다. 보존 기간은 자동 제한하지 않습니다. 삭제하려면 표시된 실행 폴더를 직접 삭제하세요. 공식 CLI가 별도로 보관하는 세션은 각 CLI에서 관리해야 합니다.
- 신뢰하는 저장소에서 실행하세요. 도구·샌드박스 제한은 호스트 전체에 대한 보안 격리나 외부 프로세스에 의한 파일 변경 방지를 보장하지 않습니다. 분석 중 저장소가 바뀌면 보고서의 인용 검사는 최종 검사 시점의 파일을 기준으로 합니다.

## 개발 및 설계

```powershell
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/python.exe -m pytest
.venv/Scripts/ruff.exe check src tests
.venv/Scripts/python.exe -m build --no-isolation
```

상세 MVP 범위와 후속 계획은 [docs/MVP.md](docs/MVP.md), 검증 기록은 [docs/VALIDATION.md](docs/VALIDATION.md)를 참고하세요.

자동 수정, 테스트 실행, 커밋·PR, 원격 배포, MCP 서버, 웹 UI, 제3의 심판 모델은 MVP에서 제외했습니다. 원본 대화의 최종 합의를 기준으로 자체 작성했으며 다른 council 프로젝트 소스는 복사하지 않았습니다.

공식 CLI 참고: [Codex 비대화형 실행](https://developers.openai.com/codex/non-interactive-mode), [Claude Code CLI](https://code.claude.com/docs/en/cli-reference).
