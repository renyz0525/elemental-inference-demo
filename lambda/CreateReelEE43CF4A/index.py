
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3,json,os,uuid
from datetime import datetime,timezone,timedelta
s3=boto3.client('s3')
emp=boto3.client('mediapackagev2')
BUCKET=os.environ['REEL_BUCKET']
CG=os.environ['CHANNEL_GROUP']
CH=os.environ['CHANNEL_NAME']
EP=os.environ['ENDPOINT_NAME']

def handler(event,ctx):
    body=json.loads(event.get('body','[]'))
    if not body: return{'statusCode':400,'headers':{'Access-Control-Allow-Origin':'*'},'body':'No clips'}
    reel_id=str(uuid.uuid4())[:8]
    prefix=f'reels/{reel_id}'
    harvests=[]
    for i,c in enumerate(body):
        start=datetime.fromtimestamp(c['start'],tz=timezone.utc)
        end=datetime.fromtimestamp(c['end'],tz=timezone.utc)
        hj=emp.create_harvest_job(
            ChannelGroupName=CG,ChannelName=CH,OriginEndpointName=EP,
            HarvestJobName=f'{reel_id}-clip-{i}',
            HarvestedManifests={'HlsManifests':[{'ManifestName':'index'}]},
            ScheduleConfiguration={'StartTime':start,'EndTime':end},
            Destination={'S3Destination':{'BucketName':BUCKET,'DestinationPath':f'{prefix}/clip_{i}/'}}
        )
        harvests.append({'id':hj['HarvestJobName'],'clip':i,'tag':c.get('tag','clip'),'duration':c.get('duration',0)})
    manifest={'reelId':reel_id,'harvests':harvests,'mcJobId':None,'status':'HARVESTING'}
    s3.put_object(Bucket=BUCKET,Key=f'{prefix}/manifest.json',Body=json.dumps(manifest),ContentType='application/json')
    return{'statusCode':200,'headers':{'Content-Type':'application/json','Access-Control-Allow-Origin':'*'},'body':json.dumps({'reelId':reel_id})}
