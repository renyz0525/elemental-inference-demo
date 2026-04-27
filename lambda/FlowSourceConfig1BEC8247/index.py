
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3, os

emx = boto3.client('mediaconnect')
flow_arn = os.environ['FLOW_ARN']

def handler(event, context):
    flow = emx.describe_flow(FlowArn=flow_arn)['Flow']
    source = flow['Source']

    # Already configured with entitlement — nothing to do
    if source.get('EntitlementArn'):
        print('Flow already has entitlement source, skipping')
        return {'statusCode': 200, 'configured': True}

    # Find entitlements granted to this account
    entitlements = []
    token = None
    while True:
        kwargs = {}
        if token:
            kwargs['NextToken'] = token
        resp = emx.list_entitlements(**kwargs)
        entitlements.extend(resp.get('Entitlements', []))
        token = resp.get('NextToken')
        if not token:
            break

    if not entitlements:
        print('No entitlements found yet')
        return {'statusCode': 200, 'configured': False}

    # Use the first workshop entitlement
    ent = entitlements[0]
    print(f'Found entitlement: {ent["EntitlementArn"]}')

    emx.update_flow_source(
        FlowArn=flow_arn,
        SourceArn=source['SourceArn'],
        EntitlementArn=ent['EntitlementArn'],
        Description='Central workshop feed via entitlement',
    )
    print(f'Updated flow source to entitlement {ent["EntitlementArn"]}')

    # Auto-start the flow
    if flow.get('Status') != 'ACTIVE':
        emx.start_flow(FlowArn=flow_arn)
        print(f'Started flow {flow_arn}')

    return {'statusCode': 200, 'configured': True}
