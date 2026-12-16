# 브랜드 토큰 만들기

브랜드 이름과 승인받은 원색을 입력하면 라이트·다크 테마의 **역할별 색상**, 서체, 크기, 간격, 모서리 반경과 모션 시간을 만든다. 표준 Python만 쓰고 글꼴이나 이미지, 외부 모델을 내려받지 않는다.

설치했다면 아래 첫 번째 명령을 쓴다. 설치하지 않았다면 저장소 루트에서 두 번째 명령을 쓴다(WSL·macOS·Linux).

```sh
brand-counterproof tokens brand.json --out build/tokens --derive
# 또는
PYTHONPATH=src python3 -m brand_counterproof.tokens brand.json --out build/tokens --derive
```

## 입력 계약

[빈 계약](../skills/brand-counterproof/references/brand.template.json) 또는 기존 `brand.json`에 필드를 추가하거나 토큰 전용 JSON을 별도로 둔다. 최소 입력은 **`brand` 문자열과 `palette.primary` 색상**이다. 이때는 `--derive`를 붙인다.

| 필드 | 규칙 |
| --- | --- |
| `brand` 또는 `identity.name` | 비어 있지 않은 이름. 둘을 모두 쓰면 동일해야 한다. 이름으로 색을 임의 추정하지 않는다. |
| `palette.primary` | 원색. 모든 입력색은 불투명 sRGB `#RRGGBB` 문자열만 허용한다. |
| `palette.light`, `palette.dark` | 각각 `background`, `surface`, `text`, `muted`, `accent`, `onAccent`, `border`, `focus`를 갖는 객체. 기본 모드에서는 양쪽 모두 여덟 역할이 필요하다. |
| `fonts.body`, `fonts.heading` | 서체명 하나 또는 우선순위 순서의 서체명 배열(최대 12개). 본문 기본값은 `system-ui`, `sans-serif` 순서이며 제목은 기본적으로 본문을 따른다. 쉼표로 합친 CSS나 URL을 넣지 않는다. |
| `tokenConstraints` | 아래의 선택적 수치 설정. 기준 미달을 허용하기 위해 대비 하한을 낮출 수는 없다. |

기존 계약의 `contrast[]`는 **기존 작업에 직접 기록한 색상쌍**이다. 이 명령은 그 값을 원색이나 텍스트 색으로 추측하거나 덮어쓰지 않는다. 기존 계약은 별도로 [기록 검사기](../skills/brand-counterproof/scripts/check_brand.py)에서 검증한다. 생성한 색상이 실제 적용됐다면 해당 조합을 계약에 명시한다.

| 설정 | 기본값 | 범위 |
| --- | ---: | ---: |
| `minTextContrast` | 4.5 | 4.5–21 |
| `minControlContrast` | 3 | 3–21 |
| `baseSizePx` | 16 | 12–32 |
| `typeScale` | 1.25 | 1–1.6 |
| `spacePx` | 4 | 1–16 |
| `radiusPx` | 8 | 0–64 |
| `durationMs` | 180 | 0–1200 |

## 자동 생성과 검사

- `--derive`는 **빈 역할만** 채운다. 배경에 원색을 소량 섞고, 전경색 후보에서 검정과 흰색으로 향하는 두 경로를 255단계 sRGB 혼합으로 탐색한다. 배경 두 곳에서 기준에 맞는 첫 후보를 쓴다. 강조색은 버튼 글자와의 대비도 검사한다. 지각적으로 가장 비슷한 색이나 브랜드 승인색을 보장하지 않는다.
- 입력된 역할과 원색은 색상값을 바꾸지 않는다. 입력색끼리 충돌하거나 기준이 너무 높으면 실패를 기록한다. 자동 생성으로도 통과하지 못한 조합은 배경, 전경, 고정 조건을 함께 검토한다.
- 각 테마에서 `text`·`muted` 대 배경·표면, `onAccent` 대 강조색은 글자 기준을 적용한다. `accent`·`border`·`focus` 대 배경·표면은 컨트롤 기준을 적용한다. **강조색 자체를 본문색으로 쓰는 경우는 검사 밖**이다.
- 두 테마 총 22쌍의 상대 휘도 대비를 반올림하지 않고 판정한다. 투명 레이어, 사진 배경, 포커스 위치·면적, 작은 글자 가독성, 실제 서체 로딩과 사용권은 별도 확인 사항이다. 이 결과는 제품 전체의 접근성 인증이 아니다.

## 산출물과 종료 코드

- `tokens.json`: DTCG 스타일의 `$type`·`$value` 트리. `color.primary`와 `color.light`·`color.dark`를 분리한다. 단일 파일에서 두 테마를 별도 그룹으로 제공하며 모든 디자인 도구의 가져오기 호환성을 보장하지 않는다.
- `tokens.css`: `--bc-primary`, `--bc-background`, `--bc-text`, `--bc-on-accent`, `--bc-font-body`, `--bc-font-heading`, `--bc-radius`, `--bc-duration` 등. `--bc-size-*`와 `--bc-space-*`는 `xs/sm/md/lg/xl/2xl` 여섯 단계다. 글자 크기는 `md`를 기준으로 등비 확장하고 간격은 기본 단위의 1·2·4·6·8·12배다. OS 테마를 따르거나 루트의 `data-theme="light"` 또는 `data-theme="dark"`로 고정한다. 동작 줄이기 환경에서는 모션 시간 변수가 0ms가 된다.
- `contrast.json`: `pass`, `checks`, 자동 생성 역할 `derived`, 적용 설정 `constraints`, 원본 바이트의 `inputSha256`과 두 출력 파일의 `sha256`을 담는다. 같은 원본 바이트와 옵션으로 재실행하면 결과도 동일하다.

**0**: 통과. **1**: 대비 미달, 세 파일은 검토용으로 저장되지만 배포하지 않는다. **2**: 입력 또는 파일 오류. 이전 파일이 남을 수 있으므로 CI에서는 항상 종료 코드를 먼저 확인한다. 출력 폴더의 같은 이름 파일은 교체되므로 원본과 분리하고, 동시에 여러 작업을 수행한다면 작업마다 폴더를 나눈다.
