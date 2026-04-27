# AWS Elemental Inference Demo

End-to-end demo showing AWS Elemental Inference detecting "highlights" (e.g. basketball three-pointers, dunks) from a live stream, with a browser player that surfaces those highlights in real time and lets users generate a downloadable highlight reel.

## Architecture

```
 Encoder (ffmpeg / OBS / Elemental Link)
        │  RTP push
        ▼
 MediaConnect Flow (workshop-receiver)
        │
        ▼
 MediaLive Channel (ABR, SINGLE_PIPELINE)
        ├── Horizontal output (16:9, 5 renditions)
        └── Vertical output  (9:16 SMART_CROP, 5 renditions)
        │
        ▼
 MediaPackage V2 (ChannelGroup: nab-workshop)
        ├── workshop-horizontal / hls-horizontal
        └── workshop-vertical   / hls-vertical
        │              ↑ 24h startover window
        ▼              │
 Elemental Inference   │   MediaPackage HarvestJob (for reel generation)
        │              │              ↓
        │ "Clip         ReelBucket (S3)
        │  Metadata     ├── reels/<id>/manifest.json
        │  Generated"   ├── reels/<id>/clip_N/index.m3u8
        │  event        └── reels/<id>/index_reel.mp4  ← MediaConvert output
        ▼
 EventBridge rule  ─►  HighlightIngest Lambda
                             ├─► DynamoDB (HighlightsTable)
                             └─► WebSocket broadcast (all live connections)

 Browser (CloudFront → S3 SiteBucket / player.html)
  ├── Source tab       : HLS live (horizontal)
  ├── Side-by-Side tab : HLS live (vertical / 9:16 SMART_CROP)
  └── Highlights tab
        ├── WebSocket → real-time highlight cards
        ├── GET /events → DDB-backed history
        ├── ▶ Play      → MediaPackage startover playback (no S3 writes)
        └── ✅ Submit    → POST /reel → Harvest + MediaConvert → downloadable mp4
```

## Repository layout

```
.
├── cloudformation_stack.yaml   # Single-stack IaC for all AWS resources
├── player.html                 # Static web player (hls.js + WebSocket)
├── lambda/                     # Python source of each Lambda (CDK-generated, for reference)
│   ├── HighlightIngest1F9A5B2F/
│   ├── CreateReelEE43CF4A/
│   ├── GetReelEC55D036/
│   ├── GetHighlightsC4ABAF28/
│   ├── WsConnect41AA3906/
│   └── WsDisconnect817EF55B/
└── docs/                       # Design notes (architecture, API, alternatives)
    ├── overview.md
    ├── architecture.md
    ├── frontend.md
    ├── api-reference.md
    └── alternatives.md
```

> The CloudFormation template embeds Lambda code inline (`ZipFile`); the `lambda/` directory is kept for readability and side-by-side diffing.

## What gets deployed

60 resources total, grouped by purpose:

| Purpose | Resources |
|---|---|
| Media ingest / encoding | MediaConnect Flow, MediaLive Input, MediaLive Channel |
| Media packaging | MediaPackageV2 ChannelGroup, 2× Channel, 2× OriginEndpoint, 2× OriginEndpointPolicy |
| Highlights ingest | EventBridge Rule, HighlightIngest Lambda |
| Storage | 2× DynamoDB tables (Highlights / Connections), 2× S3 buckets (SiteBucket / ReelBucket) |
| API layer | HTTP API (3 routes), WebSocket API (2 routes), 6 Lambdas, stages, integrations |
| Reel generation | CreateReel Lambda, GetReel Lambda, MediaConvert service role |
| Frontend hosting | CloudFront Distribution, OriginAccessControl, S3 BucketPolicy |

## Parameters

| Parameter | Default | Notes |
|---|---|---|
| `SourceCidr` | `0.0.0.0/0` | CIDR allowed to push into MediaConnect. Tighten for production. |
| `SourcePort` | `5001` | Ingest port. |
| `SourceProtocol` | `rtp` | `rtp` \| `rtp-fec` \| `srt-listener` \| `zixi-push` |
| `SiteBucketName` | `elemental-inference-ryzdemo-front` | Must be globally unique. |
| `ReelBucketName` | `elemental-inference-ryzdemo-bucket` | Must be globally unique. |

## Deploy

Template exceeds the 51,200-byte inline limit, so a staging S3 bucket is required.

```bash
DEPLOY_BUCKET="cfn-deploy-$(aws sts get-caller-identity --query Account --output text)-us-east-1"
aws s3api create-bucket --bucket "$DEPLOY_BUCKET" --region us-east-1

aws cloudformation deploy \
  --template-file cloudformation_stack.yaml \
  --stack-name ei-demo \
  --region us-east-1 \
  --s3-bucket "$DEPLOY_BUCKET" \
  --s3-prefix ei-demo \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    SourceCidr=$(curl -s ifconfig.me)/32 \
    SourceProtocol=rtp \
    SourcePort=5001
```

