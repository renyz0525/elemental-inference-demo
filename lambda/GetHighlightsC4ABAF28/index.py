# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3, json, os
from decimal import Decimal

table = boto3.resource("dynamodb").Table(os.environ["HIGHLIGHTS_TABLE"])

def handler(event, ctx):
    params = event.get("queryStringParameters") or {}
    kwargs = {"Limit": 200}
    if params.get("cursor"):
        kwargs["ExclusiveStartKey"] = json.loads(params["cursor"])
    res = table.scan(**kwargs)
    items = sorted(res.get("Items", []), key=lambda x: x.get("timestamp", ""), reverse=True)
    body = {"items": items}
    if "LastEvaluatedKey" in res:
        body["nextCursor"] = json.dumps(res["LastEvaluatedKey"], default=str)
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body, default=lambda o: float(o) if isinstance(o, Decimal) else str(o)),
    }