
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3,os,json,re
from urllib.request import urlopen
s3=boto3.client('s3')
cf=boto3.client('cloudfront')
URL_PATTERN=re.compile(r'^https://static\..*\.workshops\.aws/[a-f0-9-]+/static/player\.html(\?.*)?$')

def handler(event,ctx):
    try:
        body=json.loads(event.get('body','{}'))
        url=body.get('url','')
        if not url: return{'statusCode':400,'headers':{'Access-Control-Allow-Origin':'*'},'body':json.dumps({'error':'No URL'})}
        if not URL_PATTERN.match(url): return{'statusCode':400,'headers':{'Access-Control-Allow-Origin':'*'},'body':json.dumps({'error':'Invalid URL. Expected Workshop Studio player.html URL'})}
        data=urlopen(url).read()
        s3.put_object(Bucket=os.environ['DEST_BUCKET'],Key='player.html',Body=data,ContentType='text/html',CacheControl='no-cache')
        cf.create_invalidation(DistributionId=os.environ['DISTRIBUTION_ID'],InvalidationBatch={'Paths':{'Quantity':1,'Items':['/player.html']},'CallerReference':str(ctx.aws_request_id)})
        return{'statusCode':200,'headers':{'Access-Control-Allow-Origin':'*'},'body':json.dumps({'ok':True})}
    except Exception as e:
        return{'statusCode':500,'headers':{'Access-Control-Allow-Origin':'*'},'body':json.dumps({'error':str(e)})}
