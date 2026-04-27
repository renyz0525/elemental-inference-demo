# 백엔드 아키텍처

## 전체 파이프라인

```
중앙 워크샵 계정 (Entitlement)
    |
    v
MediaConnect Flow ("workshop-receiver", RTP, port 5001)
    |  FlowSourceConfig Lambda (EventBridge 1분 주기)
    |  - entitlement 자동 감지, flow source 업데이트, flow 시작
    |
    v
MediaLive Input (MEDIACONNECT 타입)
    |
    v
MediaLive Channel ("workshop-channel", SINGLE_PIPELINE)
    |
    +---> Output Group: mediapackage-horizontal (16:9)
    |       5개 렌더링: 720p/6M, 540p/4M, 480p/2M, 360p/1M, 240p/500K
    |
    +---> Output Group: mediapackage-vertical (9:16, Elemental Inference Smart Crop)
    |       5개 렌더링: 720p/6M, 540p/4M, 480p/2M, 360p/1M, 240p/500K
    |
    +---> Elemental Inference (채널에 연결)
            |
            +-- Smart Crop: 프레임별 ROI 중심점 좌표 → MediaLive가 세로 출력에 적용
            |
            +-- Event Clipping: 농구 이벤트 감지 → EventBridge
                    |
                    v
              EventBridge ("Clip Metadata Generated", source: aws.elemental-inference)
                    |
                    v
              HighlightIngest Lambda
                    |
                    +---> DynamoDB (HighlightsTable) - 이벤트 저장
                    +---> WebSocket 브로드캐스트 → 모든 연결된 클라이언트
                              |
                              v
                         player.html (Highlights 탭)
```

## MediaLive 인코딩 설정 (전체 렌더링 공통)

- 코덱: H.264
- 레이트 컨트롤: QVBR, QvbrQualityLevel=7
- GOP: 1초, B-frames 3개, CABAC
- 프레임레이트: 59.94fps (720p~480p), 29.97fps (360p~240p)
- 프로파일: HIGH (720p), MAIN (나머지)
- 기능: SceneChangeDetect, SpatialAq, TemporalAq, FlickerAq
- 오디오: 없음 (플레이어에서 muted)

## MediaPackage V2 설정

- 채널 그룹: `nab-workshop`
- 채널: `workshop-horizontal`, `workshop-vertical`
- 컨테이너: CMAF
- 세그먼트: **1초**
- 매니페스트 윈도우: 120초
- ProgramDateTimeInterval: 1초
- **타임시프트 윈도우: 86400초 (24시간)** — 타임시프트 재생 및 HarvestJob의 기반
- 엔드포인트 정책: Public (Principal: "*") + mediapackagev2.amazonaws.com의 HarvestObject 허용

## Elemental Inference 이벤트 포맷

소스: `aws.elemental-inference`
상세 유형: `Clip Metadata Generated`

```json
{
  "detail": {
    "timescale": 90000,
    "startPts": 159574109479500,
    "endPts": 159574109560500,
    "description": "",
    "tags": ["twopointer"]
  }
}
```

PTS → epoch 변환: `epoch초 = pts / timescale`

지원 태그 (농구): `twopointer`, `threepointer`, `dunk`, `celebration`, `foul`, `block`

## DynamoDB 테이블

### ConnectionsTable
- PK: `connectionId` (String)
- 과금: PAY_PER_REQUEST
- 용도: 활성 WebSocket 연결 추적

### HighlightsTable
- PK: `id` (String, UUID)
- 과금: PAY_PER_REQUEST
- 아이템 스키마:
  ```
  id, feedArn, startPts, endPts, timescale, tags[],
  timestamp (ISO8601), startEpoch (int), endEpoch (int),
  duration (Decimal), rawEvent (전체 EventBridge 이벤트)
  ```

## S3 버킷

### SiteBucket
- 호스팅: setup.html, player.html
- 접근: CloudFront OAC만 허용
- 암호화: AES256

### ReelBucket
- 저장: HarvestJob 출력 (HLS 세그먼트) + MediaConvert 출력 (MP4)
- 접근: mediapackagev2.amazonaws.com (PutObject) + Lambda 역할
- CORS: GET, Origin *
- 구조:
  ```
  reels/{reelId}/
    manifest.json              # 상태 머신: HARVESTING → TRANSCODING → COMPLETE | ERROR
    clip_0/index.m3u8          # HarvestJob 출력 (클립별)
    clip_1/index.m3u8
    index_reel.mp4             # MediaConvert 최종 출력
  ```

