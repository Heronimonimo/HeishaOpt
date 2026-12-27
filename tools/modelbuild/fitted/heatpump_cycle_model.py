"""Panasonic Aquarea heat pump model: heat in, electricity and compressor frequency out.

    from heatpump_cycle_model import predict, units
    predict("WH-MDC09J3E5", heat_kw=5, outdoor_c=2, humidity_pct=84, return_c=30, flow_lpm=25.8)

Refrigerant-cycle model only, no machine-learning correction. Fitted on the 1092 Keymark and catalogue/BAFA test rows at or below 15 C outdoor (no Panasonic tables).
Needs only numpy and scipy. Inputs: numbers or equal-length arrays. First call takes a few seconds.
elec_kw covers compressor, fan, electronics and the internal pump share, as in the published test data.
humidity_pct is what a normal sensor or weather station reports (relative to liquid water, also below 0 C).
Steady state: no start-up, cycling, hot water, cooling or backup heater. Defrost is an average loss.
hz_model is the unlimited cycle-model value; hz is the same held inside the owner-reported min/max Hz.
Volumetric efficiency falls with pressure ratio; the slope per gas and size comes from seven GMCC compressor maps
(R32 13 cc, R410A 15-42 cc, R290 25-32 cc).
No measured Hz was available, so Hz is an estimate, and for the M series (WXG) only a rough one.
Average held-out electricity error: about 5.6% on an unseen unit.
"""
import json
import numpy as np
from scipy.interpolate import RectBivariateSpline, CubicSpline
R=8.314462618
FL={ # Tc K, Pc Pa, omega, M kg/mol, ideal-gas cp J/molK at 200/300/400 K
 'R32':(351.255,5.782e6,0.2769,52.024e-3,(36.6,42.9,51.0)),
 'R410A':(344.494,4.9012e6,0.296,72.585e-3,(48.3,58.8,68.8)),
 'R290':(369.89,4.2512e6,0.1521,44.0956e-3,(56.1,73.9,94.2))}
class Fluid:
    def __init__(s,n):
        s.Tc,s.Pc,w,s.M,c=FL[n]; s.k=0.37464+1.54226*w-0.26992*w*w
        s.b=0.0778*R*s.Tc/s.Pc; s.a0=0.45724*(R*s.Tc)**2/s.Pc
        s.cp=np.polyfit([200,300,400],c,2)
    def z(s,T,P,vap):
        al=(1+s.k*(1-np.sqrt(T/s.Tc)))**2; A=s.a0*al*P/(R*T)**2; B=s.b*P/(R*T)
        r=np.roots([1,-(1-B),A-3*B*B-2*B,-(A*B-B*B-B**3)]); r=r[abs(r.imag)<1e-9].real; r=r[r>B]
        return (r.max() if vap else r.min()),A,B
    def lnphi(s,T,P,v):
        Z,A,B=s.z(T,P,v); q=2**.5
        return Z-1-np.log(Z-B)-A/(2*q*B)*np.log((Z+(1+q)*B)/(Z+(1-q)*B))
    def psat(s,T):
        P=s.Pc*np.exp(5.37*(1+(s.k-0.37464)/1.6)*(1-s.Tc/T))
        for _ in range(100):
            Pn=P*np.exp(s.lnphi(T,P,False)-s.lnphi(T,P,True))
            if abs(Pn/P-1)<1e-10: break
            P=Pn
        return P
    def hs(s,T,P,v):
        Z,A,B=s.z(T,P,v); q=2**.5; sa=1+s.k*(1-np.sqrt(T/s.Tc)); a=s.a0*sa*sa; da=-s.a0*sa*s.k/np.sqrt(T*s.Tc)
        L=np.log((Z+(1+q)*B)/(Z+(1-q)*B))
        c2,c1,c0=s.cp
        h=c0*T+c1*T*T/2+c2*T**3/3+R*T*(Z-1)+(T*da-a)/(2*q*s.b)*L
        S=c0*np.log(T)+c1*T+c2*T*T/2-R*np.log(P/1e5)+R*np.log(Z-B)+da/(2*q*s.b)*L
        return h/s.M,S/s.M,P*s.M/(Z*R*T)
    def tables(s,SH=5.,SC=4.):
        """Splines over evaporating/condensing temperature (degC). kJ/kg, kg/m3, bar"""
        te=np.arange(-50,31,2.5); hi=min(s.Tc-273.15-3,90); tc=np.linspace(10,hi,34)
        pe=np.array([s.psat(t+273.15) for t in te]); pc=np.array([s.psat(t+273.15) for t in tc])
        S1=[s.hs(t+273.15+SH,p,True) for t,p in zip(te,pe)]
        W=np.zeros((len(te),len(tc)))
        for i in range(len(te)):
            for j in range(len(tc)):
                if pc[j]<=pe[i]: W[i,j]=(pc[j]-pe[i])/S1[i][2]; continue
                lo,hi2=te[i]+273.15,520.
                for _ in range(40):
                    m=(lo+hi2)/2
                    if m<tc[j]+273.15 or s.hs(m,pc[j],True)[1]<S1[i][1]: lo=m
                    else: hi2=m
                W[i,j]=s.hs(m,pc[j],True)[0]-S1[i][0]
        s.tc_max=hi
        s.h1=CubicSpline(te,[x[0]/1e3 for x in S1]); s.rho1=CubicSpline(te,[x[2] for x in S1])
        s.lpe=CubicSpline(te,np.log(pe/1e5)); s.lpc=CubicSpline(tc,np.log(pc/1e5))
        s.h3=CubicSpline(tc,[s.hs(t+273.15-SC,p,False)[0]/1e3 for t,p in zip(tc,pc)])
        s.wis=RectBivariateSpline(te,tc,W/1e3)
        return s
