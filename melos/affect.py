"""Listener-calibrated valence/energy; no loudness-as-emotion surrogate."""

import numpy as np


def affect_model(events, vectors, minimum=8):
    labels = {}
    for event in events:
        if event["kind"] == "affect" and event["payload"]["entity_id"] in vectors:
            labels[event["payload"]["entity_id"]] = event
    report = {"recordings":len(labels), "minimum":minimum, "ready":False, "source":"actual listener affect labels", "event_ids":[event["id"] for event in labels.values()]}
    if len(labels) < minimum:
        report["reason"] = "insufficient distinct labeled recordings"
        return None, report
    # Keep consolidation bounded. Older raw labels remain in the event log.
    selected = list(labels.items())[-200:]
    x = np.array([vectors[entity] for entity,event in selected],dtype=np.float64)
    y = np.array([[event["payload"]["valence"],event["payload"]["energy"]] for entity,event in selected],dtype=np.float64)

    def fit(inputs,targets,alpha):
        xmean,ymean=inputs.mean(axis=0),targets.mean(axis=0)
        centered=inputs-xmean
        dual=np.linalg.solve(centered@centered.T+alpha*np.eye(len(inputs)),targets-ymean)
        return xmean,ymean,centered.T@dual

    baseline=np.array([(y.sum(axis=0)-target)/(len(y)-1) for target in y])
    best=None
    for alpha in (.01,.1,1.,10.):
        predictions=[]
        for held in range(len(x)):
            keep=np.arange(len(x))!=held
            xm,ym,weights=fit(x[keep],y[keep],alpha)
            predictions.append(np.clip((x[held]-xm)@weights+ym,-1,1))
        errors=((np.array(predictions)-y)**2).mean(axis=0)
        if best is None or errors.mean()<best[0].mean():
            best=(errors,alpha)
    errors,alpha=best
    null_errors=((baseline-y)**2).mean(axis=0)
    report.update({"leave_one_out_mse":errors.tolist(),"leave_one_out_mean_baseline_mse":null_errors.tolist(),"alpha":alpha,
                   "ready":bool(np.all(errors < null_errors) and np.all(null_errors > 1e-6)),
                   "limitations":"Small within-library calibration; alpha is selected on the same leave-one-out estimates. Exploratory gate, not an independently validated, artist-held-out or universal emotion model."})
    if not report["ready"]:
        report["reason"]="affect predictions do not beat the listener-mean baseline on both dimensions"
        return None,report
    xm,ym,weights=fit(x,y,alpha)
    return lambda vector: np.clip((vector-xm)@weights+ym,-1,1),report
