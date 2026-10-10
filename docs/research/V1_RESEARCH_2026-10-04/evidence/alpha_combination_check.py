import numpy as np
rng=np.random.default_rng(7)
def combine(R, d):
    # R: N x M, columns s=1..M (oldest..newest) -- image eqs (1)-(11)
    N,M=R.shape
    X=R-R.mean(axis=1,keepdims=True)                 # (1)
    sig=np.sqrt((X**2).mean(axis=1))                  # (2)
    Y=X/sig[:,None]                                   # (3)
    Y=Y[:,:M-1]                                       # (4)
    L=Y-Y.mean(axis=0,keepdims=True)                  # (5),(6)
    E=R[:,M-d:].mean(axis=1)                          # (7)
    En=E/sig                                          # (8)
    beta,*_=np.linalg.lstsq(L,En,rcond=None)          # (9) no intercept
    eps=En-L@beta
    w=eps/sig                                         # (10)
    w=w/np.abs(w).sum()                               # (11)
    return w, eps, np.linalg.matrix_rank(L), sig, En
for N,M in [(5,250),(20,250),(30,40),(500,60),(5000,60)]:
    R=rng.normal(0.0005,0.01,(N,M))*rng.uniform(0.5,2,(N,1))
    w,eps,rank,sig,En=combine(R,d=20)
    const=np.allclose(eps,eps.mean(),atol=1e-10)
    invvol=np.sign(En.mean())*(1/sig)/np.sum(1/sig)
    print(f"N={N:5d} M={M:4d} rank(Lambda)={rank:4d} residual_dof={N-rank:5d} residual_constant={const} weights==sign*invvol={np.allclose(w,invvol,atol=1e-9)} eps_std={eps.std():.2e}")
