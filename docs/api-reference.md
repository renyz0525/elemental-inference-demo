# API 레퍼런스

## REST API (HTTP API Gateway V2)

베이스 URL: `https://{api-id}.execute-api.{region}.amazonaws.com/`
CORS: AllowOrigins=*, AllowMethods=GET/POST, AllowHeaders=*

---

### GET /events

하이라이트 이벤트 목록 조회.

**쿼리 파라미터:**
| 파라미터 | 필수 | 설명 |
|----------|------|------|
| cursor | N | 페이지네이션 커서 (이전 응답의 nextCursor) |

**응답 (200):**
```json
{
  "items": [
    {
      "id": "uuid",
      "feedArn": "arn:aws:elemental-inference:...",
      "startPts": 159574109479500,
      "endPts": 159574109560500,
      "timescale": 90000,
      "tags": ["twopointer"],
      "timestamp": "2026-04-20T12:01:00.000Z",
      "startEpoch": 1773045660,
      "endEpoch": 1773045663,
      "duration": 3.0,
      "rawEvent": { ... }
    }
  ],
  "nextCursor": "{\"id\": {\"S\": \"...\"}}"
}
```

**백엔드:** GetHighlights Lambda → DynamoDB Scan (Limit 200, timestamp 역순 정렬)

---

### POST /setup

Workshop Studio signed URL에서 player.html을 가져와 S3에 저장.

**요청:**
```json
{
  "url": "https://static.us-east-1.prod.workshops.aws/{guid}/static/player.html?..."
}
```

**URL 검증 패턴:** `^https://static\..*\.workshops\.aws/[a-f0-9-]+/static/player\.html`

**응답 (200):**
```json
{ "ok": true }
```

**백엔드:** SetupFn Lambda → urlopen(url) → S3 PutObject (player.html, no-cache) → CloudFront Invalidation (/player.html)

---

### POST /reel

하이라이트 릴 생성 요청.

**요청:**
```json
[
  { "start": 1773045658, "end": 1773045665, "tag": "twopointer", "duration": 3.0 },
  { "start": 1773046100, "end": 1773046110, "tag": "dunk", "duration": 5.5 }
]
```

참고: start/end에는 프론트엔드가 CLIP_PAD(2초)를 적용하여 전송

**응답 (200):**
```json
{ "reelId": "a1b2c3d4" }
```

**백엔드:** CreateReel Lambda
1. 각 클립별 MediaPackage V2 HarvestJob 생성
2. manifest.json을 S3에 저장 (status: HARVESTING)
3. reelId 반환

---

### GET /reel/{jobId}

릴 생성 상태 확인 (폴링용).

**경로 파라미터:**
| 파라미터 | 설명 |
|----------|------|
| jobId | POST /reel에서 받은 reelId |

**응답 (200):**

진행 중:
```json
{ "status": "HARVESTING" }
```
또는:
```json
{ "status": "TRANSCODING" }
```

완료:
```json
{
  "status": "COMPLETE",
  "url": "https://s3.amazonaws.com/...presigned..."
}
```

실패:
```json
{ "status": "ERROR" }
```

**백엔드:** GetReel Lambda
- HARVESTING: 각 HarvestJob 상태 확인, 전부 COMPLETED이면 MediaConvert job 생성 → TRANSCODING
- TRANSCODING: MediaConvert job 상태 확인, COMPLETE이면 presigned URL 생성 (1시간 유효)
- 상태 변경 시 manifest.json 업데이트

---

## WebSocket API (API Gateway V2 WebSocket)

엔드포인트: `wss://{api-id}.execute-api.{region}.amazonaws.com/live`
라우트 선택: `$request.body.action`

---

### $connect

클라이언트 연결 시 호출.

**백엔드:** WsConnect Lambda → DynamoDB ConnectionsTable에 `{connectionId}` 저장

---

### $disconnect

클라이언트 연결 해제 시 호출.

**백엔드:** WsDisconnect Lambda → DynamoDB ConnectionsTable에서 `{connectionId}` 삭제

---

### 서버 → 클라이언트 메시지 (브로드캐스트)

Elemental Inference 이벤트 발생 시 HighlightIngest Lambda가 모든 연결에 전송.

**메시지 포맷:**
```json
{
  "id": "uuid",
  "feedArn": "arn:aws:elemental-inference:...",
  "startPts": 159574109479500,
  "endPts": 159574109560500,
  "timescale": 90000,
  "tags": ["dunk"],
  "timestamp": "2026-04-20T12:05:30.000Z",
  "startEpoch": 1773045930,
  "endEpoch": 1773045935,
  "duration": 5.0,
  "rawEvent": { ... }
}
```

**트리거 흐름:**
```
Elemental Inference → EventBridge → HighlightIngest Lambda
  → DynamoDB 저장
  → ConnectionsTable 전체 스캔
  → 각 connectionId에 post_to_connection()
  → GoneException 발생 시 해당 connection 삭제
```

---

## Lambda 함수 요약

| Lambda | 런타임 | 타임아웃 | 트리거 | 역할 |
|--------|--------|----------|--------|------|
| FlowSourceConfig | Python 3.12 | 30초 | EventBridge (1분 주기) | MediaConnect 자동 설정 |
| WsConnect | Python 3.12 | 5초 | WebSocket $connect | 연결 등록 |
| WsDisconnect | Python 3.12 | 5초 | WebSocket $disconnect | 연결 삭제 |
| HighlightIngest | Python 3.12 | 30초 | EventBridge (Elemental Inference) | 이벤트 저장 + 브로드캐스트 |
| GetHighlights | Python 3.12 | 10초 | HTTP GET /events | 이벤트 목록 조회 |
| SetupFn | Python 3.12 | 60초 | HTTP POST /setup | player.html 설정 |
| CopyAssets | Python 3.12 | 60초 | CloudFormation Custom Resource | setup.html 배포 |
| CreateReel | Python 3.12 | 60초 | HTTP POST /reel | HarvestJob 생성 |
| GetReel | Python 3.12 | 30초 | HTTP GET /reel/{jobId} | 릴 상태 확인 |
