# AWS Elemental Inference Demo

라이브 스트림에서 AWS Elemental Inference가 하이라이트 장면(예: 3점슛, 덩크)을 자동 감지하고, 브라우저에서 실시간으로 확인한 뒤 원하는 장면만 골라 하이라이트 릴을 생성·다운로드하는 엔드투엔드 데모.

## 전체 흐름

```
Encoder (ffmpeg / OBS)
     │ RTP
     ▼
MediaConnect ─► MediaLive ─► MediaPackage V2 ─► 브라우저 (CloudFront + player.html)
                              │
                              ▼
                    Elemental Inference
                              │ EventBridge
                              ▼
                    HighlightIngest Lambda ─► DynamoDB
                                            └─► WebSocket (실시간 푸시)

릴 생성: 브라우저 → POST /reel → Harvest Job + MediaConvert → S3 MP4 다운로드
```

## 저장소 구성

```
.
├── cloudformation_stack.yaml   # 모든 AWS 리소스 IaC
├── player.html                  # 프론트엔드 (hls.js + WebSocket)
└── lambda/                      # 각 Lambda 소스 (CFN에 인라인 복사됨)
```

## 사전 요구 사항

- AWS CLI (자격증명 설정 완료)
- `us-east-1` 리전 사용 가능
- ffmpeg 또는 OBS (테스트 스트림 송출용)

## 1. 배포

템플릿이 51KB를 초과하므로 스테이징 버킷이 필요합니다.

```bash
DEPLOY_BUCKET="cfn-deploy-$(aws sts get-caller-identity --query Account --output text)-us-east-1"
aws s3api create-bucket --bucket "$DEPLOY_BUCKET" --region us-east-1

aws cloudformation deploy \
  --template-file cloudformation_stack.yaml \
  --stack-name ei-demo \
  --region us-east-1 \
  --s3-bucket "$DEPLOY_BUCKET" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides SourceCidr=$(curl -s ifconfig.me)/32
```

배포에 약 10분 소요됩니다.

## 2. 배포 후 설정

```bash
# (1) player.html을 SiteBucket에 업로드
BUCKET=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='SiteBucketName'].OutputValue" --output text)
aws s3 cp player.html s3://$BUCKET/player.html \
  --content-type text/html --cache-control no-cache

# (2) MediaConnect + MediaLive 시작 (생성 직후 모두 정지 상태)
FLOW_ARN=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectFlowArn'].OutputValue" --output text)
CHANNEL_ID=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaLiveChannelId'].OutputValue" --output text)

aws mediaconnect start-flow --flow-arn "$FLOW_ARN"
aws medialive start-channel --channel-id "$CHANNEL_ID"

# (3) 플레이어 URL 확인
aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='PlayerUrl'].OutputValue" --output text
```

## 3. Elemental Inference 연결

템플릿은 EventBridge 규칙만 만들어 둡니다. **Inference 프로세서 생성 및 MediaLive 채널 연결은 콘솔 또는 SDK로 직접** 해야 합니다. 연결 후 `aws.elemental-inference / Clip Metadata Generated` 이벤트가 들어오면 자동으로 DynamoDB에 저장되고 브라우저에 푸시됩니다.

## 4. 테스트 스트림 송출 (ffmpeg)

```bash
# 송출 대상 주소 확인
INGEST_IP=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectIngestIp'].OutputValue" --output text)
INGEST_PORT=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectIngestPort'].OutputValue" --output text)

# H.264 + AAC MP4를 그대로 송출 (가장 빠름)
ffmpeg -re -stream_loop -1 -i your-video.mp4 \
  -c:v copy -c:a copy -bsf:v h264_mp4toannexb \
  -f rtp_mpegts -pkt_size 1316 \
  "rtp://$INGEST_IP:$INGEST_PORT?pkt_size=1316"
```

소스가 H.264/AAC가 아니거나 copy가 실패하면 재인코딩:

```bash
ffmpeg -re -stream_loop -1 -i your-video.mp4 \
  -c:v libx264 -preset veryfast -tune zerolatency -profile:v main -pix_fmt yuv420p \
  -b:v 5M -maxrate 5M -bufsize 10M -g 60 -keyint_min 60 -sc_threshold 0 \
  -c:a aac -b:a 128k -ar 48000 -ac 2 \
  -f rtp_mpegts -pkt_size 1316 \
  "rtp://$INGEST_IP:$INGEST_PORT?pkt_size=1316"
```

