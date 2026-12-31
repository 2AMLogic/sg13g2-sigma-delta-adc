import sys,pathlib,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[5]/'testbench'))
import loaded,decks as d
W=pathlib.Path(sys.argv[1]); rows=[]
for n in ['stop_m25','stop_m31','range_p','range_m']:
    for x in loaded.trace(n,W/'out'/n/f'{n}.txt'):
        if x['stage']==1:
            # prototype: the held DAC charge already includes the selected reference
            x['step_v']+=loaded.CD_RATIO*x['y']*d.D
            x['transfer_v']=x['measured_step_v']-x['step_v']
        rows.append(x)
out=[]
for x in rows:
    s=abs(x['step_v']); o={k:x[k] for k in ('case','clock','stage','previous_y','y','end_v','cm_v')}
    o['demand_mV']=x['step_v']*1e3; o['transfer_ppm']=1e6*abs(x['transfer_v'])/s
    if 'res_v' in x: o['dynamic_ppm']=1e6*abs(x['res_v'])/s; o['finite_gain_ppm']=1e6*abs(x['gainerr_v'])/s
    out.append(o)
    print(' '.join(f'{k}={v:.4f}' if isinstance(v,float) else f'{k}={v}' for k,v in o.items()))
rng={f'stage{s}_v':loaded.loaded_range(rows,s) for s in (1,2)}; print(rng)
(W/'observations.json').write_text(json.dumps({'measurements':out,'loaded_range':rng},indent=1)+'\n')
