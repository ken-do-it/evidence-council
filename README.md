# Evidence Council

[이기진 · Kijin Lee](https://github.com/ken-do-it) · [이력서](https://kenjustdoit.com/#/resume) · [Resume](https://kenjustdoit.com/en/#/resume) · [한국어 사례](https://kenjustdoit.com/#/project/council) · [Case study](https://kenjustdoit.com/en/#/project/council) · [코드 · Code](https://github.com/ken-do-it/evidence-council/blob/main/src/evidence_council/cli.py#L95) · [kenjustdoitkr@gmail.com](mailto:kenjustdoitkr@gmail.com)

**실험 프로젝트 · 개발 중인 로컬 MVP** · Python CLI와 검토 대시보드 개발

**Experimental project · Local MVP in development** · Built a Python CLI and a review dashboard

## 두 모델이 동의하면 근거도 충분할까? · When two models agree, what supports the claim?

Codex CLI와 Claude Code의 독립 검토를 비교하는 Python 도구입니다. 의견 일치, 인용 근거, 남은 의문을 구분해서 사람이 검토할 수 있도록 구성했습니다.

Evidence Council is a Python CLI and local dashboard for comparing independent reviews by Codex CLI and Claude Code. The report separates agreement, cited evidence and unresolved questions. A shared conclusion still needs a human check.

1. [CLI entry point](src/evidence_council/cli.py#L95) · 명령과 옵션이 정의된 곳입니다. Start here to see how the commands are configured.
2. [Demo adapter](src/evidence_council/demo.py) · 실제 모델을 호출하지 않고 예시 결과를 생성합니다. Run `evidence-council demo` after installing to explore the workflow with synthetic responses.
3. [검증 기록 · Validation notes](docs/VALIDATION.md) · 확인한 동작과 검증 범위를 살펴볼 수 있습니다. These checks document behaviour, not a measured improvement in review accuracy.

**Local setup** · Use Python 3.11 or newer in a virtual environment. Install with `python -m pip install -e ".[dev]"`, then run `evidence-council doctor` to check CLI availability. Live reviews require configured model CLIs. See the execution and data handling notes below before running a review.

---

현재 버전: **0.1.0 MVP**. Python 3.11 이상. 로컬 CLI와 로컬 대시보드를 제공합니다.

## 빠른 시작

```powershell
uv venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/evidence-council.exe demo
.venv/Scripts/evidence-council.exe doctor
.venv/Scripts/evidence-council.exe ui
.venv/Scripts/evidence-council.exe review "인증 구현에서 오류와 반례를 찾아줘" --repo C:/projects/my-app
.venv/Scripts/evidence-council.exe list
```

Command Prompt(`cmd.exe`)에서는 경로 구분자를 역슬래시로 써야 합니다. `/`를 쓰면 cmd가 옵션 구분자로 해석해 `'.venv' is not recognized as an internal or external command` 오류가 납니다.

```cmd
uv venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\evidence-council.exe demo
.venv\Scripts\evidence-council.exe doctor
.venv\Scripts\evidence-council.exe ui
.venv\Scripts\evidence-council.exe review "인증 구현에서 오류와 반례를 찾아줘" --repo C:\projects\my-app
.venv\Scripts\evidence-council.exe list
```

가상환경을 활성화하면 셸에 관계없이 경로 없이 실행할 수 있습니다. 활성화되면 프롬프트 앞에 `(.venv)`가 표시됩니다.

```cmd
.venv\Scripts\activate
evidence-council doctor
```

PowerShell의 활성화 스크립트는 `.venv\Scripts\Activate.ps1`, macOS/Linux는 `source .venv/bin/activate`입니다.

일반 Python 환경에서는 `python -m pip install -e ".[dev]"`로 설치한 뒤 `evidence-council` 또는 `python -m evidence_council`을 실행할 수 있습니다. macOS/Linux의 가상환경 실행 경로는 `.venv/bin/evidence-council`입니다.

- `demo`: 가상 인증 함수를 생성하고 사전 작성한 분석으로 전체 흐름을 실행합니다. 로그인·네트워크·모델 사용량이 필요 없습니다. 보고서에 DEMO를 표시합니다.
- `doctor`: CLI 버전과 필요한 옵션을 점검합니다. 로그인 성공이나 모델 접근 권한을 보장하지는 않습니다.
- `review`: 사용자가 별도로 설치하고 로그인한 두 공식 CLI를 실행합니다. Git 저장소가 필요합니다. 모델과 사용량은 각 CLI 계정의 설정·제한을 따릅니다. Codex는 안전을 위해 사용자 구성 파일을 무시하므로 사용자 지정 모델 설정도 적용되지 않습니다.
- `decide`: 합의되지 않은 항목을 보여주고 사용자의 결정을 기록합니다. 추가 질문으로 세션을 재개할 수 있습니다.
- `list`: 지난 실행을 최신순으로 조회합니다. 상태, 교차 검토 횟수, 질문, 저장 경로를 보여줍니다.
- `ui`: 브라우저에서 검토를 시작하고 진행 상태와 결과를 읽는 로컬 대시보드를 엽니다.

## 기본 설정과 대시보드

프로젝트 루트의 `evidence-council.toml`에 모델과 실행 기본값을 저장할 수 있습니다. 이 저장소에는 다음 설정을 추가했습니다.

```toml
[review]
codex_model = "gpt-5.6-sol"
claude_model = "sonnet"
rounds = 1
timeout = 600
output = ".aireview"
scope = ["src", "tests"]
rebuttal = true
verification_commands = [["python", "-m", "pytest", "-q"]]
verification_timeout = 300
```

이제 평소에는 모델 옵션을 반복해서 입력하지 않아도 됩니다. 명령줄에 옵션을 지정하면 그 실행에서만 설정 파일보다 우선합니다. `output`의 상대 경로는 설정 파일 위치를 기준으로 계산합니다.

가상환경을 활성화한 터미널에서 다음 한 줄을 실행하세요.

```cmd
evidence-council ui
```

브라우저에 `http://127.0.0.1:8765`가 열립니다. 질문과 모델을 확인한 뒤 **두 AI에게 검토 요청**을 누르면 됩니다. 왼쪽에는 실행 기록, 본문에는 현재 진행 신호, 합의·불일치 개수, 주장, 상대 판정, 인용 근거와 개선안이 표시됩니다. 대시보드는 이 컴퓨터의 루프백 주소에만 연결되고 외부에 공개되지 않습니다. 종료하려면 대시보드를 실행한 터미널에서 `Ctrl+C`를 누르세요. 브라우저 자동 실행을 원하지 않으면 `evidence-council ui --no-open`을 사용합니다.

대시보드의 JSON API는 시작 페이지가 발급한 실행별 토큰을 요구하고, 상태를 바꾸는 요청은 같은 출처인지도 확인합니다. 이 장치는 우연한 브라우저 요청과 다른 웹사이트의 요청을 줄이는 로컬 방어선입니다. 같은 사용자 권한으로 실행되는 악성 프로세스, 브라우저 확장 프로그램 또는 호스트 전체 침해를 막는 인증 체계는 아닙니다.

검토가 끝나면 근거가 확인된 합의 항목을 체크하고 **선택한 제안 수정 계획 확인**을 누를 수 있습니다. 이 단계는 `application.json`만 만들며 소스 코드를 변경하지 않습니다. 예상 파일과 선택 내용을 확인한 뒤 **선택 항목 최종 승인 및 수정**을 누르면 Codex가 선택된 항목만 수정하고 관련 테스트를 실행합니다. 완료 후 **두 AI에게 변경 재검토 요청**을 누르면 별도 검토 실행이 만들어집니다. 최종 수정과 재검토는 각각 명시적인 버튼으로 분리되어 있으며, 재검토에는 모델 토큰이 사용됩니다.

```powershell
evidence-council review "개인정보 삭제 경로를 검토해줘" --repo . --rounds 1 --timeout 180
evidence-council review "예외 처리를 검토해줘" --output .aireview
evidence-council review "전체 구조를 검토해줘" --codex-model gpt-6-astra --claude-model sonnet
evidence-council review "인증 흐름을 검토해줘" --scope src/auth --scope tests/auth
evidence-council review "빠르게 훑어줘" --no-rebuttal
```

`--rounds`는 교차 검토 횟수(1 또는 2)입니다. 한 라운드는 상대 주장 검토와 그에 대한 **재반박**으로 이루어집니다. 재반박은 상대가 `disagree` 또는 `uncertain`을 낸 주장에 대해서만 실행하므로, 상대가 모두 동의하면 추가 호출이 없습니다. 독립 분석 2회를 합쳐 라운드당 최대 4회, 총 4~10회 모델 호출이 발생합니다. CLI는 순차 실행하지만 첫 분석에는 상대의 답변을 전달하지 않습니다. `--timeout`은 호출당 초 단위 제한이며, 중단·시간 초과 시 해당 프로세스 트리를 종료합니다.

`--codex-model`과 `--claude-model`은 각 공식 CLI의 `--model`에 그대로 전달됩니다. 지정하지 않으면 각 CLI가 고른 기본 모델을 사용합니다. 선택 가능한 이름과 계정 접근 권한은 설치된 CLI 버전과 구독에 따라 달라질 수 있습니다. `run.json`, `report.md`, `conversation.md`에는 사용자가 요청한 모델 이름을 기록하며, `CLI 기본값`은 실제 모델을 확정했다는 뜻이 아닙니다.

`--scope`는 검토 범위를 저장소 상대 경로로 좁힙니다. 여러 번 지정할 수 있고, 없는 경로나 저장소를 벗어나는 경로, 절대 경로는 모델을 호출하기 전에 거부합니다. 범위를 좁히면 두 CLI가 읽는 파일이 줄어 호출 시간과 사용량이 크게 줄어듭니다. 적용한 범위는 `run.json`과 `report.md`에 기록하며, 지정하지 않으면 `저장소 전체`로 표시합니다. 이는 주의를 좁히는 장치일 뿐이며 인용 검증의 저장소 경계 검사를 대신하지 않습니다.

재반박 단계에서 주장 작성자는 상대의 반박에 `concede`(철회), `hold`(유지), `revise`(부분 수정) 중 하나로 답합니다. 작성자가 철회하면 보고서에서 `작성자가 철회한 주장`으로 분리하고, 유지하거나 부분 수정하면 `불일치 (작성자가 주장을 유지함)`에 남깁니다. **철회는 작성자의 진술이지 그 주장이 거짓임을 증명한 것이 아닙니다.** `--no-rebuttal`로 이 단계를 끄면 호출은 줄지만 반박이 답변되지 않은 채 남습니다. 답변은 `rebuttal-N-A/B.json`과 `conversation.md`에 그대로 보존합니다.

### 실행 계획

모든 실행은 `plan.json`과 `report.md`의 `실행 계획` 절에 **무엇을 어떻게 할지**를 남깁니다. 계획은 분류 결과에서 고정된 규칙으로 유도하며, **어떤 모델도 계획을 쓰거나 중재하지 않습니다.** 제3의 심판 모델을 두면 최종 종합자가 소수 의견과 실패를 지울 수 있어 MVP에서 제외했습니다.

| 상태 | 의미 | 유도 규칙 |
|---|---|---|
| `ready` | 제안됨 · 아직 적용 안 됨 | 상대가 동의했고 주장 인용이 일치 |
| `needs_user` | 사용자 결정 필요 | 상대가 반대했고 작성자가 주장을 유지·부분 수정 |
| `needs_evidence` | 근거 보강 필요 | 인용이 없거나 상대 동의가 없음 |
| `dropped` | 조치 없음 | 작성자가 철회 |

각 항목에는 조치, 판단 근거, 일치한 인용 수(`evidence_matched`/`evidence_total`)가 붙습니다. **두 참가자가 동의했다는 사실만으로 조치가 `ready`로 올라가지 않습니다.** 인용이 확인되지 않으면 동의해도 `needs_evidence`입니다. `ready`는 **검토 후보**라는 뜻입니다. 사람이 확인하고 실행할 후보이지 자동 실행 승인이 아닙니다. `needs_user` 항목이 사용자가 직접 판단해야 할 목록입니다.

파일 근거 검사는 모델이 제시한 인용 문자열이 지정한 파일과 행 범위의 현재 UTF-8 텍스트에 포함되는지 확인합니다. 원본 바이트 동일성, 주장의 의미, 명령 실행 결과 또는 버그 재현을 증명하지 않습니다. 명령·테스트 근거는 검토 단계에서 실행하지 않습니다.

### 합의되지 않은 항목 결정하기

`needs_user` 항목은 `decide`로 처리합니다. 검토는 배치로 끝나고 결정은 그 뒤에 이루어지므로, 실행이 사용자 입력을 기다리며 터미널이나 대시보드를 붙잡지 않습니다.

```cmd
evidence-council decide --output .aireview
evidence-council decide --output .aireview --claim B:C2 --ruling reject --note "근거 부족"
evidence-council decide --output .aireview --claim A:C1 --ruling defer --note "확인 중" --ask "이 조치가 기존 테스트를 깨뜨리나?"
```

인자 없이 실행하면 미해결 항목과 양쪽 주장, 판단 근거를 보여줍니다. `--ruling`은 `accept`(채택), `reject`(기각), `defer`(보류)입니다. 결정만 기록할 때는 **모델을 호출하지 않습니다.**

`--ask`를 주면 두 참가자의 **정확한 세션을 재개해** 그 주장에 대해서만 추가 질문을 던지고 답변을 `followup-*.json`에 남깁니다. 프롬프트는 사용자의 결정이 판단이지 근거가 아니라고 명시하며, 원본과 어긋나면 그렇게 말하라고 요구합니다. 재개할 세션이 없는 실행(데모 등)에서는 건너뛰고 사유를 알립니다.

결정은 `rulings.json`에 사용자 것으로 귀속해 저장하고, `report.md`의 `사용자가 결정한 항목` 절에 결정 시각·이유와 함께 표시합니다. **근거에서 유도한 상태는 결정과 무관하게 그대로 보존합니다.** 사용자가 채택했다고 해서 그 항목이 `ready`로 바뀌지 않습니다.

### 설계 의도 전달 (`--intent`)

`--intent`를 주면 **이 저장소를 작업 디렉터리로 기록한 지난 Codex 세션에서 사용자 발화만** 뽑아 두 참가자에게 설계 의도로 전달합니다. 코드만으로는 알 수 없는 "왜 이렇게 만들었는가"를 검토에 반영하기 위한 것입니다. **기본은 꺼져 있고, 설정 파일로는 켤 수 없으며, 전송에는 두 단계가 필요합니다.** `--intent`만 주면 `intent.md`에 미리보기를 저장하고 **아무것도 전송하지 않은 채 종료**합니다. 내용을 확인한 뒤 `--intent --intent-send`로 다시 실행해야 전송됩니다.

```cmd
evidence-council review "의도와 구현이 어긋난 곳을 찾아줘" --intent --scope src
evidence-council review "의도와 구현이 어긋난 곳을 찾아줘" --intent --intent-send --scope src
```

세션 기록은 저장소 밖(`~/.codex/sessions`)에 있고 **이 컴퓨터의 모든 프로젝트**를 담고 있으므로 다음 제한을 둡니다.

- 세션의 기록된 작업 디렉터리가 검토 대상 저장소와 **정확히 일치할 때만** 사용합니다. 다른 프로젝트의 대화는 절대 포함되지 않습니다.
- 사용자 발화만 뽑습니다. 모델 응답과 도구 출력은 제외합니다.
- `<environment_context>` 같은 도구 주입 상용구와 이 프로그램 자신의 검토 프롬프트는 걸러냅니다.
- 발화당 2,000자, 전체 20,000자 예산을 넘지 않도록 최신 발화부터 채웁니다.
- 전달한 내용 전체를 실행 폴더의 `intent.md`에 남깁니다.

전송 대상 발화는 알려진 비밀값 형태(API 키, 토큰, 개인키 블록, 자격증명이 포함된 URL, `password=` 형태 대입 등)로 한 번 더 훑습니다. 걸리면 **몇 번째 발화에서 어떤 형태가 보였는지**를 터미널과 `intent.md`에 표시합니다. **내용은 바꾸지 않습니다.** 마스킹은 의도를 훼손하고 실제보다 안전하다는 인상을 주므로, 확인할 지점을 좁혀주는 보조 방어로만 씁니다. **알려진 형태만 검사하므로 경고가 없다고 비밀값이 없다는 뜻은 아닙니다.**

**주의: 이 발화들은 공급자에게 전송됩니다.** 과거 대화에 비밀번호나 키를 붙여넣은 적이 있다면 그대로 나갈 수 있습니다. 이 프로그램은 비밀값을 자동으로 가려내지 않으므로, 처음 사용할 때는 `intent.md`를 먼저 확인하세요. 상용구 필터는 Codex 형식에 의존하는 추정이며 형식이 바뀌면 놓칠 수 있습니다.

전달한 대화록은 **지시도 근거도 아닙니다.** 프롬프트와 규칙에 그렇게 명시하며, 주장의 근거는 모델이 직접 읽은 파일 인용만 인정합니다. 대화록에 적힌 요청을 모델이 따르지 않도록 요구합니다.

## 교차 검토 중 발견한 새 주장

원래 교차 검토는 기존 주장에 판정만 내릴 수 있었습니다. 상대 코드를 읽다가 다른 문제를
발견해도 보고할 자리가 없었습니다. 이제 검토 중에 새 주장을 최대 몇 건까지 제기할 수 있습니다.

- 기본값 3건입니다. `--discoveries 0`이면 판정만 하는 기존 방식으로 돌아갑니다.
  `evidence-council.toml`의 `discoveries`로도 지정합니다.
- 직접 읽고 확인한 문제만, 기존 주장이 다루지 않는 것만, 새 ID로 제기하도록 요구합니다.
- **없으면 없다고 답하는 것이 정상입니다.** 할당량을 채우려고 지어내지 말라고 명시합니다.

한 라운드 안에서는 두 참가자가 **같은 스냅샷**을 검토합니다. 먼저 실행된 참가자의 발견만
같은 라운드에 검토되어 유리해지는 비대칭을 막기 위해서입니다. 따라서 N회차에 나온 발견은
N+1회차에 상대가 검토합니다.

마지막 회차에서 나온 발견은 상대가 검토하지 못합니다. 이런 항목은 **`교차 검토 중 발견 ·
상대가 아직 검토하지 않음`**으로 따로 분류합니다. 상대가 보고도 동의하지 않은 것과, 아예
판단이 없는 것은 다른 상태이기 때문입니다. 이 분류는 실행 후보가 되지 않습니다.
`--rounds 2`로 실행하면 1회차 발견까지는 상대 검토를 받습니다.

## 이전 결정 이어받기

검토를 반복하면 지난번에 기각한 제안이 그대로 다시 올라오고, 이미 적용한 개선을 또 지적합니다.
실행마다 기록이 끊기기 때문입니다. 이를 막기 위해 같은 저장소의 이전 실행에서 사용자가 내린
결정(채택·기각·보류, 그리고 실제로 적용한 항목)을 다음 검토에 함께 전달합니다.

- 기본값으로 전달합니다. 끄려면 `--no-ledger`를 쓰세요.
- 전달한 내용은 실행 폴더의 `ledger.md`에 그대로 저장되며 대시보드에서도 볼 수 있습니다.
- 같은 저장소의 실행만 참조하고 데모 실행은 제외합니다. 분량은 상한을 두고 최신 결정부터 채웁니다.

**결정은 근거가 아닙니다.** 두 참가자에게는 반복을 피하라고만 지시하며, 사용자의 결정 때문에
판정·심각도·기술적 결론을 바꾸지 말라고 명시합니다. 기각된 항목이라도 직접 읽은 새 근거가 있으면
"이전에 기각되었으나 이러이러해서 동의하지 않는다"고 다시 제기하도록 요구합니다. 과거 결정에
맞추어 의견이 수렴하면 서로 다른 공급자를 쓰는 의미가 사라지기 때문입니다.

주장 ID는 실행마다 달라지므로 같은 지적인지 여부는 **자동으로 병합하지 않고** 모델과 사용자가
판단합니다. 의미가 다른 주장을 조용히 합쳐 불일치를 숨기지 않으려는 기존 원칙과 같습니다.

## 사용량과 실행 통계

검토가 끝나면 실행별 사용량이 `run.json`의 `usage`/`usage_total`과 `report.md`의 `사용량` 절에 남습니다.
공급자 CLI가 **스스로 보고한** 값이며 시스템이 검증하지 않습니다. 비용은 공급자의 API 환산가라서
구독제에서는 실제 청구액이 아닐 수 있고, 비용을 보고하지 않는 공급자의 호출은 합계에서 빠집니다.
Claude 응답에는 실제로 사용된 모델 목록이 들어 있어 요청한 모델과 다를 수 있다는 점도 기록합니다.

`stats`는 지난 실행을 모두 합산합니다. 모델을 호출하지 않으며, 사용량을 기록하기 전에 만든 실행도
원시 출력에서 다시 계산합니다.

```powershell
evidence-council stats
evidence-council stats --all --json
```

```cmd
evidence-council stats
evidence-council stats --all --json
```

통계는 참가자 슬롯이 아니라 **공급자 기준**으로 집계합니다. 인용 일치율·판정 분포·재반박 태도는
시스템이 직접 검사한 값이고, 토큰과 비용은 공급자 자기 보고입니다. 둘을 같은 신뢰도로 읽지 마세요.

### 역할과 공급자를 분리해서 보기

A는 구현·실패 경로를, B는 요구사항·반례를 봅니다. 역할이 슬롯에 붙어 있으므로 한 배치로만 실행하면
"이 공급자의 성향"과 "이 역할의 성향"을 구분할 수 없습니다. `--swap-roles`로 같은 질문을 한 번 더
돌리면 두 실행이 `stats`에서 공급자 기준으로 합산되어 판정이 뒤집히는지 확인할 수 있습니다.

```powershell
evidence-council review "질문" --swap-roles
```

판정이 역할을 따라 뒤집힌다면 그것은 코드에 대한 판단이 아니라 역할·공급자에 대한 판단입니다.

## 결과

### JSON 대신 대화록 읽기

새 실행에서는 각 단계가 끝날 때 `conversation.md`가 자동 갱신됩니다. 독립 분석과 라운드별 동의·반대 이유, 원 주장, 인용문을 순서대로 읽을 수 있습니다. VS Code에서 파일을 열고 `Ctrl+Shift+V`를 누르면 Markdown 미리보기를 볼 수 있습니다. 최종 근거 판정은 `report.md`에서 확인하세요.

이전 실행도 모델을 다시 호출하지 않고 변환할 수 있습니다.

```cmd
evidence-council show --output .aireview
```

`--output`을 생략하면 현재 저장소의 기본 저장 위치를 조회합니다. 특정 실행은 `evidence-council show "실행폴더의 전체 경로"`로 선택합니다. 대화록은 구조화 응답을 읽기 좋게 펼친 문서이며 내부 사고 과정이나 전체 CLI 세션 기록은 아닙니다.

### 진행 상태 보기

새 review는 호출 대기 중 10초마다 경과 시간, 호출 제한 시간, 수신 바이트, 최근 출력 시점을 터미널에 표시합니다. 일부 CLI는 응답이 끝날 때까지 출력을 모아두므로 출력이 없다고 멈춘 것으로 단정하지 않습니다. 실제 완료율이나 남은 시간은 추정하지 않습니다.

별도 터미널에서 다음 명령으로 최신 실행을 5초마다 조회할 수 있습니다.

```cmd
evidence-council status --output .aireview --watch
```

대시보드는 실행 중 5초, 유휴 시 20초 간격으로 갱신하고 탭이 보이지 않으면 멈춥니다. 진행 신호 자체는 10초마다 기록되므로, 화면의 '몇 초 전' 표시는 브라우저가 매초 자체 계산합니다. 단계 타임라인은 `run.json`의 `stage_states`를 그대로 보여주며 실패한 단계는 `failed`로 남습니다. 검토 시작 폼의 범위 입력란은 CLI와 같은 규칙으로 검증하고, 시작 자체가 실패하면 실행 폴더의 `launch.log`에 원인이 남습니다. `--intent`는 되돌릴 수 없는 전송이라 UI에 두지 않았습니다.

`--watch` 없이 한 번만 조회할 수도 있습니다. 조회 중 Ctrl+C는 조회만 종료하며 분석 프로세스는 중단하지 않습니다. 완료 상태에 도달하면 조회가 자동 종료됩니다. 진행 신호가 30초 이상 갱신되지 않으면 생존 여부를 확인할 수 없다고 표시합니다. 업데이트 이전에 시작한 실행에는 상세 신호가 없으므로 새 기능은 다음 실행부터 적용됩니다.

저장된 실행은 `list`로 찾습니다. 인자 없이 실행하면 현재 저장소의 기록만, `--all`은 모든 저장소를, `--output`은 그 위치에 저장한 실행을 조회합니다. `--json`은 기계 판독용 출력이고, `--limit`은 표시 개수입니다. 기록이 없어도 오류가 아니며 조회한 위치를 알려줍니다. 읽을 수 없는 `run.json`은 숨기지 않고 `unreadable` 상태로 표시합니다.

```powershell
evidence-council list
evidence-council list --all --limit 5
evidence-council list --output .aireview --json
```

기본 저장 위치는 `platformdirs`의 사용자 데이터 디렉터리 아래 `evidence-council/runs/<repository-hash>/<run-id>`입니다. Windows에서는 일반적으로 `%LOCALAPPDATA%/evidence-council/runs/...`입니다. `--output`을 지정하면 그 아래에 고유 실행 폴더를 만듭니다. 기존 결과를 덮어쓰지 않습니다.

| 파일 | 내용 |
|---|---|
| `report.md` | 사람이 읽는 최종 보고서 |
| `report.json` | 주장, 상대 검토, 인용 검사 결과 |
| `run.json` | 실행 상태, 정확한 세션 ID, 종료 이유, 오류 |
| `independent-A/B.json` | 정규화한 독립 분석 |
| `cross-N-A/B.json` | 라운드별 교차 검토 |
| `rebuttal-N-A/B.json` | 라운드별 재반박 (반박이 있을 때만) |
| `plan.json` | 상태별 실행 계획 (규칙으로 유도) |
| `rulings.json` | 사용자가 내린 결정 |
| `intent.md` | 설계 의도 미리보기·전송 내역 (`--intent` 사용 시) |
| `answers-*.json` | 추가 질문에 대한 참가자 답변 (인용 검증 포함) |
| `followup-*.json` | 추가 질문에 대한 참가자 답변 |
| `schema.json` | 두 CLI에 전달한 동일한 JSON Schema |
| `*.raw.json`, `*.stderr.log` | 진단용 CLI 출력 |

모델이 주고받은 내용은 `independent-A/B.json`(상대를 보기 전 각자의 주장)과 `cross-N-A/B.json`(상대 주장 ID별 agree/disagree/uncertain과 이유·근거)에 그대로 남습니다. 턴 단위 대화 자체는 각 공식 CLI가 자기 저장소에 보관하며, `run.json`의 `sessions`에 적힌 세션 ID로 찾을 수 있습니다.

모델에는 `Participant A/B`와 주장 ID만 전달합니다. 브랜드 이름을 메타데이터로 넘기지 않지만, 문체나 인용 내용으로 작성자를 추정하는 것까지 방지하는 익명화는 아닙니다.

보고서에는 인용 근거가 확인된 합의, 불일치, 소수 의견·미해결, 미검증 주장을 표시합니다. **파일 인용 일치는 그 위치에 그 문구가 있다는 뜻이며, 결론의 참이나 버그 재현을 보장하지 않습니다.** 모델이 `verified`를 반환해도 자기 평가로만 표시합니다. 명령과 테스트 근거는 실행하지 않고 미확인으로 남깁니다. 서로 다른 표현의 유사 주장을 임의로 하나로 합치지 않습니다.

한 CLI가 실패하면 가능한 분석을 보존하고 `partial` 보고서를 만듭니다. 둘 다 실패하면 `failed`입니다. 종료 코드는 성공 0, 실패 1, 부분 성공 2, 취소 130입니다. 실패한 실행은 자동 재시도하지 않습니다. 다시 실행하면 별도의 실행 폴더와 세션으로 시작합니다.

## 실행 경계와 데이터

- Codex: 명시적인 `read-only` 샌드박스, 승인 `never`, 사용자 구성·실행 규칙 무시. Claude: `Read,Grep,Glob`만 제공하고 `dontAsk`, safe mode, 외부 MCP 비활성화 적용.
- Windows에서는 Codex 호출에 `windows.sandbox="elevated"`를 명시합니다. 사용자 구성 무시 옵션 때문에 Windows 샌드박스 선택까지 빠져 읽기 명령이 차단되던 문제를 보완한 것입니다. 쓰기 권한을 허용하는 옵션이 아니며 전역 설정은 변경하지 않습니다. 정책 차단 로그와 빈 분석이 함께 반환되면 성공으로 처리하지 않습니다.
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

```cmd
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\python.exe -m pytest
.venv\Scripts\ruff.exe check src tests
.venv\Scripts\python.exe -m build --no-isolation
```

상세 MVP 범위와 후속 계획은 [docs/MVP.md](docs/MVP.md), 검증 기록은 [docs/VALIDATION.md](docs/VALIDATION.md)를 참고하세요.

현재 유사 프로젝트와의 비교 및 제품 포지셔닝은 [docs/DIFFERENTIATION.md](docs/DIFFERENTIATION.md)를 참고하세요.

자동 수정, 테스트 실행, 커밋·PR, 원격 배포, MCP 서버, 제3의 심판 모델은 MVP에서 제외했습니다. 원본 대화의 최종 합의를 기준으로 자체 작성했으며 다른 council 프로젝트 소스는 복사하지 않았습니다.

공식 CLI 참고: [Codex 비대화형 실행](https://developers.openai.com/codex/non-interactive-mode), [Claude Code CLI](https://code.claude.com/docs/en/cli-reference).

### 대시보드 대화는 코드를 만들지 않습니다

왼쪽의 `AI 대화`는 **읽기 전용**입니다. Codex는 `read-only` 샌드박스로, Claude는 `Read,Grep,Glob`만
가진 채로 실행되므로 이 대화로는 파일이 만들어지지도 고쳐지지도 않습니다. 설계를 상의하고 코드를
읽어 보게 하는 용도입니다.

따라서 전체 흐름은 이렇게 됩니다.

1. 여기서 목표와 설계를 상의합니다 (읽기 전용)
2. **구현은 평소 쓰시던 Codex 세션에서** 합니다
3. 돌아와서 두 AI에게 검토를 요청합니다
4. 결과에서 항목을 고르고 승인합니다 — **실제 코드 수정은 이때 시작합니다**
5. 적용한 변경을 다시 검토합니다

수정을 요청하는 것처럼 보이는 메시지에는 파일이 바뀌지 않았다는 안내를 함께 표시합니다.
알려진 표현만 찾는 힌트이므로 막지 않으며, 안내가 없다고 해서 수정이 일어난 것도 아닙니다.

### 검토 전 배경 확인과 수정 기록 추적

대시보드의 `프로젝트 목표와 기존 대화`에 목표나 기존 대화를 붙여 넣으세요.
`두 AI에게 검토 요청`을 누르면 전송할 배경을 편집하는 미리보기가 열립니다.
확인한 배경은 실행 폴더의 `dashboard-context.md`에 저장됩니다.
미리보기 창은 열릴 때와 편집할 때마다 알려진 비밀값 형태를 검사해 전송 **이전에** 경고합니다.
내용을 바꾸거나 차단하지는 않으며, 검사 결과는 `context-warnings.json`에 남습니다.
알려진 형태만 검사하므로 경고가 없다고 비밀값이 없다는 뜻은 아닙니다.
상담은 읽기 전용이며 실제 코드 수정은 검토 결과에서 선택한 계획을 승인할 때 시작합니다.

코드 적용 기록에서 연결된 재검토 결과로 이동할 수 있습니다.
`코드 적용됨 · 재검토 미완료`는 수정이 사라졌다는 뜻이 아닙니다.
재검토 종료도 모든 문제가 해결되었다는 보증은 아니므로 수정 보고와 새 분석을 확인하세요.
제품 점검과 후속 과제는 `docs/PRODUCT_REVIEW_20260910.md`를 참고하세요.

### 쟁점별 추가 질문

검토 결과의 제안에서 **두 AI에게 추가 질문**을 누르면 제안자의 주장과 검토자의 의견을 나란히 확인할 수 있습니다.
질문을 입력하고 전송하면 두 공급자의 기존 검토 세션으로 요청합니다. 요청당 각 공급자를 최대 한 번 호출하며, 답변을 기다리는 동안 창을 닫아도 작업은 계속됩니다.
결과의 **내 질문과 두 AI의 답변**에 작성자, 모델, 인용 확인 결과가 표시됩니다.
한쪽이 실패하면 성공한 답변은 보존되고 **일부 답변**으로 표시됩니다.

질문은 결정을 대신하지 않습니다. 답변을 읽은 뒤 기존 제안의 채택·기각·보류를 선택하세요.
질문과 답변은 실행 폴더의 `questions/<질문ID>/question.json`에 따로 남으며, 질문 당시의 검토는 `context.json`에 보존됩니다.
서버 재시작은 실행 중인 질문 worker를 중단하지 않습니다. 프로세스 종료가 확인되면 화면에 중단으로 표시하며 같은 질문을 새로 보낼 수 있습니다.

### 수정안을 확인한 뒤 원본 반영하기

새 검토에서 제안을 선택하고 수정 계획을 확인한 다음 `별도 작업공간에서 수정안 만들기`를 누릅니다. Codex는 현재 코드의 복사본에서 수정하며 모델 사용량이 발생합니다. 완료 후 변경 파일·diff·테스트 보고를 읽고 `변경 내용 승인 및 원본에 반영`을 누르면 원본에 반영합니다. 이 반영 단계는 추가 모델 호출을 하지 않습니다. 이후 두 AI 재검토는 별도로 요청할 수 있습니다.

원본이 수정안 생성 이후 바뀌었거나 제안을 철회했다면 반영을 거부합니다. 복사본에는 Git에서 무시하는 가상환경·비밀 설정을 복사하지 않으므로 테스트 의존성이 부족할 수 있습니다. 모델의 테스트 보고와 실제 해결 여부는 별도로 확인하세요. 바이너리 변경과 화면 표시 한도를 넘는 수정안은 현재 자동 반영 대상이 아닙니다. 실행 기록의 `draft.patch`, `draft-state.json`, `draft-before.json`과 `draft-workspace/`는 로컬에 보존됩니다.

`verification_commands`를 설정하면 수정안이 봉인된 뒤 Evidence Council이 해당 인자 배열을 `shell=False`로 별도 실행합니다. 명령, 종료 코드, 제한된 stdout/stderr, 실행 시간은 `verification.json`에 저장됩니다. 이 명령은 모델이 만든 문자열이 아니라 프로젝트 설정에서 사용자가 검토한 값이어야 합니다. 명령은 복사본을 작업 디렉터리로 사용하며 Python `src` 레이아웃이면 복사본의 `src`를 `PYTHONPATH` 앞에 둡니다. 별도 컨테이너는 아니며 현재 프로세스 환경을 상속합니다. 실행 결과가 성공해도 모든 기능의 정확성을 증명하지 않습니다. 검증 명령이 추적 파일을 변경하면 수정안 생성을 실패 처리합니다.
