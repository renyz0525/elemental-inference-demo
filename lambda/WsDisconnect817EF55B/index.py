# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3, os
ddb = boto3.resource("dynamodb").Table(os.environ["CONNECTIONS_TABLE"])
def handler(event, ctx):
    ddb.delete_item(Key={"connectionId": event["requestContext"]["connectionId"]})
    return {"statusCode": 200}