## 5. 데모 종료 시 반드시 정지

MediaLive가 시간당 요금이 발생하므로 **사용하지 않을 때는 반드시 정지**하세요.

```bash
aws medialive stop-channel --channel-id "$CHANNEL_ID"
aws mediaconnect stop-flow --flow-arn "$FLOW_ARN"
```

## 6. 완전 삭제

```bash
# S3 버킷 비우기
aws s3 rm s3://$BUCKET --recursive
REEL_BUCKET=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='ReelBucketName'].OutputValue" --output text 2>/dev/null || echo "")
[ -n "$REEL_BUCKET" ] && aws s3 rm s3://$REEL_BUCKET --recursive

# 스택 삭제
aws cloudformation delete-stack --stack-name ei-demo
```

## 파라미터

| 파라미터 | 기본값 | 설명 |
|---|---|---|
| `SourceCidr` | `0.0.0.0/0` | MediaConnect 푸시 허용 CIDR. 프로덕션에서는 반드시 좁히세요. |
| `SourcePort` | `5001` | 송출 포트 |
| `SourceProtocol` | `rtp` | `rtp` / `rtp-fec` / `srt-listener` / `zixi-push` |
| `SiteBucketName` | `elemental-inference-ryzdemo-front` | 전역 유일 이름 |
| `ReelBucketName` | `elemental-inference-ryzdemo-bucket` | 전역 유일 이름 |

## 비용 참고

| 리소스 | 대략적 비용 |
|---|---|
| MediaLive HD SINGLE_PIPELINE | 시간당 ~$1.70 (RUNNING 중) |
| MediaConnect Flow | 시간당 ~$0.02 + 전송량 |
| MediaPackage / CloudFront / S3 | 전송량 및 용량 기반, 데모 규모에서는 소액 |
| DynamoDB / Lambda / API Gateway | 데모 규모에서는 거의 무시 가능 |

## 문제 해결

- **브라우저에서 영상이 안 나옴** → MediaLive 채널이 `RUNNING`인지, ffmpeg가 실제로 송출 중인지 확인
- **하이라이트가 표시 안 됨** → Elemental Inference 프로세서가 MediaLive 채널에 연결됐는지 확인
- **Play 눌렀는데 404** → 24시간 startover 윈도우를 벗어난 과거 시각은 재생 불가

## 라이선스

MIT-0.

---

# AWS Elemental Inference Demo (English)

End-to-end demo that detects highlight moments (e.g. three-pointers, dunks) from a live stream with AWS Elemental Inference, surfaces them in a browser in real time, and lets users generate and download a highlight reel from the moments they pick.

## Pipeline Overview

```
Encoder (ffmpeg / OBS)
     │ RTP
     ▼
MediaConnect ─► MediaLive ─► MediaPackage V2 ─► Browser (CloudFront + player.html)
                              │
                              ▼
                    Elemental Inference
                              │ EventBridge
                              ▼
                    HighlightIngest Lambda ─► DynamoDB
                                            └─► WebSocket (real-time push)

Reel generation: Browser → POST /reel → Harvest Job + MediaConvert → S3 MP4 download
```

## Repository Layout

```
.
├── cloudformation_stack.yaml   # IaC for all AWS resources
├── player.html                  # Frontend (hls.js + WebSocket)
└── lambda/                      # Lambda source (inlined into the CFN template)
```

## Prerequisites

- AWS CLI (with credentials configured)
- Access to the `us-east-1` region
- ffmpeg or OBS (to push a test stream)

## 1. Deploy

The template exceeds the 51 KB inline limit, so a staging bucket is required.

```bash
DEPLOY_BUCKET="cfn-deploy-$(aws sts get-caller-identity --query Account --output text)-us-east-1"
aws s3api create-bucket --bucket "$DEPLOY_BUCKET" --region us-east-1

aws cloudformation deploy \
  --template-file cloudformation_stack.yaml \
  --stack-name ei-demo \
  --region us-east-1 \
  --s3-bucket "$DEPLOY_BUCKET" \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides SourceCidr=$(curl -s ifconfig.me)/32
```