## 하이라이트 릴 생성 파이프라인 (현재: HarvestJob + MediaConvert)

```
POST /reel (클립 목록) → CreateReel Lambda
  |
  +-- 각 클립: MediaPackage V2 create_harvest_job()
  |     ChannelGroup: nab-workshop
  |     ChannelName: workshop-horizontal
  |     EndpointName: hls-horizontal
  |     StartTime/EndTime: epoch에서 변환한 UTC datetime
  |     Destination: s3://ReelBucket/reels/{reelId}/clip_{i}/
  |
  +-- manifest.json 저장 (status: HARVESTING)
  |
  v
GET /reel/{jobId} (5초 간격 폴링) → GetReel Lambda
  |
  Phase 1 - HARVESTING:
  |   각 harvest job 상태 확인 (get_harvest_job)
  |   전부 COMPLETED → Phase 2로 전환
  |
  Phase 2 - TRANSCODING:
  |   MediaConvert job 생성
  |     입력: 각 clip의 index.m3u8
  |     출력: MP4, H.264 QVBR 6Mbps, 1280x720, AAC 192k
  |     저장: s3://ReelBucket/reels/{reelId}/
  |   manifest.json 업데이트 (status: TRANSCODING, mcJobId)
  |
  Phase 3 - COMPLETE:
      MediaConvert 완료 → manifest.json 업데이트
      S3 presigned URL 생성 (1시간 유효)
      반환: {status: "COMPLETE", url: "..."}
```

## IAM 역할 요약

| 역할 | 서비스 | 주요 권한 |
|------|--------|-----------|
| MediaLiveRole | medialive | MediaConnect, MediaPackageV2, CloudWatch Logs, Elemental Inference, S3 |
| FlowSourceConfigServiceRole | lambda | MediaConnect (DescribeFlow, UpdateFlowSource, StartFlow, ListEntitlements) |
| WsConnectServiceRole | lambda | ConnectionsTable 쓰기 |
| WsDisconnectServiceRole | lambda | ConnectionsTable 삭제 |
| HighlightIngestServiceRole | lambda | HighlightsTable 쓰기, ConnectionsTable 읽기/쓰기, WebSocket ManageConnections |
| GetHighlightsServiceRole | lambda | HighlightsTable 읽기 |
| SetupFnServiceRole | lambda | SiteBucket 쓰기, CloudFront Invalidation |
| CopyAssetsServiceRole | lambda | SiteBucket 쓰기 |
| CreateReelServiceRole | lambda | MediaConvert, MediaPackageV2 HarvestJob, S3, IAM PassRole |
| GetReelServiceRole | lambda | MediaConvert, MediaPackageV2 GetHarvestJob, S3, IAM PassRole |
| MediaConvertRole | mediaconvert | ReelBucket S3 읽기/쓰기 |

## CloudFront 배포

- 오리진: SiteBucket (OAC, sigv4)
- 기본 루트 오브젝트: setup.html
- 캐시 정책: CachingOptimized
- HTTP/2, IPv6, HTTPS 리다이렉트

## Stack Outputs

| 출력 | 값 |
|------|-----|
| SetupUrl | 모든 쿼리 파라미터 포함된 전체 URL (horizontal, vertical, ws, api) |
| CloudFrontUrl | https://{distribution}.cloudfront.net |
| HorizontalEndpointUrl | MediaPackage V2 HLS 매니페스트 URL (16:9) |
| VerticalEndpointUrl | MediaPackage V2 HLS 매니페스트 URL (9:16) |
| HighlightsWebSocketUrl | wss://{api-id}.execute-api.{region}.amazonaws.com/live |
| HighlightsApiUrl | https://{api-id}.execute-api.{region}.amazonaws.com/ |
| HighlightIngestFnArn | EventBridge 타겟용 Lambda ARN |
| HighlightIngestFnName | EventBridge 타겟용 Lambda 이름 |
| MediaLiveChannelId | MediaLive 채널 ID |
| MediaConnectFlowArn | MediaConnect Flow ARN |
