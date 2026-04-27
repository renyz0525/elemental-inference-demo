# 프론트엔드 리버스엔지니어링

## URL 쿼리 파라미터 (player.html)

```javascript
const HORZ = P.get('horizontal') || '';   // 16:9 HLS 매니페스트 URL
const VERT = P.get('vertical') || '';     // 9:16 HLS 매니페스트 URL
const WS_URL = P.get('ws') || '';         // WebSocket 엔드포인트 (wss://...)
const API_URL = P.get('api') || '';       // REST API 베이스 URL
```

## 3개 탭 구조

### 탭 0: Source (📡)

- `#p0`, 비디오: `#v0`
- 기능: HORZ URL의 라이브 HLS 스트리밍 재생
- 초기화: 페이지 로드 시 즉시 `attachHls(v0, HORZ)` (line 257)
- 클릭으로 play/pause 토글
- play overlay: 최초 클릭 시 재생 시작 후 숨김

### 탭 1: Side-by-Side (◫)

- `#p1`, 비디오: `#v1h` (가로), `#v1v` (세로, aspect-ratio: 10/16)
- 기능: 가로(16:9) + 세로(9:16 Smart Crop) 영상 나란히 비교
- **Lazy 초기화**: 탭 1 최초 클릭 시에만 HLS 연결 (line 603)
- **동기화** (`syncPlayers`, line 282-289):
  - play/pause 이벤트 상호 바인딩
  - seeked 이벤트: 0.3초 이상 차이 나면 강제 동기화
  - 500ms 폴링: drift 0.3초 이상이면 보정
  - `syncing` 플래그로 이벤트 루프 무한 반복 방지

### 탭 2: Highlights (⚡)

- `#p2`, 비디오: `#v2` (클립 재생용)
- **Lazy 초기화**: 탭 2 최초 클릭 시 WebSocket 연결 + REST API 로드 + reel 작업 복원 (line 604-608)
- 좌측: 클립 플레이어 + 진행바 + WebSocket 상태
- 우측: Key Moments 목록 (필터, 북마크, 재생 버튼)

## HLS 플레이어 (`attachHls`, line 236-254)

```javascript
const h = new Hls({
  enableWorker: true,
  lowLatencyMode: false,
  manifestLoadingMaxRetry: 2,
  manifestLoadingRetryDelay: 2000
});
```

- fatal error: HLS destroy 후 5초 뒤 재생성
- `bufferStalledError`: `recoverMediaError()` 호출
- Safari fallback: `video.src = url` 직접 설정

## Stall Detector (line 260-276)

3초 간격으로 `v0`, `v1h`, `v1v`의 `currentTime` 감시.

```
동일 시간 3회 연속 (약 9초 stall) → HLS destroy + 재연결
재연결 중 reconnect-overlay 표시 (스피너)
MANIFEST_PARSED 이벤트 → overlay 제거
```

## 클립 재생 (`playClip`, line 301-362)

```javascript
playClip(startEpoch, endEpoch, noPad)
```

- **MediaPackage 타임시프트 URL 구성**: `HORZ + ?start={startEpoch-2}&end={endEpoch+2}`
- `CLIP_PAD = 2` (전후 2초 여유)
- `noPad=true`이면 패딩 없음 (릴 프리뷰 시)
- HLS로 해당 구간 로드 → `canplay` 이벤트 → 재생 시작
- 진행바: 250ms 간격 업데이트 (clipHead, clipTimeLeft, clipTimeRight)
- 하이라이트 구간 시각화: `clipRange` (색상은 태그별)
- 15초 타임아웃: canplay 안 오면 강제 로딩 UI 해제

## 태그 시스템

```javascript
const TAG_COLORS = {
  twopointer: '#da3633', threepointer: '#d29922', dunk: '#8957e5',
  celebration: '#3fb950', foul: '#db6d28', block: '#39d2c0'
};
const TAG_LABELS = { twopointer: '2P', threepointer: '3P' };
```

- 새 태그 발견 시 자동으로 필터 버튼 생성 (`addHighlight`, line 409-419)
- 필터: All Tags + 개별 태그 토글 (다중 선택)
- 모멘트 필터: All / Bookmarked

## 북마크

- localStorage 키: `hl_bookmarks` (Set → JSON 배열)
- 북마크 토글: `toggleBookmark(id)` → 카드에 ★ 표시
- 북마크된 클립으로 릴 생성 가능

## 하이라이트 릴 UI

### 프리뷰 (`previewReel`, line 496-509)
- 북마크된 클립을 startEpoch 순 정렬
- 태그, 길이, 시간 표시
- 총 소요 시간 계산 (+3초 여유)

### 릴 재생 프리뷰 (`previewReelPlayback`, line 514-537)
- 북마크 클립을 순서대로 재생
- `v2.onended`로 자동 다음 클립 전환
- 레이블: `[1/3] 2P · 3.5s`

### 릴 제출 (`submitReel`, line 544-562)
- `POST {API_URL}/reel` 호출
- body: `[{start, end, tag, duration}, ...]` (CLIP_PAD 적용)
- 응답에서 `reelId` 수신

### 릴 상태 폴링 (`pollReel`, line 579-588)
- `GET {API_URL}/reel/{reelId}` (5초 간격)
- 상태: HARVESTING → TRANSCODING → COMPLETE | ERROR
- COMPLETE 시 다운로드 링크 표시

### 릴 작업 복원 (`restoreReelJob`, line 590-598)
- localStorage 키: `hl_reel` (jobId, status, url, timestamp)
- 페이지 새로고침 후에도 진행 중인 작업 복원
- COMPLETE/ERROR가 아니면 폴링 재개

## WebSocket 연결 (`connectWs`, line 466-472)

```javascript
ws = new WebSocket(WS_URL);
ws.onmessage = e => addHighlight(JSON.parse(e.data));
```

- Lazy 연결: Highlights 탭 최초 진입 시에만
- 재연결: exponential backoff (초기 1초, ×1.5, 최대 10초)
- 상태 표시: 좌하단 dot (green=connected, red=disconnected)

## REST API 호출

### 하이라이트 목록 (`loadHighlights`, line 476-488)
```
GET {API_URL}/events[?cursor=...]
→ {items: [...], nextCursor: "..."}
```
- cursor 기반 페이지네이션
- nextCursor 있으면 "Load More" 버튼 표시
- 응답 items를 역순(reverse)으로 addHighlight

### API 응답 파싱 (`parseApiResponse`, line 490-494)
- API Gateway Lambda proxy 응답 구조 처리
- `{body: "{...}"}` → 이중 JSON 파싱

## 이벤트 상세 모달 (`showEvent`, line 439-443)

- 카드의 `i` 버튼 클릭 시 모달 표시
- JSON 포맷: startEpoch, endEpoch, duration, tags, timestamp, rawEvent

## CSS 테마

- 다크 테마 (GitHub 스타일)
- 배경: #0d1117, 카드: #161b22, 보더: #21262d
- 액센트: #58a6ff (파랑), #1f6feb (진한 파랑)
- 폰트: Inter, -apple-system
