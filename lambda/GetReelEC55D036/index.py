
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3,json,os
s3=boto3.client('s3')
emp=boto3.client('mediapackagev2')
mc=None
BUCKET=os.environ['REEL_BUCKET']

def get_mc():
    global mc
    if not mc:
        ep=boto3.client('mediaconvert').describe_endpoints(MaxResults=1)['Endpoints'][0]['Url']
        mc=boto3.client('mediaconvert',endpoint_url=ep)
    return mc

def handler(event,ctx):
    reel_id=event['pathParameters']['jobId']
    prefix=f'reels/{reel_id}'
    try:
        obj=s3.get_object(Bucket=BUCKET,Key=f'{prefix}/manifest.json')
        manifest=json.loads(obj['Body'].read())
    except: return{'statusCode':404,'headers':{'Access-Control-Allow-Origin':'*'},'body':'Not found'}

    if manifest['status']=='HARVESTING':
        all_done=True
        for h in manifest['harvests']:
            resp=emp.get_harvest_job(ChannelGroupName=os.environ.get('CHANNEL_GROUP',''),ChannelName=os.environ.get('CHANNEL_NAME',''),OriginEndpointName=os.environ.get('ENDPOINT_NAME',''),HarvestJobName=h['id'])
            st=resp.get('Status','')
            if st=='FAILED': manifest['status']='ERROR';break
            if st!='COMPLETED': all_done=False
        if manifest['status']!='ERROR' and all_done:
            # All harvests done — create MediaConvert job
            inputs=[]
            for i,h in enumerate(manifest['harvests']):
                inputs.append({'FileInput':f's3://{BUCKET}/{prefix}/clip_{i}/index.m3u8','AudioSelectors':{'Audio1':{'DefaultSelection':'DEFAULT'}},'TimecodeSource':'ZEROBASED'})
            job=get_mc().create_job(Role=os.environ['MC_ROLE_ARN'],Settings={
                'Inputs':inputs,
                'OutputGroups':[{'Name':'File','OutputGroupSettings':{'Type':'FILE_GROUP_SETTINGS','FileGroupSettings':{'Destination':f's3://{BUCKET}/{prefix}/'}},'Outputs':[{'ContainerSettings':{'Container':'MP4','Mp4Settings':{}},'VideoDescription':{'CodecSettings':{'Codec':'H_264','H264Settings':{'RateControlMode':'QVBR','QvbrSettings':{'QvbrQualityLevel':7},'MaxBitrate':6000000}},'Width':1280,'Height':720},'AudioDescriptions':[{'CodecSettings':{'Codec':'AAC','AacSettings':{'Bitrate':192000,'CodingMode':'CODING_MODE_2_0','SampleRate':48000}},'AudioSourceName':'Audio1'}],'NameModifier':'_reel'}]}]
            })
            manifest['mcJobId']=job['Job']['Id']
            manifest['status']='TRANSCODING'
        s3.put_object(Bucket=BUCKET,Key=f'{prefix}/manifest.json',Body=json.dumps(manifest),ContentType='application/json')

    elif manifest['status']=='TRANSCODING' and manifest.get('mcJobId'):
        job=get_mc().get_job(Id=manifest['mcJobId'])['Job']
        if job['Status']=='COMPLETE':
            manifest['status']='COMPLETE'
            manifest['reelKey']=f'{prefix}/index_reel.mp4'
            s3.put_object(Bucket=BUCKET,Key=f'{prefix}/manifest.json',Body=json.dumps(manifest),ContentType='application/json')
        elif job['Status']=='ERROR':
            manifest['status']='ERROR'
            s3.put_object(Bucket=BUCKET,Key=f'{prefix}/manifest.json',Body=json.dumps(manifest),ContentType='application/json')

    result={'status':manifest['status']}
    if manifest.get('reelKey'): result['url']=s3.generate_presigned_url('get_object',Params={'Bucket':BUCKET,'Key':manifest['reelKey']},ExpiresIn=3600)
    return{'statusCode':200,'headers':{'Content-Type':'application/json','Access-Control-Allow-Origin':'*'},'body':json.dumps(result)}