FLUIDS=['R32','R410A','R290']
_F={}
def fluid(n):
    if n not in _F: _F[n]=Fluid(n).tables()
    return _F[n]
PSYC=101325.
def psat_w(t):
    t=np.asarray(t,float)
    return np.where(t<0,611.15*np.exp(22.452*t/(272.55+t)),611.21*np.exp(17.502*t/(240.97+t)))
def wsat(t):
    p=psat_w(t); return .62198*p/(PSYC-p)
def rh_from_wb(t,wb):
    e=psat_w(wb)-(5.75e-4 if np.all(wb<0) else 6.62e-4)*PSYC*(t-wb); return 100*e/psat_w(t)
def hum(t,rh):
    p=np.clip(rh,1,100)/100*psat_w(t); return .62198*p/(PSYC-p)
def pump_kw(flow,rf,dp):
    ph=np.maximum(flow/60000*dp*1000*(flow/rf)**2,.05)     # W hydraulic inside the unit
    ref=1.7*ph+17*(1-np.exp(-.3*ph))
    return .23*ref/.35744/1000                              # circulator EEI 0.23 (EN 14511-3 style)
# name, start, low, high, prior sd (weak priors keep it physical)
PAR=[('ln_ntu_e',.3,-1.5,2.5,.7),('ln_uac',-1.6,-4,1,.8),('e0_R32',.62,.35,.95,.1),('e0_R410A',.62,.35,.95,.1),('e0_R290',.62,.35,.95,.1),
 ('pr_curv',.15,0,1.5,.3),('ln_pr0',1.1,.3,2.,.4),('pr_cub',0,-1,1,.2),('loss_low',.05,0,.6,.1),('loss_high',.05,0,.6,.1),
 ('kdef',2.5,0,15,2.5),('fan',.8,.05,4,.4),('elec0',.02,0,.15,.02),('v0',.95,.6,1.15,.05),('v1',.012,0,.08,.01),('sc',0,-.2,.2,.05),('vi',0,-.3,.4,.1),('k0',0,-1,1,.1),('k1',0,-1,1,.15),('n_air',.3,0,1.2,.3),('ln_dm',4.0,3.2,4.8,.3)]