Deployment takes roughly 10 minutes.

## 2. Post-Deploy Setup

```bash
# (1) Upload player.html to the SiteBucket
BUCKET=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='SiteBucketName'].OutputValue" --output text)
aws s3 cp player.html s3://$BUCKET/player.html \
  --content-type text/html --cache-control no-cache

# (2) Start MediaConnect + MediaLive (both are stopped right after creation)
FLOW_ARN=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectFlowArn'].OutputValue" --output text)
CHANNEL_ID=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaLiveChannelId'].OutputValue" --output text)

aws mediaconnect start-flow --flow-arn "$FLOW_ARN"
aws medialive start-channel --channel-id "$CHANNEL_ID"

# (3) Get the player URL
aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='PlayerUrl'].OutputValue" --output text
```

## 3. Wire Up Elemental Inference

The template only creates the EventBridge rule. **Creating the Inference processor and attaching it to the MediaLive channel must be done manually via the console or SDK.** Once connected, `aws.elemental-inference / Clip Metadata Generated` events are automatically stored in DynamoDB and pushed to the browser.

## 4. Push a Test Stream (ffmpeg)

```bash
# Fetch the ingest target
INGEST_IP=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectIngestIp'].OutputValue" --output text)
INGEST_PORT=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectIngestPort'].OutputValue" --output text)

# Stream-copy an H.264 + AAC MP4 (fastest path)
ffmpeg -re -stream_loop -1 -i your-video.mp4 \
  -c:v copy -c:a copy -bsf:v h264_mp4toannexb \
  -f rtp_mpegts -pkt_size 1316 \
  "rtp://$INGEST_IP:$INGEST_PORT?pkt_size=1316"
```

If the source is not H.264/AAC or codec copy fails, re-encode:

```bash
ffmpeg -re -stream_loop -1 -i your-video.mp4 \
  -c:v libx264 -preset veryfast -tune zerolatency -profile:v main -pix_fmt yuv420p \
  -b:v 5M -maxrate 5M -bufsize 10M -g 60 -keyint_min 60 -sc_threshold 0 \
  -c:a aac -b:a 128k -ar 48000 -ac 2 \
  -f rtp_mpegts -pkt_size 1316 \
  "rtp://$INGEST_IP:$INGEST_PORT?pkt_size=1316"
```

## 5. Always Stop When Idle

MediaLive is billed per running hour — **stop it whenever you're not actively demoing.**

```bash
aws medialive stop-channel --channel-id "$CHANNEL_ID"
aws mediaconnect stop-flow --flow-arn "$FLOW_ARN"
```

## 6. Tear Down

```bash
# Empty the S3 buckets
aws s3 rm s3://$BUCKET --recursive
REEL_BUCKET=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='ReelBucketName'].OutputValue" --output text 2>/dev/null || echo "")
[ -n "$REEL_BUCKET" ] && aws s3 rm s3://$REEL_BUCKET --recursive

# Delete the stack
aws cloudformation delete-stack --stack-name ei-demo
```

## Parameters

| Parameter | Default | Notes |
|---|---|---|
| `SourceCidr` | `0.0.0.0/0` | CIDR allowed to push into MediaConnect. Tighten it for production. |
| `SourcePort` | `5001` | Ingest port |
| `SourceProtocol` | `rtp` | `rtp` / `rtp-fec` / `srt-listener` / `zixi-push` |
| `SiteBucketName` | `elemental-inference-ryzdemo-front` | Must be globally unique |
| `ReelBucketName` | `elemental-inference-ryzdemo-bucket` | Must be globally unique |

## Cost Notes

| Resource | Approximate Cost |
|---|---|
| MediaLive HD SINGLE_PIPELINE | ~$1.70 / hour while RUNNING |
| MediaConnect Flow | ~$0.02 / hour + egress |
| MediaPackage / CloudFront / S3 | Usage-based, minimal at demo scale |
| DynamoDB / Lambda / API Gateway | Effectively free at demo scale |

## Troubleshooting

- **No video in the browser** → Check the MediaLive channel is `RUNNING` and ffmpeg is actively pushing
- **No highlight cards appear** → Verify the Elemental Inference processor is attached to the MediaLive channel
- **Play button returns 404** → Times outside the 24-hour startover window cannot be replayed

## License

MIT-0.
