#!/usr/bin/env python3
"""Closed-loop HTTP load, direct ONNX baseline and container resource samples."""
import argparse
import concurrent.futures
import http.client
import json
import os
import platform
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import onnx
from onnx.reference import ReferenceEvaluator

ROOT=Path(__file__).resolve().parents[1]
SEED=20261206

def memory_bytes(text):
    m=re.match(r'\s*([0-9.]+)\s*([KMGTP]?i?B)',text)
    if not m: return None
    u=m.group(2); n=float(m.group(1)); exp={'B':0,'K':1,'M':2,'G':3,'T':4,'P':5}[u[0]]
    return n*((1024 if 'i' in u else 1000)**exp)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--url',default='http://127.0.0.1:18080'); ap.add_argument('--container',default='mnist-bench'); ap.add_argument('--version',default='1.0.0'); ap.add_argument('--seconds',type=float,default=6); ap.add_argument('--repeats',type=int,default=3); ap.add_argument('--output',default='results/load.json'); args=ap.parse_args()
    u=urlsplit(args.url); route=f'/v2/models/mnist/versions/{args.version}/infer'
    rng=np.random.default_rng(SEED); data={}
    for batch in (1,64):
        x=(rng.random((batch,1,28,28),dtype=np.float32)-np.float32(.1307))/np.float32(.3081)
        q={'inputs':[{'name':'images','datatype':'FP32','shape':list(x.shape),'data':x.reshape(-1).tolist()}]}
        data[batch]=(x,json.dumps(q,separators=(',',':'),allow_nan=False).encode())
    def conn(): return http.client.HTTPConnection(u.hostname,u.port or 80,timeout=60)
    def post(c,payload):
        c.request('POST',route,body=payload,headers={'Content-Type':'application/json'})
        r=c.getresponse(); b=r.read(); return r.status,b
    # Warm model, interpreter, BLAS and networking before measurement.
    c=conn()
    for batch in (1,64):
        for _ in range(5):
            code,_=post(c,data[batch][1]); assert code==200,code
    c.close()
    ev=ReferenceEvaluator(onnx.load(ROOT/'artifacts/model.onnx'))
    direct={}
    for batch in (1,64):
        x=data[batch][0]; ev.run(None,{'images':x}); timings=[]
        for _ in range(50):
            t=time.perf_counter();ev.run(None,{'images':x});timings.append((time.perf_counter()-t)*1000)
        direct[str(batch)]={'n':len(timings),'mean_ms':float(np.mean(timings)),'p50_ms':float(np.percentile(timings,50)),'latencies_ms':timings}
    reports=[]
    for clients,batch in ((1,1),(10,1),(50,1),(10,64)):
        for repeat in range(1,args.repeats+1):
            stop=threading.Event(); samples=[]; start_gate=threading.Barrier(clients+1); end_at=[0.0]
            def sampler():
                while not stop.is_set():
                    try:
                        raw=subprocess.check_output(['docker','stats','--no-stream','--format','{{json .}}',args.container],text=True,timeout=8)
                        d=json.loads(raw); samples.append({'offset_seconds':time.perf_counter()-start,'cpu_percent':float(d['CPUPerc'].rstrip('%')),'memory_bytes':memory_bytes(d['MemUsage'].split('/')[0]),'raw_memory':d['MemUsage']})
                    except Exception as e: samples.append({'error':str(e)})
                    stop.wait(0.5)
            def worker():
                c=conn(); lat=[]; errors=[];start_gate.wait()
                while time.perf_counter()<end_at[0]:
                    t=time.perf_counter()
                    try:
                        code,b=post(c,data[batch][1]); parsed=json.loads(b)
                        if code!=200 or not isinstance(parsed.get('outputs'),list): errors.append({'status':code})
                    except Exception as e:
                        errors.append({'error':type(e).__name__});c.close();c=conn()
                    lat.append((time.perf_counter()-t)*1000)
                c.close();return lat,errors
            with concurrent.futures.ThreadPoolExecutor(max_workers=clients) as pool:
                futures=[pool.submit(worker) for _ in range(clients)]
                start=time.perf_counter();end_at[0]=start+args.seconds
                th=threading.Thread(target=sampler,daemon=True);th.start();start_gate.wait()
                output=[f.result() for f in futures]; duration=time.perf_counter()-start;stop.set();th.join(timeout=10)
            lat=[x for a,_ in output for x in a]; errors=[x for _,b in output for x in b]; n=len(lat); success=n-len(errors)
            good_samples=[s for s in samples if 'memory_bytes' in s and s['memory_bytes'] is not None]
            row={'clients':clients,'batch':batch,'repeat':repeat,'elapsed_s':duration,'requests':n,'success':success,'errors':errors,'error_rate':len(errors)/n if n else None,'requests_per_s':success/duration,'images_per_s':success*batch/duration,'latency_ms':{'mean':float(np.mean(lat)) if lat else None,'p50':float(np.percentile(lat,50)) if lat else None,'p95':float(np.percentile(lat,95)) if lat else None,'p99':float(np.percentile(lat,99)) if lat else None},'max_observed_memory_bytes':max((s['memory_bytes'] for s in good_samples),default=None),'max_observed_cpu_percent':max((s['cpu_percent'] for s in good_samples),default=None),'resource_samples':samples,'all_latencies_ms':lat}
            reports.append(row);print(json.dumps({k:v for k,v in row.items() if k not in ('resource_samples','all_latencies_ms','errors')}),flush=True)
    result={'seed':SEED,'platform':platform.platform(),'cpu_count':os.cpu_count(),'warmup_requests_per_batch':5,'duration_target_s':args.seconds,'repeats':args.repeats,'cpu_info':Path('/proc/cpuinfo').read_text() if Path('/proc/cpuinfo').exists() else None,'mem_info':Path('/proc/meminfo').read_text() if Path('/proc/meminfo').exists() else None,'direct_inference':direct,'runs':reports}
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':main()
