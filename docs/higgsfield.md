# Higgsfield 제작: 승인한 한 건만 실행하기

이미지나 짧은 영상 **한 건**을 텍스트로 생성한다. 요청 검증 → 견적 확인 → 승인값 검사 → 한 번 제출 → 완료 대기 → 파일 회수 → 해시 기록을 연결한다. 자동 결제, 재시도, 게시, 파일 업로드는 하지 않는다. **생성 자체는 크레딧을 소모할 수 있다.** 요금이 절대 발생하면 안 될 때는 `plan`까지만 실행한다.

## 1. 오프라인 준비

패키지를 설치하고 아래 형식으로 로컬 `request.json`을 만든다. 실제 승인된 제작 지시로 `prompt`를 교체한다. 앱에서 따로 로그인하거나 키를 저장할 필요는 없다.

```json
{
  "model": "gpt_image_2_6",
  "prompt": "승인된 제작 지시문으로 교체",
  "params": {"aspect_ratio": "16:9", "resolution": "2k"}
}
```

```sh
brand-counterproof higgsfield plan request.json
```

`plan`은 외부 통신이나 파일 쓰기 없이 형식, CLI 경로 존재 여부, 요청과 최종 문구의 SHA-256, 승인에 쓸 `plan_sha256`을 출력한다. CLI가 없어도 동작하며, 로그인·계정 잔액·실시간 모델 지원을 검사하지는 않는다.

[브랜드 토큰](tokens.md)을 적용하려면 **모든 명령에** `--tokens build/tokens/tokens.json`을 추가한다. 라이트 테마의 배경·글자·강조 HEX 값만 프롬프트 끝에 추가한다. 원본 파일 전체는 전송하지 않는다. 입력의 공백 또는 토큰 파일이 바뀌어도 승인 해시가 달라진다. 생성 모델은 지정한 색과 문자를 정확하게 재현하지 못할 수 있다. 공식 로고와 최종 문자는 원본을 별도 합성한다.

- 이미지: `gpt_image_2_6`, `nano_banana_flash`. 영상: `seedance_2_5`. 자동 모델 대체 없음.
- `prompt`: 공백만 있는 값 금지, 최대 4,000자. 민감한 내용, 인증 정보, 비공개 링크를 입력하지 않는다. 실행 시 로컬 프로세스 인자에 문구가 표시될 수 있다.
- 선택적 `params`: `aspect_ratio`(16:9, 9:16, 1:1, 4:5, 3:2, 2:3), `resolution`(이미지 1k/2k/4k, 영상 720p/1080p), `duration`(영상 전용 정수 4–30초). 로컬 허용 범위일 뿐 모든 조합을 보장하지 않는다. 다른 필드, 참조 파일, 일괄 생성은 거부한다.

## 2. 견적과 승인

사용자가 공식 CLI를 신뢰할 수 있는 경로에 직접 설치하고, 서비스 이용 자격 및 권한을 확인한 뒤 인증한다. 셸 스크립트 대신 네이티브 실행 파일을 쓴다. 아래부터는 네트워크를 사용한다.

```sh
higgsfield account status
higgsfield model get gpt_image_2_6 --json
brand-counterproof higgsfield quote request.json
```

`quote`는 모델과 설정만 `higgsfield generate cost`에 전달하며 프롬프트를 보내지 않는다. CLI 응답 중 최상위 `credits`, `cost`, `total_credits`, `estimated_credits` 하나에 표시된 유한한 0 이상 크레딧 수만 받는다. 이는 이 어댑터의 보수적 입력 규약이다. 공식 문서가 모든 버전의 견적 JSON 형태를 보장하는 것은 아니다. 형식이 다르거나 금액이 모호하면 제출하지 않고 멈춘다.

**사용자가 확인한 프롬프트·모델·설정·크레딧 한도에 한해** 아래의 대문자 두 값을 직접 바꿔 실행한다. 해시는 입력 변경을 감지할 뿐 승인자 신원이나 결제 권한을 증명하지 않는다. 비밀키 또는 승인값을 저장소에 넣거나 CI에서 승인값을 자동으로 채우지 않는다.

```sh
brand-counterproof higgsfield run request.json --out .work/media --approve PLAN_SHA256 --max-credits APPROVED_LIMIT
```

`run`은 제출 직전에 다시 견적을 조회한다. 한도를 넘으면 중단한다. 한도는 **이번 요청의 예상 크레딧**에 적용되며 공급자의 실제 청구액이나 월 지출을 강제로 제한하지 못한다. 승인된 사용자 계정에서 `generate create … --wait --json`으로 제출하며 CLI가 완료 상태를 기다린다. 완료 응답은 단일 객체 또는 객체 한 개짜리 배열이어야 한다. UUID, `completed`, `result_url`이 필요하다. 리디렉션 없이 HTTPS의 `cdn.higgsfield.ai`와 `d20rwh69pn04qo.cloudfront.net`만 허용한다. 다른 CDN, 128 MiB 초과, 확장 형식 판별 실패는 자동 다운로드하지 않는다. 지원 형식은 PNG/JPEG/WebP와 일부 MP4이며 헤더 검사만 수행한다. 실제 디코딩·시각 품질 검수는 별도다.

## 3. 재제출 없이 복구·검증

`.work/media/<plan_sha256>/`에 제출 전 `dispatch.json`, 확인된 경우 `job.json`, 성공 시 `result.*`와 `provenance.json`을 남긴다. 원문과 서명된 결과 URL은 기록하지 않는다. 완료 기록에는 요청·토큰·출력 해시, 작업 ID, 출처 호스트와 회수 시각이 있다. [자산 등록](evidence.md) 시 결과물의 의존성에 사용한 토큰 버전을 고정하고, 제출·완료 기록을 근거 파일로 등록한다.

시간 초과나 다운로드 실패는 **미과금의 증거가 아니다**. 같은 경로·같은 계획의 재제출은 막지만 다른 경로나 다른 계획을 쓰면 새 비용이 생길 수 있다. 폴더를 지우지 말고 공급자 기록에서 작업 ID를 확인한다.

```sh
brand-counterproof higgsfield recover request.json --job-id UUID --out .work/media
```

기존 제출 기록이 있어야 한다. `recover`는 `generate get`만 사용하며 새 생성을 요청하지 않는다. 최초 작업 ID 기록이 없는 경우에는 수동 연결(`operator_linked`)이라고 표시한다. 사용자가 원본 요청과 동일한 작업인지 직접 대조해야 한다.

**검증 범위**: 공식 [CLI](https://github.com/higgsfield-ai/cli/blob/fd21e7cb550b5835cc00c6b4abfea0c02fe77ff2/README.md), [생성 스킬](https://github.com/higgsfield-ai/skills/blob/27000402070db19d958789d05b3b52b6f4718d7c/higgsfield-generate/SKILL.md), [비용·오류 처리](https://github.com/higgsfield-ai/skills/blob/27000402070db19d958789d05b3b52b6f4718d7c/higgsfield-generate/references/troubleshooting.md), [브랜드 키트](https://github.com/higgsfield-ai/skills/blob/27000402070db19d958789d05b3b52b6f4718d7c/higgsfield-brandkit/SKILL.md)를 참고했다. 이 저장소의 테스트는 CLI와 다운로드 응답을 모의 처리한다. 실제 계정·과금·생성 품질·CDN 호환성은 검증하지 않았다.
