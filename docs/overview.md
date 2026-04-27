# 프로젝트 개요

## 프로젝트 설명

AWS Elemental Inference Workshop Player.
농구 라이브 스트리밍 + AI 하이라이트 자동 감지 + 하이라이트 릴 생성.

## 파일 구조

```
player/
  player.html                  # 메인 플레이어 (3개 탭: Source, Side-by-Side, Highlights)
  setup.html                   # 워크샵 설정 페이지 (signed URL 입력)
  cloudformation_stack.yaml    # CDK로 생성된 CloudFormation (40+ 리소스, JSON)
  docs/
    overview.md                # 이 파일
    architecture.md            # 백엔드 파이프라인 전체 구조
    frontend.md                # 프론트엔드 리버스엔지니어링
    api-reference.md           # API 엔드포인트 및 데이터 포맷
    alternatives.md            # HarvestJob vs 타임시프트+ffmpeg 비교
```

## 사용자 진입 흐름

1. CloudFormation 스택 배포 → 모든 리소스 생성
2. Stack Output의 `SetupUrl`에 모든 쿼리 파라미터 포함: `horizontal`, `vertical`, `ws`, `api`
3. 사용자가 SetupUrl 접속 → Workshop Studio signed URL 붙여넣기 → `POST /setup`으로 player.html을 S3에 저장
4. `player.html?horizontal=...&vertical=...&ws=...&api=...`로 리다이렉트

## 기술 스택

- **프론트엔드**: 순수 HTML/CSS/JS, hls.js, WebSocket, localStorage
- **백엔드**: API Gateway V2 (HTTP + WebSocket), Lambda (Python 3.12), DynamoDB
- **미디어**: MediaConnect, MediaLive, MediaPackage V2 (CMAF), Elemental Inference
- **처리**: MediaPackage V2 HarvestJob, MediaConvert
- **호스팅**: S3 + CloudFront (OAC)
- **IaC**: CDK 생성 CloudFormation (JSON)
