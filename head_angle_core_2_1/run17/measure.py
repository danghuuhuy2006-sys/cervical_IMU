"""Live COM9 Stage 1 adapter for the fixed run17 source. Run from head_angle_core_2_1."""
import argparse, csv, hashlib, math, queue, subprocess, sys, textwrap, time
from pathlib import Path
from collections import deque
from datetime import datetime
import numpy as np
import serial

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from reference.stage1_extract import load
from tools.raw_logger import RawLogger

ap = argparse.ArgumentParser()
ap.add_argument('--port', default='COM9')
ap.add_argument('--seconds', type=int, default=60)
ap.add_argument('--demo', action='store_true')
args = ap.parse_args()
if args.seconds < 10:
    ap.error('Minimum 10 seconds')
src = root/'run17/head_angle_monitor_ble__final_fixed.py'
if hashlib.sha256(src.read_bytes()).hexdigest() != '13789c0e34b3160030bdae71af443b895fb12bbf5cac75a619ae79078b281355':
    raise SystemExit('Stage 1 source changed')
lines = src.read_text(encoding='utf8').splitlines()
ns = load(str(src))
dq = queue.Queue()
ns.update(dq=dq, deque=deque, datetime=datetime, _csv_buffer_rows=[], PLOT_WINDOW_S=10, done=0)
exec(textwrap.dedent('\n'.join(lines[575:586])), ns)
update = compile(textwrap.dedent('\n'.join(lines[668:718])),str(src),'exec')
out = root/'run17'/datetime.now().strftime(('demo_' if args.demo else 'COM9_')+'%Y%m%d_%H%M%S_%f')
out.mkdir()
print(out, flush=True)
def stream():
    if args.demo:
        for r in (root/'run17/live/raw.csv').read_text().splitlines()[1:]:
            yield 'RAW,'+r
        return
    s = serial.Serial(port=None,baudrate=115200,timeout=.3)
    s.dtr = s.rts = False
    s.port = args.port
    with s, (out/'serial.txt').open('w',encoding='utf8') as log:
        time.sleep(1)
        s.reset_input_buffer()
        s.timeout=2.5
        s.write(b'I')
        info = s.read_until(b'Queue drops:',size=8192).decode(errors='replace')
        s.timeout=.3
        log.write(info)
        if not all(v in info for v in ('Cam bien: 2/2','RawOut=0','ACalSession=0','RUNNING')):
            raise RuntimeError('Check V3, I, RawOut=0, ACalSession=0 and both sensors')
        print('GIU YEN - keep still', flush=True)
        s.write(b'R')
        active = False
        start = time.monotonic()
        stop = False
        try:
            while True:
                elapsed = time.monotonic()-start
                if not active and elapsed>3:
                    raise RuntimeError('Missing STREAM BEGIN')
                if active and elapsed>=args.seconds and not stop:
                    s.write(b'R')
                    stop=True
                if elapsed>args.seconds+4:
                    raise RuntimeError('Missing STREAM END')
                line=s.readline().decode(errors='replace').strip()
                if not line:
                    continue
                print(line,file=log)
                if '# STREAM BEGIN' in line:
                    active=True
                    start=time.monotonic()
                elif '# STREAM END' in line:
                    active=False
                    break
                elif active:
                    yield line
        finally:
            if active and not stop:
                s.write(b'R')

raw=RawLogger(out/'raw.csv')
count=0
fw=0
prev=None
gaps=[]
streaming=stream()
try:
    with (out/'stage1.csv').open('w',newline='') as f, (out/'fw_out.csv').open('w',newline='') as g:
        g.write('idx,ts_us,pitch_raw,roll_raw,pitch_smooth,roll_smooth,beta1,beta2,zupt1,zupt2,yaw_raw\n')
        for line in streaming:
            if line.startswith('OUT,'):
                if int(line.split(',')[1])!=fw+150:
                    raise RuntimeError('OUT index gap')
                g.write(line[4:]+'\n')
                fw+=1
            if not line.startswith('RAW,'):
                continue
            r=list(map(float,line[4:].split(',')))
            if len(r)!=14 or not all(map(math.isfinite,r)) or r[0]!=count:
                raise RuntimeError('Invalid RAW or sequence gap')
            if prev is not None:
                gaps.append(r[1]-prev)
            prev=r[1]
            v=[*r[1:],np.nan,np.nan,int(r[0])]
            raw.write(v)
            dq.put(v)
            count+=1
            if count==150:
                exec('pipe_t13=SensorPipeline(freq=SAMPLE_RATE_HZ)\npipe_head=SensorPipeline(freq=SAMPLE_RATE_HZ)\nqr1,qr2=calibrate(pipe_t13,pipe_head,dq,3)',ns)
            elif count>150:
                exec(update,ns)
                row=ns['_csv_buffer_rows'].pop()
                if count==151:
                    writer=csv.DictWriter(f,fieldnames=row)
                    writer.writeheader()
                writer.writerow(row)
            if count==250:
                print('READY - bat dau chuyen dong',flush=True)
            if count%500==0:
                print(count/50,'s',flush=True)
finally:
    streaming.close()
    raw.close()
print('RAW',count,'OUT',fw,'Stage1',count-150,'dt us',min(gaps,default=0),max(gaps,default=0))
if count<250 or min(gaps)<=0 or (not args.demo and (fw!=count-150 or count<args.seconds*49)):
    raise RuntimeError('Incomplete session')
if max(gaps)>30000 or min(gaps)<10000:
    print('WARNING: review timestamp gaps before accepting session')
def run(*cmd):
    with (out/'checks.log').open('a',encoding='utf8') as log:
        p=subprocess.run([sys.executable,*map(str,cmd)],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        print(p.stdout,file=log)
        print(p.stdout)
        p.check_returncode()
run('tools/record_stage1_vectors.py',out/'raw.csv','--stage1',src,'--out',out/'vectors','--published',out/'stage1.csv')
run('tests/regression_stage1.py',out/'vectors','--stage1',src)
run('-m','golden.replay',out/'raw.csv',out/'golden.csv')
run('-m','golden.compare',out/'golden.csv',root/'run17/live/fw_out.csv' if args.demo else out/'fw_out.csv','--tol','0.05')
print('PASS',out)

