"""Learn two Gaussian latent regimes using log-space Baum-Welch and Viterbi."""
import numpy as np
from scipy.special import logsumexp
from core.errors import DomainError


def emission(sequence,means,variances):
    return -.5*(np.log(2*np.pi*variances)+(sequence[:,None]-means)**2/variances)


def posterior(emit,starts,transition):
    log_t=np.log(transition)
    fwd=np.empty_like(emit)
    bwd=np.zeros_like(emit)
    fwd[0]=np.log(starts)+emit[0]
    for i in range(1,len(emit)):
        fwd[i]=emit[i]+logsumexp(fwd[i-1,:,None]+log_t,axis=0)
    for i in range(len(emit)-2,-1,-1):
        bwd[i]=logsumexp(log_t+emit[i+1]+bwd[i+1],axis=1)
    likelihood=logsumexp(fwd[-1])
    membership=np.exp(fwd+bwd-likelihood)
    links=np.exp(fwd[:-1,:,None]+log_t+emit[1:,None,:]+bwd[1:,None,:]-likelihood)
    return membership,links


def train(series):
    sequences=[np.asarray(run,dtype=float) for run in series]
    flat=np.concatenate(sequences)
    means=np.quantile(flat,[.2,.82])
    if means[1]-means[0]<.2:
        raise DomainError(409,"Reference series do not distinguish two thermal regimes")
    variances=np.full(2,max(float(flat.var())/8,.005))
    starts=np.full(2,.5)
    transitions=np.array([[.85,.15],[.18,.82]])
    for _ in range(25):
        weighted=np.zeros(2)
        squares=np.zeros(2)
        mass=np.full(2,1e-8)
        links=np.full((2,2),.05)
        initial=np.full(2,.05)
        for seq in sequences:
            membership,moves=posterior(emission(seq,means,variances),starts,transitions)
            mass+=membership.sum(axis=0)
            weighted+=(membership*seq[:,None]).sum(axis=0)
            squares+=(membership*seq[:,None]**2).sum(axis=0)
            links+=moves.sum(axis=0)
            initial+=membership[0]
        means=weighted/mass
        variances=np.maximum(squares/mass-means**2,.0009)
        starts=initial/initial.sum()
        transitions=links/links.sum(axis=1,keepdims=True)
    return means,variances,starts,transitions


def decode(history,series):
    means,variances,starts,transitions=train(history)
    tail,details=decode_with_params(series,means,variances,starts,transitions)
    details["reference_sequences"]=len(history)
    return tail,details


def decode_with_params(series,means,variances,starts,transitions):
    """Viterbi decode against frozen model parameters (candidate trial or active version)."""
    means=np.asarray(means,dtype=float)
    variances=np.asarray(variances,dtype=float)
    starts=np.asarray(starts,dtype=float)
    transitions=np.asarray(transitions,dtype=float)
    emit=emission(np.asarray(series,dtype=float),means,variances)
    score=np.log(starts)+emit[0]
    parents=[]
    for point in emit[1:]:
        alternatives=score[:,None]+np.log(transitions)
        parents.append(np.argmax(alternatives,axis=0))
        score=alternatives.max(axis=0)+point
    path=[int(np.argmax(score))]
    for row in reversed(parents):
        path.append(int(row[path[-1]]))
    lower=int(np.argmin(means))
    states=["steady" if value==lower else "transition" for value in reversed(path)]
    tail=0
    for state in reversed(states):
        if state!="steady":
            break
        tail+=1
    return tail,{"states":states,"means":means.tolist(),"variances":variances.tolist(),
                 "transition_matrix":transitions.tolist()}
