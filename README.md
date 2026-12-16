# Brand Counterproof

**로고를 가려도 같은 브랜드로 읽힐까?** 브랜드가 하는 약속을 먼저 적고, 다른 제작자가 만든 방향을 익명으로 비교한다. 선택한 방향은 디자인 토큰으로 옮긴다. 원본이 바뀌면 어떤 파일과 검증을 다시 봐야 하는지 추적한다.

이 저장소는 **한국어 에이전트 스킬**과 **Python CLI**를 함께 제공한다. 작업 중인 브랜드, 완성 시안, 생성 이미지, 고객 자료는 포함하지 않는다.

[스킬 읽기](skills/brand-counterproof/SKILL.md) · [빈 브랜드 계약](skills/brand-counterproof/references/brand.template.json) · [160개 참고 자료](research/SOURCE-MATRIX.tsv) · [설계 근거](research/SYNTHESIS.md)

## 먼저, 외부 호출 없이 확인하기

Python 3.11 이상. 저장소 루트에서 실행한다. 이 단계에서는 패키지 설치, 로그인, API 키, 크레딧이 필요 없다.

```sh
# macOS · Linux · WSL
export PYTHONPATH="$PWD/src"
python3 -m brand_counterproof --help
python3 -m brand_counterproof competition --fixture --plan
python3 -m unittest discover -s tests -p test_integration.py -v
```

```powershell
# Windows PowerShell
$env:PYTHONPATH = "$PWD\src"
py -3 -m brand_counterproof --help
py -3 -m brand_counterproof competition --fixture --plan
py -3 -m unittest discover -s tests -p test_integration.py -v
```

통합 검사는 임시 폴더에서 토큰과 대비 보고서를 만들고 Higgsfield **계획**에 팔레트를 연결한다. 자산을 등록한 뒤 원본 1바이트를 바꾸고 증거 파일을 치워도 검사가 이상을 잡아내는지 확인한다. `--fixture`는 통신 없는 모의 입력이며 실제 AI 성적이 아니다.

## 설치

- **스킬만 사용**: [skills/brand-counterproof](skills/brand-counterproof) 폴더 전체를 사용하는 에이전트의 스킬 경로에 복사한다. 이 폴더에는 오프라인 계약 검사기가 있다. CLI는 별도 설치한다.
- **CLI 사용**: 저장소 루트에서 아래와 같이 설치하거나, 설치 없이 위의 `python3 -m brand_counterproof`를 `brand-counterproof` 대신 쓴다. 패키지 설치는 CLI만 설치하며 에이전트 설정을 바꾸지 않는다.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
brand-counterproof --help
```

PowerShell에서는 `py -3 -m venv .venv`로 만든 후 `.\.venv\Scripts\Activate.ps1`로 활성화한다. 기본 런타임은 표준 라이브러리만 사용한다. 설치 시 빌드 도구를 내려받을 수 있다.

## 작업 순서

### 1. 같은 브리프, 다른 방향

[경쟁·벤치마크](docs/competition.md) 설정에서 제작자와 심사자, 공통 과제와 반복 시드를 나눈다. 먼저 호출 수를 확인한다.

```sh
brand-counterproof competition --config .work/operators.json --plan
```

실행할 어댑터를 직접 검토하고 전송 범위와 비용에 동의한 뒤에만 `--allow-exec`를 사용한다. 보고서는 과제별 평가와 모델별 점수를 담고, `--board`로 모델명을 가린 HTML 비교판을 따로 만들 수 있다. **명세 기반 심사는 사용자 조사나 완성 이미지 품질 판정이 아니다.** 어댑터가 반환한 모델 ID는 별도의 제공자 증명이 아니다.

### 2. 선택한 규칙을 토큰으로 변환

[빈 계약](skills/brand-counterproof/references/brand.template.json)을 `.work/brand.json`으로 복사한다. [토큰](docs/tokens.md)만 생성하려면 `brand`에 브랜드 이름, `palette.primary`에 승인된 `#RRGGBB` 원색을 입력한다. 빈 양식 그대로는 검사를 통과할 수 없다.

```sh
brand-counterproof tokens .work/brand.json --out .work/out --derive
```

결과는 `tokens.json`, `tokens.css`, `contrast.json`이다. `--derive`는 빠진 역할색만 채운다. 지정한 색은 바꾸지 않는다. 대비에서 탈락해도 보고서가 생성되므로 종료 코드와 `pass`를 확인한다.

### 3. 실제 브라우저에서 변경 확인

