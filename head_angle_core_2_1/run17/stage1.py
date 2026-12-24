import csv,queue,textwrap,numpy as np
from pathlib import Path
from collections import deque
from datetime import datetime
from reference.stage1_extract import load
p=next(Path("run17").glob("head*py"))
lines=p.read_text(encoding="utf8").splitlines()
ns=load(str(p))
dq=queue.Queue()
for r in np.loadtxt("run17/live/raw.csv",delimiter=",",skiprows=1):
 dq.put([*r[1:],np.nan,np.nan,r[0]])
ns.update(dq=dq,deque=deque,datetime=datetime,_csv_buffer_rows=[],PLOT_WINDOW_S=10)
exec("pipe_t13=SensorPipeline(freq=SAMPLE_RATE_HZ)\npipe_head=SensorPipeline(freq=SAMPLE_RATE_HZ)\nqr1,qr2=calibrate(pipe_t13,pipe_head,dq,3)",ns)
for a,b in [(576,586),(669,718)]:
 code=textwrap.dedent("\n".join(lines[a-1:b]))
 if a==669: code="done=0\nwhile not dq.empty():\n"+textwrap.indent(code,"    ")
 exec(code,ns)
rows=ns['_csv_buffer_rows']
with open("run17/stage1_replayed.csv","w",newline="") as f:
 w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)