## Post-deploy steps

```bash
# 1. Upload player.html to the SiteBucket (template no longer auto-copies it)
BUCKET=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='SiteBucketName'].OutputValue" --output text)

aws s3 cp player.html s3://$BUCKET/player.html \
  --content-type text/html --cache-control no-cache

# 2. Start MediaConnect + MediaLive (both are IDLE/STANDBY after create)
FLOW_ARN=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectFlowArn'].OutputValue" --output text)
CHANNEL_ID=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaLiveChannelId'].OutputValue" --output text)

aws mediaconnect start-flow --flow-arn "$FLOW_ARN"
aws medialive start-channel --channel-id "$CHANNEL_ID"

# 3. Open the player
aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='PlayerUrl'].OutputValue" --output text
```

## Pushing a test stream with ffmpeg

If your source is already H.264 + AAC (most mp4 files), stream-copy is enough:

```bash
INGEST_IP=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectIngestIp'].OutputValue" --output text)
INGEST_PORT=$(aws cloudformation describe-stacks --stack-name ei-demo \
  --query "Stacks[0].Outputs[?OutputKey=='MediaConnectIngestPort'].OutputValue" --output text)

ffmpeg -re -stream_loop -1 -i your-video.mp4 \
  -c:v copy -c:a copy \
  -bsf:v h264_mp4toannexb \
  -f rtp_mpegts -pkt_size 1316 \
  "rtp://$INGEST_IP:$INGEST_PORT?pkt_size=1316"
```

Note: the MediaConnect Source is a push-type source; nothing flows until you start pushing.

## Elemental Inference wiring

The stack provisions an EventBridge rule that routes `aws.elemental-inference / Clip Metadata Generated` events to the `HighlightIngest` Lambda. Creating the Inference processor and attaching it to the MediaLive channel is **out of scope** for the template; do it via console or SDK.

Event shape consumed by `HighlightIngest`:

```json
{
  "source": "aws.elemental-inference",
  "detail-type": "Clip Metadata Generated",
  "resources": ["arn:aws:elemental-inference:...:feed/..."],
  "detail": {
    "timescale": 90000,
    "startPts": 159952849701645,
    "endPts":   159952849955398,
    "tags": ["threepointer"]
  }
}
```

`HighlightIngest` converts `startPts/endPts` (PTS ticks) to unix epoch seconds, assigns a UUID, persists to DynamoDB, and broadcasts the normalized item over the WebSocket API.

## Outputs

| Key | What |
|---|---|
| `PlayerUrl` | CloudFront player URL with all query parameters pre-injected |
| `SiteBucketName` | Bucket to upload `player.html` into |
| `CloudFrontUrl` | Root CloudFront domain |
| `MediaConnectIngestIp` / `MediaConnectIngestPort` | Encoder push target |
| `HorizontalEndpointUrl` / `VerticalEndpointUrl` | MediaPackage HLS manifests |
| `MediaLiveChannelId` | For `start-channel` / `stop-channel` |
| `MediaConnectFlowArn` | For `start-flow` / `stop-flow` |
| `HighlightsWebSocketUrl` | `wss://.../live` |
| `HighlightsApiUrl` | HTTP API base (`/events`, `/reel`, `/reel/{jobId}`) |
| `HighlightIngestFnArn` / `HighlightIngestFnName` | For custom EventBridge wiring if needed |

## Costs to watch

| Resource | Order of magnitude |
|---|---|
| MediaLive HD SINGLE_PIPELINE | ~$1.70 / hour while RUNNING |
| MediaConnect Flow | ~$0.02 / hour while ACTIVE + egress |
| MediaPackage | Per-GB packaging and egress |
| CloudFront + S3 | Minimal for a demo |
| DynamoDB / Lambda / API Gateway | Effectively zero at demo scale |

Stop MediaLive + MediaConnect when not demoing:

```bash
aws medialive stop-channel --channel-id "$CHANNEL_ID"
aws mediaconnect stop-flow --flow-arn "$FLOW_ARN"
```

## Tearing down

```bash
# Empty ReelBucket and SiteBucket first, then:
aws cloudformation delete-stack --stack-name ei-demo
```

## Status

- Deployed once to `us-east-1` at account `ryzdemo`.
- Frontend styling is Coupang Play-inspired (black + red accent, Inter typography).
- `Side-by-Side` tab currently shows only the vertical (9:16) output; reel generation is still wired to the horizontal endpoint.

## License

MIT-0. Lambda inline source is `Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.` — MIT-0.