[시각 회귀](docs/visual.md)는 정적 HTML과 로컬 자산을 Chromium에서 데스크톱·모바일 × 라이트·다크로 렌더한다. 브라우저 패키지와 실행 파일이 필요하다. 승인된 기준본과 동일한 운영체제, 글꼴, 브라우저 버전을 쓰는 것이 좋다.

```sh
python -m pip install ".[visual]"
python -m playwright install --only-shell chromium

# 최초 한 번: 검토한 버전일 때만 기준본 생성
brand-counterproof visual approve .work/dist/index.html --baseline .work/baselines --out .work/first
# 이후 회귀 검사: 변경된 화면을 자동 승인하지 않음
brand-counterproof visual check .work/dist/index.html --baseline .work/baselines --out .work/reports
```

`visual.json`의 상태와 픽셀 차이를 함께 본다. JavaScript 동작, 사용자 인지도, 접근성 전체를 판정하지 않는다.

### 4. 필요한 자산만 생성

[Higgsfield 요청 형식](docs/higgsfield.md)에 따라 `.work/request.json`을 작성한다. 아래 명령은 계획 해시만 만들며 생성하지 않는다.

```sh
brand-counterproof higgsfield plan .work/request.json --tokens .work/out/tokens.json
```

`quote`부터는 인증된 외부 CLI와 연결이 필요하다. `run`에는 검토한 계획 해시와 크레딧 상한이 필요하며 실제 비용이 생길 수 있다. 요청 결과가 불명확할 때는 중복 제출하지 말고 기존 작업을 확인한다. [복구 절차](docs/higgsfield.md)

### 5. 출처와 파일은 따로 검사

[계약 규칙](skills/brand-counterproof/references/proofs.md#contract)에 따라 주장, 권리, 검증 내역을 채운다. 다음으로 [등록 계획](docs/evidence.md)에 따라 `.work/plan.json`에 각 파일의 버전·의존성·근거 경로를 적는다. 이 경로는 **레지스트리의 폴더 기준**이다.

```sh
python skills/brand-counterproof/scripts/check_brand.py .work/brand.json --release
# 검토 후 처음 등록하거나, 검토한 새 버전을 추가할 때만
brand-counterproof evidence adopt .work/plan.json --registry .work/out/registry.json
# 전달 직전, 기준을 다시 쓰지 않고 검사
brand-counterproof evidence verify .work/out/registry.json --release
```

파일 검사는 누락, 해시 불일치, 이전 의존 버전을 잡는다. 근거의 진실성이나 사용권을 보증하지 않는다. 레지스트리 자체도 검토한 커밋 또는 별도의 신뢰 저장소에 보존한다.

## 개발·공개 전 확인

```sh
python -m unittest discover -s skills/brand-counterproof/tests -v
python -m unittest discover -s tests -v
# 브라우저 설치 후 (Linux/macOS/WSL)
BRAND_VISUAL_INTEGRATION=1 python -m unittest discover -s tests -p test_visual.py -v
```

[CI](.github/workflows/ci.yml)는 기본 검사와 Chromium 검사를 분리한다. 실제 외부 모델 심사, 유료 생성, 게시를 실행하지 않는다. 사용자가 만든 결과물과 비밀값은 `.work/` 등 버전 관리 밖에 보관하고, 공개 전에 `git status --short`와 `git diff --cached`로 점검한다.

[조사표](research/SOURCE-MATRIX.tsv)는 52개 저장소의 160개 원본 스킬 링크와 관찰·채택 내역을 담는다. 원본 코드는 재배포하지 않는다. 이 프로젝트의 배포 라이선스는 아직 지정하지 않았다. 재사용을 허용하려면 공개 전에 권리자가 범위를 결정하고 `LICENSE` 파일을 추가한다.

## GitHub에 올리기

ZIP을 풀고 **안쪽 `brand-counterproof` 폴더**에서 실행한다. `README.md`와 숨겨진 `.github/`가 같은 위치에 있어야 한다. 아래는 새 저장소용이다. 기존 저장소에서는 `git init`을 생략하고 별도 브랜치에 파일을 옮긴다.

```sh
git init -b main
git add .gitattributes .github .gitignore README.md pyproject.toml docs research skills src tests
git status --short
git diff --cached --stat
git diff --cached
```

공개 범위·라이선스를 결정하고 스테이징 내용을 확인한 뒤에만 커밋한다. 라이선스 파일을 추가했다면 그것도 먼저 검토해 스테이징한다. GitHub에서 빈 저장소를 만들고 실제 주소를 복사한 후 아래의 `저장소주소`를 교체한다.

```sh
git commit -m "Add Brand Counterproof skill and verification CLI"
git remote add origin "저장소주소"
git remote -v
git push -u origin main
```
