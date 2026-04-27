
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
import boto3,os,json
from urllib.request import urlopen,Request
s3=boto3.client('s3')

SETUP_HTML='''<!DOCTYPE html><html><head><meta charset="utf-8"><title>Workshop Setup</title>
<style>*{margin:0;padding:0;box-sizing:border-box}body{background:#0d1117;color:#e6edf3;font-family:-apple-system,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh}
.card{background:#161b22;border:1px solid #30363d;border-radius:12px;padding:32px;max-width:500px;width:90%}h1{font-size:20px;margin-bottom:8px}p{color:#8b949e;font-size:14px;margin-bottom:16px}
input{width:100%;padding:10px;background:#0d1117;border:1px solid #30363d;border-radius:8px;color:#e6edf3;font-size:14px;margin-bottom:12px}
button{width:100%;padding:10px;background:#238636;border:none;border-radius:8px;color:#fff;font-size:14px;font-weight:600;cursor:pointer}button:hover{background:#2ea043}
#status{margin-top:12px;font-size:13px;color:#8b949e}</style></head>
<body><div class="card"><h1>Workshop Player Setup</h1><p>Paste the signed player.html URL from the workshop page:</p>
<input id="url" placeholder="https://static.us-east-1.prod.workshops.aws/..."><button onclick="go()">Load Player</button>
<div id="status"></div></div>
<script>const P=new URLSearchParams(location.search);const API=P.get("api")||"";
function go(){const u=document.getElementById("url").value;if(!u)return;if(!/^https:\/\/static\..*\.workshops\.aws\/[a-f0-9-]+\/static\/player\.html/.test(u)){document.getElementById("status").textContent="Invalid URL. Paste the Workshop Studio player.html URL.";return}document.getElementById("status").textContent="Loading...";
fetch(API+"/setup",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url:u})}).then(r=>r.json()).then(d=>{const p=typeof d==="string"?JSON.parse(d):d;const b=p.body?typeof p.body==="string"?JSON.parse(p.body):p.body:p;
if(b.ok){document.getElementById("status").textContent="Done! Loading player...";localStorage.setItem("player_url",u);location.href="player.html"+location.search}else{document.getElementById("status").textContent="Error: "+(b.error||"unknown")+". Retrying...";setTimeout(()=>go(),3000)}}).catch(e=>{document.getElementById("status").textContent="Error: "+e.message+". Retrying...";setTimeout(()=>go(),3000)})}
const cached=localStorage.getItem("player_url");if(cached){document.getElementById("url").value=cached}</script></body></html>'''

def send(event,ctx,status,data={}):
    body=json.dumps({'Status':status,'Reason':'See CloudWatch','PhysicalResourceId':ctx.log_stream_name,'StackId':event['StackId'],'RequestId':event['RequestId'],'LogicalResourceId':event['LogicalResourceId'],'Data':data})
    urlopen(Request(event['ResponseURL'],data=body.encode(),method='PUT',headers={'Content-Type':''}))

def handler(event,ctx):
    if event.get('RequestType')=='Delete':
        send(event,ctx,'SUCCESS')
        return
    if 'ResponseURL' in event:
        try:
            dest=os.environ['DEST_BUCKET']
            s3.put_object(Bucket=dest,Key='setup.html',Body=SETUP_HTML,ContentType='text/html')
            send(event,ctx,'SUCCESS')
        except Exception as e:
            send(event,ctx,'FAILED',{'Error':str(e)})
