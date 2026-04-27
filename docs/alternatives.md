# 릴 생성 대안 비교: HarvestJob vs 타임시프트+ffmpeg

## 현재 구현: HarvestJob + MediaConvert (3단계)

```
POST /reel
  → CreateReel Lambda → HarvestJob × N개 (수 분 대기)
  → GetReel Lambda (5초 폴링)
    → 전부 완료 시 MediaConvert Job (수 분 대기)
    → COMPLETE → presigned URL
총 소요: 3~5분, 폴링 20~30회
```

## 대안: 타임시프트 + ffmpeg (1단계)

```
POST /reel
  → Lambda + ffmpeg
    → MediaPackage ?start=&end= URL 직접 읽기
    → -c copy (리인코딩 없음) → MP4
    → S3 업로드
    → presigned URL 즉시 반환
총 소요: 8~15초, 폴링 0회
```

### ffmpeg 명령어

단일 클립:
```bash
ffmpeg -i "https://{emp}/index.m3u8?start=1773045660&end=1773045665" \
       -c copy -movflags +faststart output.mp4
```

여러 클립 concat:
```bash
# clips.txt
file 'clip_0.ts'
file 'clip_1.ts'

ffmpeg -f concat -safe 0 -i clips.txt -c copy -movflags +faststart reel.mp4
```

### Lambda 환경

```
Runtime: Python 3.12
Architecture: arm64 (Graviton, 비용 20% 절감)
Memory: 1024MB+
Timeout: 60초
/tmp: 512MB (10초 클립이면 충분)
Layer: ffmpeg static binary (arm64)
```

## 상세 비교

| 항목 | HarvestJob + MediaConvert | 타임시프트 + ffmpeg |
|------|---------------------------|---------------------|
| 파이프라인 단계 | 3단계 | 1단계 |
| 소요 시간 | 3~5분 | 8~15초 |
| 폴링 | 필요 (20~30회) | 불필요 (동기 응답) |
| Lambda 개수 | 2개 (CreateReel + GetReel) | 1개 |
| 상태 관리 | manifest.json 상태 머신 | 없음 |
| 중간 저장 | S3에 HLS 세그먼트 임시 저장 | /tmp만 사용 |
| 비용 | HarvestJob + MediaConvert 분당 과금 + S3 | Lambda 실행 시간만 |
| 리인코딩 | MediaConvert에서 자유롭게 가능 | -c copy (무손실) 또는 리인코딩 선택 |
| 최대 클립 길이 | 제한 없음 | Lambda 15분 타임아웃 |
| 인프라 관리 | 완전 관리형 | ffmpeg Layer 관리 필요 |
| 에러 처리 | AWS 서비스 수준 재시도 | 직접 구현 |
| **보안** | **IAM 기반, 엔드포인트 Public 불필요** | **엔드포인트 Public 필요 또는 인증 헤더 구성** |

## HarvestJob의 최대 장점: 보안

```
ffmpeg: Lambda → (HTTPS) → MediaPackage 엔드포인트 (Public이어야 함)
HarvestJob: API 호출 → (AWS 서비스 내부) → MediaPackage → S3 (IAM 기반)
```

프로덕션에서 엔드포인트를 Public으로 열 수 없는 경우 HarvestJob이 필수.
이 워크샵은 Public policy(Principal: "*")라 ffmpeg 방식도 가능.

## MediaConvert는 타임시프트 URL 직접 읽기 불가

MediaConvert의 HTTP(S) 입력 제약:
1. **URL에 쿼리 파라미터 포함 불가** — `?start=&end=` 사용 불가
2. **EXT-X-ENDLIST 필수** — 라이브 매니페스트는 이 태그 없음
3. **인증 불가** — HTTP(S) 서버가 인증 없어야 함
4. **EXT-X-PROGRAM-DATE-TIME 무시** — 시간 기반 정확한 클리핑 보장 안 됨

→ 따라서 HarvestJob 없이 MediaConvert만으로는 타임시프트 URL 직접 처리 불가
→ ffmpeg는 위 제약이 모두 해당 없음

## 선택 가이드

| 상황 | 추천 |
|------|------|
| 짧은 클립 (수 초~수 분), 빠른 응답 필요 | 타임시프트 + ffmpeg |
| 긴 영상 (수십 분~수 시간) | HarvestJob |
| 복잡한 리인코딩 (해상도/코덱/DRM 변환) | HarvestJob + MediaConvert |
| 엔드포인트 Public 불가 (보안 중요) | HarvestJob |
| 비용 최소화 | 타임시프트 + ffmpeg |
| 인프라 관리 최소화 | HarvestJob |

## 참조: 방법 B (타임시프트 + ffmpeg + 외부 AI)

사용자가 공유한 아키텍처 패턴. Elemental Inference 대신 외부 AI(TwelveLabs)를 사용하는 자체 분석 파이프라인.

```
MediaLive → MediaPackage (타임시프트 24h)
    ↑
Step Functions (10초 Wait 루프)
    → Lambda + ffmpeg
        → ?start=T&end=T+10 → MP4 추출
        → S3 업로드 + 썸네일 생성
        → TwelveLabs API 호출
```

핵심:
- 이전 end를 다음 start로 전달 (누락/중복 방지)
- `ffmpeg -t 10 -c copy` (10초만 읽어 자동 종료)
- Elemental Inference가 지원하지 않는 콘텐츠에 커스텀 AI 적용 가능
