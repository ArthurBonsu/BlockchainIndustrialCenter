"""Synthetic sensitivity cohort (n = 150, seed 999) and its evaluation with the models fitted on the real records.
Usage: python synthetic_cohort.py --csv heart_failure_clinical_records_dataset.csv --script heart_failure_analysis.py
"""
import argparse, importlib.util, json, warnings
import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score, brier_score_loss, precision_recall_fscore_support
warnings.filterwarnings("ignore")

def make_cohort(n=150, seed=999):
    r = np.random.default_rng(seed)
    d = pd.DataFrame({
        "age": np.clip(r.normal(72, 8, n), 40, 95),
        "serum_creatinine": r.lognormal(0.4, 0.3, n),
        "serum_sodium": r.normal(136, 3, n),
        "ejection_fraction": np.clip(r.normal(35, 12, n), 10, 75),
        "anaemia": r.binomial(1, 0.43, n), "diabetes": r.binomial(1, 0.42, n),
        "high_blood_pressure": r.binomial(1, 0.35, n), "sex": r.binomial(1, 0.65, n),
        "smoking": r.binomial(1, 0.32, n),
        "creatinine_phosphokinase": r.lognormal(6.0, 1.0, n),
        "platelets": np.clip(r.normal(263000, 97000, n), 25000, 850000)})
    # risk index: logit P(death) = -1.6 + 0.04 (age - 72) + 0.9 (creatinine - 1.5) - 0.05 (LVEF - 35)
    logit = -1.6 + 0.04 * (d.age - 72) + 0.9 * (d.serum_creatinine - 1.5) - 0.05 * (d.ejection_fraction - 35)
    d["p_true"] = 1 / (1 + np.exp(-logit))
    d["DEATH_EVENT"] = r.binomial(1, d.p_true)
    d["phenotype"] = np.where(d.ejection_fraction <= 40, 0, np.where(d.ejection_fraction < 50, 1, 2))
    return d

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--csv", required=True); ap.add_argument("--script", default="heart_failure_analysis.py")
    a = ap.parse_args()
    sp = importlib.util.spec_from_file_location("hfa", a.script); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    df = m.load(a.csv); s = make_cohort()
    cols11 = m.FEATURES + [m.EF]
    mm = m.make_models("clf")["XGBoost"]
    p = m.fit(m.pipe(mm, cols11), df[cols11], df.DEATH_EVENT.values, True)
    pr = p.predict_proba(s[cols11])[:, 1]
    out = {"n": len(s), "deaths": int(s.DEATH_EVENT.sum()), "AUC": roc_auc_score(s.DEATH_EVENT, pr),
           "Brier": brier_score_loss(s.DEATH_EVENT, pr), "Brier_prevalence_ref": float(s.DEATH_EVENT.mean() * (1 - s.DEATH_EVENT.mean())),
           "class_counts": np.bincount(s.phenotype, minlength=3).tolist()}
    mm = m.make_models("clf")["XGBoost"]
    q = m.fit(m.pipe(mm, m.FEATURES), df[m.FEATURES], df.phenotype.values, True)
    ph = np.asarray(q.predict(s[m.FEATURES])).ravel().astype(int)
    P, R, F, N = precision_recall_fscore_support(s.phenotype, ph, labels=[0, 1, 2], zero_division=0)
    out["P"], out["R"], out["F1"] = P.round(2).tolist(), R.round(2).tolist(), F.round(2).tolist()
    out["macro"] = [round(float(P.mean()), 2), round(float(R.mean()), 2), round(float(F.mean()), 2)]
    print(json.dumps(out, indent=1))