NAMES=[p[0] for p in PAR]
class Twin:
    def __init__(s,th=None): s.th=np.array([p[1] for p in PAR] if th is None else th,float)
    def _aux(s,X,p): return p['elec0']+p['fan']*X['air']/1000+pump_kw(X['flow'],X['rf'],X['dp'])
    def state(s,Qn,X):
        """Given net heat (kW): solve the cycle, return dict with elec, f (Hz), Te, Tc, defrost share."""
        p=dict(zip(NAMES,s.th)); T,RH=X['tout'],X['rh']; Qn=np.asarray(Qn,float)
        cw=X['flow']/60*4.186; uac=np.exp(p['ln_uac'])*X['rf']*np.sqrt(X['flow']/X['rf'])
        ec=1-np.exp(-uac/cw); spd=np.clip(Qn/(.115*X['air']),.15,1.6)**p['n_air']; ma=spd*X['air']/60*1.2*(293/(273.15+T)); ee=1-np.exp(-np.exp(p['ln_ntu_e'])*spd**-.5)
        w=hum(T,RH); disp=np.where(np.isnan(X['disp']),np.exp(p['ln_dm']),X['disp']); tcmax=np.zeros_like(T)
        for n in FLUIDS: tcmax[X['ref']==n]=fluid(n).tc_max
        Te=T-7.; phi=np.zeros_like(T); f=np.full_like(T,45.); eta=np.full_like(T,.6)
        h1=np.zeros_like(T);h3=h1.copy();wi=h1.copy();rho=h1.copy();pr=h1+3
        e0=np.select([X['ref']==n for n in FLUIDS],[p['e0_'+n] for n in FLUIDS])*(1+p['sc']*X['sc']+p['vi']*X['vi'])
        for it in range(14):
            Qg=Qn/(1-phi); Tc=np.minimum(X['tret']+Qg/(ec*cw),tcmax)
            for n in FLUIDS:
                m=X['ref']==n
                if m.any():
                    F=fluid(n);t=np.clip(Te[m],-50,30);c=Tc[m]
                    h1[m]=F.h1(t);rho[m]=F.rho1(t);h3[m]=F.h3(c);wi[m]=F.wis.ev(t,c);pr[m]=np.exp(F.lpc(c)-F.lpe(t))
            wi=np.maximum(wi,2.); lp=np.log(np.maximum(pr,1.05))
            ev=np.clip(p['v0']*np.exp(-np.where(X['ref']=='R290',0.0111,0.0268*(disp/24.)**-0.766)*(pr-3)),.2,1.2); x=f/50
            eta=np.clip(e0*np.exp(-p['pr_curv']*(lp-p['ln_pr0'])**2-p['pr_cub']*np.maximum(lp-p['ln_pr0'],0)**3)/(1+p['loss_low']/x+p['loss_high']*x*x)*np.exp(-(30./disp-1)*(p['k0']+p['k1']*(lp-1.3))),.12,.9)
            dh=h1-h3+wi/eta; mr=Qg/dh; f=np.clip(mr/(rho*disp*1e-6*ev),3,250)
            Qe=mr*(h1-h3)
            for _ in range(3):   # Newton on coil temperature: sensible + latent
                ws=wsat(Te); wet=w>ws; dws=(wsat(Te+.1)-ws)/.1
                g=ee*ma*(1.006*(T-Te)+2830*np.where(wet,w-ws,0))-Qe
                Te=np.clip(Te+g/(ee*ma*(1.006+2830*np.where(wet,dws,0))),T-32,T-.3)
            fr=ee*ma*np.maximum(w-wsat(Te),0)/(1+np.exp((Te+1.)/.7))   # kg/s frost
            phi=.5*phi+.5*np.clip(p['kdef']*fr*334/Qg,0,.45)
        return dict(disp=disp,elec=mr*wi/eta+s._aux(X,p)+p['fan']*X['air']/1000*(spd**3-1),f=f,te=Te,tc=Tc,defrost=phi,eta=eta,pr=pr)

