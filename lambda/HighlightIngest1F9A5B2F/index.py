# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3, json, os, uuid
from datetime import datetime, timezone
from decimal import Decimal
from math import floor, ceil

ddb = boto3.resource("dynamodb")
highlights = ddb.Table(os.environ["HIGHLIGHTS_TABLE"])
connections = ddb.Table(os.environ["CONNECTIONS_TABLE"])
apigw = boto3.client("apigatewaymanagementapi", endpoint_url=os.environ["WEBSOCKET_ENDPOINT"])

def handler(event, ctx):
    detail = event["detail"]
    ts = detail["timescale"]
    raw_start = detail["startPts"] / ts
    raw_end = detail["endPts"] / ts
    dur = raw_end - raw_start
    item = {
        "id": str(uuid.uuid4()),
        "feedArn": event.get("resources", [""])[0],
        "startPts": detail["startPts"],
        "endPts": detail["endPts"],
        "timescale": ts,
        "tags": detail.get("tags", []),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "startEpoch": floor(raw_start),
        "endEpoch": ceil(raw_end),
        "duration": Decimal(str(round(dur, 1))),
        "rawEvent": event,
    }
    highlights.put_item(Item=item)
    payload = json.dumps({k: float(v) if isinstance(v, Decimal) else v for k, v in item.items()}, default=str).encode()
    for c in connections.scan(ProjectionExpression="connectionId").get("Items", []):
        try:
            apigw.post_to_connection(ConnectionId=c["connectionId"], Data=payload)
        except apigw.exceptions.GoneException:
            connections.delete_item(Key={"connectionId": c["connectionId"]})
    return {"statusCode": 200}