"""
cox_model.py — Cox proportional hazards survival model for node failure risk.

Fits lifelines.CoxPHFitter on the qualified entities produced by
data_core.entity_metrics(), using:
  duration = tx-index of first observed failure (or censored at last tx if
             the entity never failed)
  event    = 1 if a failure was observed, 0 if censored
  covariates: availability, theta (historical disruption rate), cv_cost
              (cost variability), n_tx (transaction-volume load proxy)

survival_at_horizon() evaluates each entity's conditional survival
probability `horizon_tx` transactions beyond its last observed point and
flags high-risk entities (S_i < tau), implementing Stage 1 of the AUNet
predictive pipeline (Eq. survival_main in the manuscript).
"""
import numpy as np
import pandas as pd
from lifelines import CoxPHFitter


def fit_cox(em: pd.DataFrame) -> tuple[CoxPHFitter, pd.DataFrame]:
    cols = ["duration", "event", "availability", "theta", "cv_cost", "n_tx"]
    data = em[cols].copy()
    data["n_tx"] = np.log1p(data["n_tx"])  # stabilize scale
    data = data.replace([np.inf, -np.inf], np.nan).dropna()

    cph = CoxPHFitter(penalizer=0.05)
    cph.fit(data, duration_col="duration", event_col="event")
    return cph, data


def survival_at_horizon(cph: CoxPHFitter, em: pd.DataFrame, horizon_tx: int = 10,
                         tau: float = 0.5) -> pd.DataFrame:
    """
    For every qualified entity, predict S_i(t, t+horizon_tx | z_i) using the
    fitted baseline hazard and that entity's covariates, evaluated horizon_tx
    transactions beyond its last observed point. Flags high-risk entities
    (S_i < tau) exactly as Eq. (survival_main)/Stage 1 describes.
    """
    cols = ["availability", "theta", "cv_cost", "n_tx"]
    X = em[cols].copy()
    X["n_tx"] = np.log1p(X["n_tx"])
    X = X.fillna(X.mean())

    sf = cph.predict_survival_function(X)  # index = time, columns = entity row index
    out = em.copy()
    eval_times = []
    survs = []
    for i, row in em.reset_index(drop=True).iterrows():
        t0 = row["duration"]
        t1 = t0 + horizon_tx
        # nearest available time in the survival function index
        idx = sf.index.values
        t0n = idx[np.searchsorted(idx, t0, side="right") - 1] if len(idx) else t0
        t1n = idx[min(np.searchsorted(idx, t1, side="right"), len(idx) - 1)] if len(idx) else t1
        s_t0 = sf.iloc[:, i].loc[t0n] if t0n in sf.index else 1.0
        s_t1 = sf.iloc[:, i].loc[t1n] if t1n in sf.index else s_t0
        s_cond = (s_t1 / s_t0) if s_t0 > 1e-9 else 0.0
        eval_times.append(t1n)
        survs.append(float(np.clip(s_cond, 0, 1)))

    out["S_i_horizon"] = survs
    out["high_risk"] = out["S_i_horizon"] < tau
    return out


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from data_core import load, entity_metrics

    path = sys.argv[1] if len(sys.argv) > 1 else "mainnettransactions.csv"
    df = load(path)
    em = entity_metrics(df)
    cph, data = fit_cox(em)
    print(cph.print_summary())
    risk = survival_at_horizon(cph, em, horizon_tx=10, tau=0.5)
    print(f"\nHigh-risk entities flagged: {risk['high_risk'].sum()} / {len(risk)}")
    print(risk[["entity", "availability", "theta", "S_i_horizon", "high_risk"]].head(10))
