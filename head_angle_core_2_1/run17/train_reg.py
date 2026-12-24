from pathlib import Path
import numpy as np,csv
from datagen.dataset import loso_splits
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler
p=Path(__file__).parent
d=p/'syn'
def load(f):
 with np.load(f) as a:
  x=np.column_stack([a[k] for k in ('a1','g1','a2','g2','theta_base')])
  i=np.flatnonzero(a['valid'])[49::25]
  w=x[i[:,None]-np.arange(49,-1,-1)]
  return np.c_[w[:,-1],w.mean(1),w.std(1)],a['delta'][i]
data={f.name:load(f) for f in d.glob('*.npz')}
def batch(files):
 return [np.vstack(a) for a in zip(*(data[f] for f in files))]
def fit(files,name):
 x,y=batch(files)
 sc=StandardScaler().fit(x)
 m=MLPRegressor(hidden_layer_sizes=(32,),max_iter=600,alpha=1.0,tol=0.001,n_iter_no_change=12,early_stopping=False,random_state=0).fit(sc.transform(x),y)
 np.savez(p/('reg_'+name+'.npz'),mean=sc.mean_,scale=sc.scale_,w1=m.coefs_[0],b1=m.intercepts_[0],w2=m.coefs_[1],b2=m.intercepts_[1])
 return lambda z:m.predict(sc.transform(z))
with open(p/'reg_loso.csv','w',newline='') as out:
 w=csv.writer(out);w.writerow(['subject','windows','base_pitch_mae','base_roll_mae','mlp_pitch_mae','mlp_roll_mae'])
 for s,tr,te in loso_splits(str(d/'manifest.csv')):
  assert not set(tr)&set(te)
  x,y=batch(te);pred=fit(tr,s)(x)
  w.writerow([s,len(x),*abs(y).mean(0),*abs(y-pred).mean(0)])
fit(sorted(data),'mlp_all')
print(np.loadtxt(p/'reg_loso.csv',delimiter=',',skiprows=1,usecols=(2,3,4,5)).mean(0))