MODEL=json.loads(r"""{"theta":{"ln_ntu_e":0.7027712714553825,"ln_uac":-0.9917504258131423,"e0_R32":0.6762378448946788,"e0_R410A":0.6621456320061022,"e0_R290":0.6572450216308707,"pr_curv":0.498654882600511,"ln_pr0":0.8747117787042855,"pr_cub":-0.08047940666879146,"loss_low":0.07998383614229525,"loss_high":0.10547808553561801,"kdef":6.326255059672294,"fan":0.7948379635252133,"elec0":0.011789900197507584,"v0":0.7525900103869388,"v1":0.012,"sc":-0.017239035549183792,"vi":0.02215267443610879,"k0":0.08072113423344585,"k1":0.2897201059591988,"n_air":0.1345735849097209,"ln_dm":4.471714813619819},"units":{"WH-MDC05H3E5":{"ref":"R410A","disp":13.2,"rf":14.3,"dp":12.0,"air":39.3,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,17.5],[-7.0,17.5],[2.0,17.5],[7.0,17.5],[12.0,17.5]],"max_hz":[[2.0,84.5],[7.0,63.5],[12.0,54.5]],"max_heat":[[-15.0,5.125],[-7.0,4.8],[2.0,5.1],[7.0,5.0],[12.0,4.845]],"max_water":55.0},"WH-MDC05J3E5":{"ref":"R32","disp":24.0,"rf":14.3,"dp":12.0,"air":39.8,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.5],[-20.0,19.5],[-15.0,19.5],[-10.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[[-22.0,68.5],[-20.0,68.5],[-15.0,68.5],[-10.0,58.5],[-7.0,58.5],[2.0,46.5],[7.0,33.5],[12.0,33.5],[25.0,33.5]],"max_heat":[[-22.0,4.0],[-20.0,4.37],[-15.0,5.13],[-7.0,5.17],[2.0,5.0],[7.0,5.09],[25.0,5.61]],"max_water":60.0},"WH-MDC07H3E5":{"ref":"R410A","disp":24.0,"rf":20.1,"dp":21.0,"air":45.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,4.6],[-7.0,5.6],[2.0,6.65],[7.0,7.0],[12.0,7.2]],"max_water":55.0},"WH-MDC07J3E5":{"ref":"R32","disp":24.0,"rf":20.1,"dp":22.0,"air":43.3,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.5],[-20.0,19.5],[-15.0,19.5],[-10.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[[-22.0,78.5],[-20.0,78.5],[-15.0,78.5],[-10.0,78.5],[-7.0,78.5],[2.0,68.5],[7.0,48.5],[12.0,48.5],[25.0,48.5]],"max_heat":[[-22.0,4.7],[-20.0,4.86],[-15.0,5.8],[-10.0,6.14],[-7.0,6.8],[2.0,7.0],[7.0,7.32],[25.0,6.8]],"max_water":60.0},"WH-MDC09H3E5":{"ref":"R410A","disp":24.0,"rf":25.8,"dp":31.0,"air":51.9,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,6.1],[-7.0,6.55],[2.0,6.85],[7.0,9.0],[12.0,9.3]],"max_water":55.0},"WH-MDC09J3E5":{"ref":"R32","disp":24.0,"rf":25.8,"dp":32.0,"air":53.2,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.5],[-20.0,19.5],[-15.0,19.5],[-10.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[[-10.0,88.5],[-7.0,88.5],[2.0,76.5],[12.0,58.5],[25.0,58.5]],"max_heat":[[-22.0,4.7],[-20.0,6.43],[-15.0,7.76],[-10.0,7.0],[-7.0,7.5],[2.0,7.45],[7.0,9.15],[25.0,8.46]],"max_water":60.0},"WH-MXC09H3E8":{"ref":"R410A","disp":42.0,"rf":25.8,"dp":30.0,"air":76.8,"sc":1.0,"vi":0.0,"min_hz":[[-22.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-22.0,9.8],[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,13.6]],"max_water":55.0},"WH-MXC09J3E5":{"ref":"R32","disp":42.0,"rf":25.8,"dp":35.0,"air":69.2,"sc":1.0,"vi":0.0,"min_hz":[[-20.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.0],[12.0,19.0],[25.0,19.0]],"max_hz":[[-20.0,69.0],[-15.0,69.0],[-10.0,60.0],[-7.0,60.0],[2.0,49.0],[7.0,36.0],[12.0,36.0],[25.0,36.0]],"max_heat":[[-20.0,9.0],[-15.0,9.0],[-7.0,10.5],[2.0,10.8],[7.0,9.0],[25.0,11.0]],"max_water":60.0},"WH-MXC09J3E8":{"ref":"R32","disp":42.0,"rf":25.8,"dp":35.0,"air":69.2,"sc":1.0,"vi":0.0,"min_hz":[[-20.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.0],[12.0,19.0],[25.0,19.0]],"max_hz":[[-20.0,69.0],[-15.0,69.0],[-10.0,60.0],[-7.0,60.0],[2.0,49.0],[7.0,36.0],[12.0,36.0],[25.0,36.0]],"max_heat":[[-20.0,9.0],[-15.0,9.0],[-7.0,10.5],[2.0,10.8],[7.0,9.0],[25.0,11.0]],"max_water":60.0},"WH-MXC12H9E8":{"ref":"R410A","disp":42.0,"rf":34.4,"dp":50.0,"air":80.0,"sc":1.0,"vi":0.0,"min_hz":[[-22.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-22.0,10.9],[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.0],[25.0,13.6]],"max_water":55.0},"WH-MXC12J6E5":{"ref":"R32","disp":42.0,"rf":34.4,"dp":55.0,"air":76.8,"sc":1.0,"vi":0.0,"min_hz":[[-20.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.0],[12.0,19.0],[25.0,19.0]],"max_hz":[[-20.0,82.0],[-15.0,82.0],[-10.0,82.0],[-7.0,82.0],[2.0,68.0],[7.0,46.0],[12.0,46.0],[25.0,46.0]],"max_heat":[[-20.0,12.0],[-15.0,12.0],[-7.0,13.5],[2.0,14.5],[7.0,12.0],[25.0,12.0]],"max_water":60.0},"WH-MXC12J9E8":{"ref":"R32","disp":42.0,"rf":34.4,"dp":55.0,"air":76.8,"sc":1.0,"vi":0.0,"min_hz":[[-20.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.0],[12.0,19.0],[25.0,19.0]],"max_hz":[[-20.0,82.0],[-15.0,82.0],[-10.0,82.0],[-7.0,82.0],[2.0,68.0],[7.0,46.0],[12.0,46.0],[25.0,46.0]],"max_heat":[[-20.0,12.0],[-15.0,12.0],[-7.0,13.5],[2.0,14.5],[7.0,12.0],[25.0,12.0]],"max_water":60.0},"WH-MXC16H9E8":{"ref":"R410A","disp":65.0,"rf":45.9,"dp":84.0,"air":76.0,"sc":1.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,16.0],[-7.0,16.0],[2.0,16.0],[7.0,16.0],[16.0,16.0],[25.0,16.0]],"max_water":55.0},"WH-MXC16J9E8":{"ref":"R32","disp":65.0,"rf":45.9,"dp":93.0,"air":95.1,"sc":1.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,15.3],[-20.0,16.0],[-15.0,16.0],[-7.0,19.0],[2.0,20.6],[7.0,16.0],[25.0,16.0]],"max_water":60.0},"WH-UD03HE5":{"ref":"R410A","disp":13.2,"rf":9.2,"dp":5.0,"air":28.9,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,3.2],[-7.0,3.2],[2.0,3.2],[7.0,3.2],[16.0,3.2],[25.0,3.2]],"max_water":55.0},"WH-UD03JE5":{"ref":"R32","disp":13.8,"rf":9.2,"dp":5.0,"air":28.9,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,15.0],[-20.0,15.0],[-15.0,15.0],[-10.0,15.0],[-7.0,15.0],[2.0,15.0],[7.0,15.0],[12.0,15.0],[25.0,15.0]],"max_hz":[],"max_heat":[[-22.0,2.0],[-20.0,2.52],[-15.0,3.2],[-7.0,3.3],[2.0,3.2],[7.0,3.2],[25.0,4.06]],"max_water":60.0},"WH-UD05HE5":{"ref":"R410A","disp":13.2,"rf":14.3,"dp":10.0,"air":31.8,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,18.0],[-7.0,18.0],[2.0,18.0],[7.0,18.0],[16.0,18.0],[25.0,18.0]],"max_hz":[],"max_heat":[[-15.0,4.2],[-7.0,4.2],[2.0,4.2],[7.0,5.0],[16.0,5.0],[25.0,5.0]],"max_water":55.0},"WH-UD05JE5":{"ref":"R32","disp":13.8,"rf":14.3,"dp":10.0,"air":31.8,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,13.5],[-20.0,13.5],[-15.0,13.5],[-10.0,13.5],[-7.0,13.5],[2.0,13.5],[7.0,13.5],[12.0,13.5],[25.0,13.5]],"max_hz":[[7.0,61.5],[12.0,57.5],[25.0,57.5]],"max_heat":[[-22.0,2.0],[-20.0,3.6],[-15.0,4.46],[-7.0,4.2],[2.0,4.2],[7.0,5.2],[25.0,5.6]],"max_water":60.0},"WH-UD07HE5":{"ref":"R410A","disp":24.0,"rf":20.1,"dp":17.0,"air":46.0,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,4.6],[-7.0,5.15],[2.0,6.6],[7.0,7.0],[25.0,7.0]],"max_water":55.0},"WH-UD07JE5":{"ref":"R32","disp":24.0,"rf":20.1,"dp":17.0,"air":45.3,"sc":0.0,"vi":0.0,"min_hz":[[-20.0,19.0],[-15.0,19.0],[-10.0,19.0],[-7.0,19.0],[2.0,19.0],[7.0,19.0],[12.0,19.0],[25.0,19.0]],"max_hz":[[-20.0,86.0],[-15.0,86.0]],"max_heat":[[-20.0,4.33],[-15.0,5.16],[-10.0,6.2],[-7.0,5.64],[2.0,6.85],[7.0,7.55],[25.0,7.0]],"max_water":60.0},"WH-UD09HE5":{"ref":"R410A","disp":24.0,"rf":25.8,"dp":26.0,"air":51.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,5.9],[-7.0,5.9],[2.0,6.7],[7.0,9.0],[25.0,9.0]],"max_water":55.0},"WH-UD09HE8":{"ref":"R410A","disp":42.0,"rf":25.8,"dp":30.0,"air":76.8,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,8.65],[-7.0,9.35],[2.0,9.31],[7.0,9.0],[25.0,9.0]],"max_water":55.0},"WH-UD09JE5":{"ref":"R32","disp":24.0,"rf":25.8,"dp":26.0,"air":53.4,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.0],[-20.0,19.0],[-15.0,19.0],[-10.0,19.0],[-7.0,19.0],[2.0,19.0],[7.0,19.0],[12.0,19.0],[25.0,19.0]],"max_hz":[[-22.0,95.0],[-20.0,95.0],[-15.0,95.0]],"max_heat":[[-22.0,4.7],[-20.0,6.2],[-15.0,7.58],[-10.0,6.2],[-7.0,6.39],[2.0,7.26],[7.0,9.44],[25.0,8.71]],"max_water":60.0},"WH-UD12HE5":{"ref":"R410A","disp":42.0,"rf":34.4,"dp":51.0,"air":80.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,7.4],[-15.0,9.3],[-7.0,10.4],[2.0,11.8],[7.0,12.0],[25.0,12.0]],"max_water":55.0},"WH-UD12HE8":{"ref":"R410A","disp":42.0,"rf":34.4,"dp":52.0,"air":80.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,7.4],[-15.0,9.3],[-7.0,10.4],[2.0,11.8],[7.0,12.0],[25.0,12.0]],"max_water":55.0},"WH-UD16HE5":{"ref":"R410A","disp":42.0,"rf":45.9,"dp":62.0,"air":90.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,10.6],[-10.0,8.7],[-7.0,11.9],[2.0,13.5],[7.0,16.0],[25.0,16.0]],"max_water":55.0},"WH-UD16HE8":{"ref":"R410A","disp":42.0,"rf":45.9,"dp":82.0,"air":90.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,10.6],[-10.0,8.7],[-7.0,11.9],[2.0,13.5],[7.0,16.0],[25.0,16.0]],"max_water":55.0},"WH-UDZ03KE5":{"ref":"R32","disp":13.8,"rf":9.2,"dp":6.0,"air":28.9,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,15.5],[-20.0,15.5],[-15.0,15.5],[-10.0,15.5],[-7.0,15.5],[2.0,15.5],[7.0,15.5],[12.0,15.5],[25.0,15.5]],"max_hz":[],"max_heat":[[-22.0,2.0],[-20.0,2.52],[-15.0,3.2],[-7.0,3.3],[2.0,3.2],[7.0,3.2],[25.0,4.06]],"max_water":60.0},"WH-UDZ05KE5":{"ref":"R32","disp":22.0,"rf":14.3,"dp":10.0,"air":35.3,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.5],[-20.0,19.5],[-15.0,19.5],[-10.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[[2.0,53.5]],"max_heat":[[-22.0,3.99],[-20.0,4.05],[-15.0,5.0],[-7.0,5.0],[2.0,5.0],[7.0,5.0],[25.0,6.53]],"max_water":60.0},"WH-UDZ07KE5":{"ref":"R32","disp":22.0,"rf":20.1,"dp":18.0,"air":43.2,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.5],[-20.0,19.5],[-15.0,19.5],[-10.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-22.0,4.72],[-20.0,4.45],[-15.0,5.6],[-10.0,6.18],[-7.0,5.75],[2.0,6.85],[7.0,7.0],[25.0,7.15]],"max_water":60.0},"WH-UDZ09KE5":{"ref":"R32","disp":22.0,"rf":25.8,"dp":28.0,"air":52.7,"sc":0.0,"vi":0.0,"min_hz":[[-22.0,19.5],[-20.0,19.5],[-15.0,19.5],[-10.0,19.5],[-7.0,19.5],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-22.0,4.72],[-20.0,4.95],[-15.0,7.4],[-10.0,6.04],[-7.0,6.25],[2.0,7.26],[7.0,9.0],[25.0,9.16]],"max_water":60.0},"WH-UDZ09KE8":{"ref":"R32","disp":42.0,"rf":25.8,"dp":32.0,"air":64.9,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,8.5],[-20.0,8.2],[-15.0,8.5],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,9.0]],"max_water":60.0},"WH-UDZ12KE8":{"ref":"R32","disp":42.0,"rf":34.4,"dp":55.0,"air":76.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,8.0],[-20.0,8.8],[-15.0,9.1],[-10.0,8.51],[-7.0,10.1],[2.0,11.5],[7.0,12.1],[25.0,12.0]],"max_water":60.0},"WH-UDZ16KE8":{"ref":"R32","disp":65.0,"rf":45.9,"dp":64.0,"air":100.1,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,10.2],[-20.0,10.1],[-15.0,10.5],[-10.0,10.0],[-7.0,11.6],[2.0,13.2],[7.0,16.0],[25.0,16.0]],"max_water":60.0},"WH-UQ09HE8":{"ref":"R410A","disp":42.0,"rf":25.8,"dp":30.0,"air":76.8,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,13.6]],"max_water":55.0},"WH-UQ12HE8":{"ref":"R410A","disp":42.0,"rf":34.4,"dp":52.0,"air":80.0,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.0],[25.0,13.6]],"max_water":55.0},"WH-UQ16HE8":{"ref":"R410A","disp":65.0,"rf":45.9,"dp":80.0,"air":76.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,16.0],[-7.0,16.0],[2.0,16.0],[7.0,16.0],[16.0,16.0],[25.0,16.0]],"max_water":55.0},"WH-UX09HE5":{"ref":"R410A","disp":42.0,"rf":25.8,"dp":30.0,"air":76.8,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,13.6]],"max_water":55.0},"WH-UX09HE8":{"ref":"R410A","disp":42.0,"rf":25.8,"dp":30.0,"air":76.8,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,13.6]],"max_water":55.0},"WH-UX12HE5":{"ref":"R410A","disp":42.0,"rf":34.4,"dp":52.0,"air":80.0,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.0],[25.0,13.6]],"max_water":55.0},"WH-UX12HE8":{"ref":"R410A","disp":42.0,"rf":34.4,"dp":52.0,"air":80.0,"sc":0.0,"vi":0.0,"min_hz":[[-15.0,35.0],[-10.0,35.0],[-7.0,35.0],[2.0,35.0],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[],"max_heat":[[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.0],[25.0,13.6]],"max_water":55.0},"WH-UX16HE8":{"ref":"R410A","disp":65.0,"rf":45.9,"dp":80.0,"air":76.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-15.0,16.0],[-7.0,16.0],[2.0,16.0],[7.0,16.0],[16.0,16.0],[25.0,16.0]],"max_water":55.0},"WH-UXZ09KE5":{"ref":"R32","disp":42.0,"rf":25.8,"dp":32.0,"air":64.9,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,8.0],[-20.0,8.8],[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,11.3]],"max_water":60.0},"WH-UXZ09KE8":{"ref":"R32","disp":42.0,"rf":25.8,"dp":32.0,"air":64.9,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,8.0],[-20.0,8.8],[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,11.3]],"max_water":60.0},"WH-UXZ12KE5":{"ref":"R32","disp":42.0,"rf":34.4,"dp":57.0,"air":76.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,8.0],[-20.0,11.5],[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.1],[25.0,12.0]],"max_water":60.0},"WH-UXZ12KE8":{"ref":"R32","disp":42.0,"rf":34.4,"dp":55.0,"air":76.0,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,8.0],[-20.0,11.5],[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.1],[25.0,12.0]],"max_water":60.0},"WH-UXZ16KE8":{"ref":"R32","disp":65.0,"rf":45.9,"dp":64.0,"air":100.1,"sc":0.0,"vi":0.0,"min_hz":[],"max_hz":[],"max_heat":[[-22.0,16.09],[-20.0,16.0],[-15.0,16.0],[-7.0,16.0],[2.0,16.0],[7.0,16.0],[25.0,16.0]],"max_water":60.0},"WH-WDG05LE5":{"ref":"R290","disp":42.0,"rf":14.3,"dp":18.0,"air":45.0,"sc":0.0,"vi":0.0,"min_hz":[[-25.0,35.0],[-22.0,35.0],[-20.0,35.0],[-15.0,35.0],[-10.0,35.0],[-7.0,25.0],[2.0,16.5],[7.0,16.5],[12.0,16.5],[25.0,16.5]],"max_hz":[[-25.0,64.0],[-22.0,64.0],[-20.0,64.0],[-15.0,64.0],[-10.0,52.0],[-7.0,52.0],[2.0,49.0],[7.0,35.0]],"max_heat":[[-25.0,3.8],[-22.0,4.5],[-20.0,4.9],[-15.0,5.0],[-7.0,5.0],[2.0,5.0],[7.0,5.0],[25.0,5.0]],"max_water":75.0},"WH-WDG07LE5":{"ref":"R290","disp":42.0,"rf":20.1,"dp":25.0,"air":51.0,"sc":0.0,"vi":0.0,"min_hz":[[-25.0,40.0],[-22.0,40.0],[-20.0,40.0],[-17.0,40.0],[-15.0,40.0],[-10.0,25.0],[-7.0,25.0],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[[-25.0,77.0],[-22.0,77.0],[-20.0,77.0],[-17.0,77.0],[-15.0,77.0],[-10.0,63.0],[-7.0,63.0],[2.0,68.0],[7.0,49.0],[12.0,45.0],[25.0,45.0]],"max_heat":[[-25.0,4.75],[-22.0,5.3],[-20.0,5.5],[-15.0,6.0],[-10.0,6.2],[-7.0,5.8],[2.0,6.85],[7.0,7.0],[25.0,7.0]],"max_water":75.0},"WH-WDG09LE5":{"ref":"R290","disp":42.0,"rf":25.8,"dp":25.0,"air":74.0,"sc":0.0,"vi":0.0,"min_hz":[[-25.0,40.0],[-22.0,40.0],[-20.0,40.0],[-15.0,40.0],[2.0,19.5],[7.0,19.5],[12.0,19.5],[25.0,19.5]],"max_hz":[[-25.0,94.0],[-22.0,94.0],[-20.0,94.0],[-15.0,94.0],[-10.0,82.0],[-7.0,82.0],[2.0,72.0],[7.0,65.0],[12.0,62.0],[25.0,62.0]],"max_heat":[[-25.0,6.4],[-22.0,6.8],[-20.0,7.2],[-15.0,7.6],[-7.0,7.0],[2.0,7.0],[7.0,9.0],[25.0,9.0]],"max_water":75.0},"WH-WXG09ME5":{"ref":"R290","disp":null,"rf":25.8,"dp":40.0,"air":83.0,"sc":0.0,"vi":1.0,"min_hz":[],"max_hz":[],"max_heat":[[-20.0,8.2],[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0]],"max_water":55.0},"WH-WXG09ME8":{"ref":"R290","disp":null,"rf":25.8,"dp":40.0,"air":83.0,"sc":0.0,"vi":1.0,"min_hz":[[-25.0,16.0],[-22.0,16.0],[-20.0,16.0],[-15.0,16.0],[-10.0,16.0],[-7.0,16.0],[2.0,16.0],[7.0,16.0],[12.0,16.0],[25.0,16.0]],"max_hz":[],"max_heat":[[-25.0,8.2],[-20.0,8.2],[-15.0,9.0],[-7.0,9.0],[2.0,9.0],[7.0,9.0],[25.0,9.0]],"max_water":75.0},"WH-WXG12ME5":{"ref":"R290","disp":null,"rf":34.4,"dp":40.0,"air":76.63306961256137,"sc":0.0,"vi":1.0,"min_hz":[],"max_hz":[],"max_heat":[[-25.0,10.5],[-20.0,11.2],[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.0],[25.0,12.0]],"max_water":75.0},"WH-WXG12ME8":{"ref":"R290","disp":null,"rf":34.4,"dp":40.0,"air":92.0,"sc":0.0,"vi":1.0,"min_hz":[],"max_hz":[],"max_heat":[[-25.0,10.5],[-20.0,11.2],[-15.0,12.0],[-7.0,12.0],[2.0,12.0],[7.0,12.0],[25.0,12.0]],"max_water":75.0},"WH-WXG16ME8":{"ref":"R290","disp":null,"rf":45.9,"dp":40.0,"air":108.0,"sc":0.0,"vi":1.0,"min_hz":[],"max_hz":[],"max_heat":[[-25.0,14.2],[-20.0,14.2],[-15.0,16.0],[-7.0,16.0],[2.0,16.0],[7.0,16.0],[25.0,16.0]],"max_water":75.0}}}""")

