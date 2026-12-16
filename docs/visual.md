# 브라우저에서 시각적 회귀 확인하기

같은 화면을 Chromium으로 다시 렌더링해 **검토자가 승인한 PNG와 달라진 픽셀**을 표시한다. 이미지가 브랜드에 어울리는지 판단하는 절차는 아니다. 의도된 변경인지 확인한 뒤에만 기준을 갱신한다.

## 설치 및 실행

Python 3.11 이상과 네트워크 연결이 **설치 단계**에 필요하다. 저장소 루트에서:

```sh
python -m pip install ".[visual]"
python -m playwright install --only-shell chromium
```

이미 설치한 Chromium을 쓰려면 실행 시 `--chromium`에 신뢰하는 실행 파일의 절대 경로를 넘기거나 `BRAND_CHROMIUM`을 지정한다. Linux CI에 시스템 라이브러리도 필요하면 `python -m playwright install --with-deps --only-shell chromium`을 쓸 수 있다.

1. 검사할 화면을 **정적 HTML**로 내보낸다. 진입 파일이 `dist/index.html`이라면 CSS, 이미지, 웹폰트도 `dist/` 아래에 둔다. 토큰 생성기가 내보낸 `tokens.css`는 HTML에서 직접 연결한다.
2. 첫 실행에서 `check`로 화면을 얻는다. 기준이 없으면 종료 코드 **1**이 정상이다. 보고서와 실제 PNG 네 장을 직접 보고, 이상 없으면 같은 소스·환경에서 `approve`를 실행한다.
3. 이후 비교와 CI에는 **`check`만** 사용한다. CI에는 별도로 보관한 승인본을 먼저 복원한다. 새 변경을 자동 승인하면 회귀를 검출할 수 없다.

```sh
brand-counterproof visual check dist/index.html --baseline baselines/home --out reports/home
# 검토 후 최초 기준 생성 또는 승인된 변경 반영에만 실행
brand-counterproof visual approve dist/index.html --baseline baselines/home --out reports/home
# 다음 실행부터
brand-counterproof visual check dist/index.html --baseline baselines/home --out reports/home
```

`approve`는 현재 소스를 다시 렌더링하고 네 가지 캡처가 모두 성공한 뒤 기준 파일을 쓴다. 네 파일은 각각 임시 파일을 거쳐 교체된다. 작업 중 저장장치 오류가 나면 전체 승인 묶음을 복구해야 한다. 같은 디렉터리에 여러 작업을 동시에 실행하지 않는다.

## 무엇을 검사하나

- 데스크톱 1440×900, 모바일 폭 390×844를 라이트·다크 각각 한 번씩 캡처한다. 기기 에뮬레이터가 아니며 스크롤 아래 영역과 상호작용 동작은 검사하지 않는다.
- 브라우저의 `prefers-color-scheme`과 HTML 루트의 `data-theme`을 함께 설정한다. 배율 1, UTC, en-US, `prefers-reduced-motion: reduce`를 고정한다. 문서 이미지와 글꼴을 기다리고 애니메이션과 입력 커서를 숨긴다.
- 외부 URL이나 개발 서버가 아닌 지정한 로컬 HTML을 읽는다. 오프라인 컨텍스트에서 가상 출처 요청을 가로채 허용된 파일만 제공한다. 페이지 스크립트·서비스 워커·프레임은 비활성화한다. 외부 의존성은 정적 파일로 옮기고, JavaScript로만 그리는 앱은 사전 렌더링한다.
- 로컬 CSS, PNG/JPEG/WebP/AVIF/ICO/SVG, WOFF/WOFF2/OTF/TTF 및 인라인 이미지·글꼴을 사용한다. 로컬 파일은 개당 32 MiB 이하로 준비한다. 숨김 경로, 경로 이탈, 에셋 심볼릭 링크와 결과 폴더의 재입력을 차단한다. 브라우저를 격리하는 보안 도구는 아니므로 신뢰하는 내보내기 파일만 사용한다.

## 판정 및 증거

`--out`의 `visual.json`에서 이번 실행의 판정, Chromium·Playwright·Pillow 버전, 크기, SHA-256, 변화량 및 파일명을 읽는다. `*.actual.png`는 현재 화면이다. 크기가 같은 기준이 있을 때만 `*.diff.png`가 생기며 회색 화면 위의 분홍색은 달라진 픽셀이다. 예전 결과가 남을 수 있으니 새 출력 경로를 쓰거나 이번 보고서에 명시된 파일만 읽는다. 파일을 외부로 보내거나 공개 저장소에 올리기 전 민감한 텍스트와 이미지를 확인한다.

기본은 한 픽셀 차이도 허용하지 않는 비교다. 각 픽셀의 RGB 채널 중 절대차 최댓값이 `--threshold`(정수 0~254)를 **초과**해야 변화로 센다. 변화 픽셀 수를 전체 픽셀 수로 나눈 값이 `--ratio`(0 이상 1 미만)보다 크면 해당 화면이 실패한다. 예를 들어 `--threshold 4 --ratio 0.001`은 채널 차이 4 이하를 제외하고 최대 0.1%를 허용한다. 로고처럼 작은 변화도 놓칠 수 있으므로 먼저 OS·브라우저·폰트 버전부터 고정한다.

| 종료 | 의미 |
|---|---|
| 0 | 네 화면 모두 기준 이내 또는 명시적 승인 성공 |
| 1 | 기준 누락, 크기 불일치 또는 허용 범위 초과 |
| 2 | 입력·경로·설치·렌더링 오류. 이전 성공 기록을 대신 쓰지 않는다. |

실제 브라우저 통합 테스트는 설치 후 아래 명령으로 실행한다. 테스트는 임시 HTML과 CSS만 생성한다. 환경 변수를 지정하지 않으면 Chromium 검사는 건너뛴다.

```sh
BRAND_VISUAL_INTEGRATION=1 python -m unittest discover -s tests -p test_visual.py -v
```