def units(): return sorted(MODEL["units"])
def predict(unit,heat_kw,outdoor_c,humidity_pct,return_c,flow_lpm):
    if unit not in MODEL["units"]: raise ValueError(f"{unit}: unknown unit. See units().")
    u=MODEL["units"][unit]; args=(heat_kw,outdoor_c,humidity_pct,return_c,flow_lpm); scalar=all(np.ndim(v)==0 for v in args)
    q,t,rh,tr,fl=[np.atleast_1d(a).astype(float).copy() for a in np.broadcast_arrays(*args)]
    if not all(np.isfinite(a).all() for a in (q,t,rh,tr,fl)): raise ValueError("inputs must be finite numbers")
    if (q<=0).any() or (fl<=0).any(): raise ValueError("heat_kw and flow_lpm must be above 0")
    # sensors report humidity relative to liquid water, the model uses ice below 0 C
    rh=np.where(t<0,np.minimum(rh*611.2*np.exp(17.62*t/(243.12+t))/psat_w(t),100),rh)
    one=np.ones_like(q); ref=np.full(len(q),u["ref"]); wo=tr+q/(fl/60*4.186)
    X=dict(tout=t,rh=rh,tret=tr,flow=fl,ref=ref,disp=one*(np.nan if u["disp"] is None else u["disp"]),**{k:one*u[k] for k in ("rf","dp","air","sc","vi")})
    s=Twin([MODEL["theta"][n] for n in NAMES]).state(q,X)
    e=s["elec"]; at=lambda k,z:np.interp(t,*zip(*u[k])) if u[k] else one*z
    lo,hi,cap=at("min_hz",0.),at("max_hz",np.inf),at("max_heat",np.inf); hz=np.clip(s["f"],lo,hi); warn=[]
    for i in range(len(q)):
        w=[]
        if q[i]>1.05*cap[i]: w.append(f"above published capacity ({cap[i]:.1f} kW)")
        if s["f"][i]<.9*lo[i]: w.append(f"below the reported minimum of {lo[i]:.0f} Hz: the unit would probably cycle")
        if s["f"][i]>1.1*hi[i]: w.append(f"above the reported maximum of {hi[i]:.0f} Hz")
        if wo[i]>u["max_water"]+1: w.append(f"supply water {wo[i]:.0f} C is above the tested range")
        if t[i]>15 or t[i]<-22: w.append("outdoor temperature outside the fitted range (-22 to 15 C)")
        warn.append("; ".join(w))
    r=dict(elec_kw=e,hz=hz,hz_model=s["f"],cop=q/e,supply_c=wo,defrost_loss=s["defrost"],warning=warn)
    return {k:(v[0] if k=="warning" else float(v[0])) if scalar else v for k,v in r.items()}
if __name__=="__main__":
    print(predict("WH-MDC09J3E5",heat_kw=5,outdoor_c=2,humidity_pct=84,return_c=30,flow_lpm=25.8))
