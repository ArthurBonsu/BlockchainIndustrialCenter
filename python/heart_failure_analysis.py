#!/usr/bin/env python3
"""
heart_failure_analysis.py
Experiments for: "Explainable Machine Learning in Cardiology: Prognosis
versus LVEF-Based Phenotyping with Tree-Based Models" (Paper ID 132).

Everything runs on the UCI Heart Failure Clinical Records CSV
(heart_failure_clinical_records_dataset.csv, 299 rows). Nothing is downloaded.

    pip install numpy pandas scipy scikit-learn xgboost lightgbm catboost
    python heart_failure_analysis.py --csv heart_failure_clinical_records_dataset.csv
    python heart_failure_analysis.py --csv data.csv --out results --repeats 10 --quick

Every table is written as CSV into --out, with run_info.json (seeds, package
versions, data hash) so that the numbers in the paper can be traced and reproduced.

What it answers (reviewer points in brackets):
  T1  LVEF regression with a mean-predictor baseline, repeated CV, CIs   [R1.4 R4.M3]
  T2  3-class phenotype, majority baseline, balanced acc, pooled recall,
      and a variant WITH ejection fraction                               [R1.4 R3.5 R5.2 R5.3]
  T3  Mortality WITH and WITHOUT ejection fraction, same splits,
      AUC CIs, paired test, Brier vs prevalence, calibration slope/int.  [R1.3 R1.5 R4.M5 R4.M8 R5.2 R5.4]
  T4  Per-stratum n and performance for the five stratifications         [R1.6 R3.4 R4.M4 R5.5]
  T5  Hold-out (60 patients) with the split fully specified              [R1.11 R4.M4]
  T6  Attribution stability across seeds + permutation importance        [R4.M6 R5.6]
  T7  Calibration bins with counts (out-of-fold, real cohort)            [R1.7 R3.6]
  Optional: --cox   Cox regression baseline (needs lifelines)            [R4.M7 R5.8]
"""
import argparse, hashlib, json, platform, sys, warnings
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, brier_score_loss,
                             confusion_matrix, f1_score, mean_absolute_error,
                             mean_squared_error, r2_score, recall_score, roc_auc_score)
from sklearn.model_selection import (KFold, RepeatedKFold, RepeatedStratifiedKFold,
                                     StratifiedKFold, train_test_split)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight

warnings.filterwarnings("ignore")
SEED = 42
FEATURES = ["age", "anaemia", "creatinine_phosphokinase", "diabetes", "high_blood_pressure",
            "platelets", "serum_creatinine", "serum_sodium", "sex", "smoking"]   # 10 non-LVEF
EF = "ejection_fraction"
CLASSES = ["HFrEF", "HFmrEF", "HFpEF"]


# ----------------------------------------------------------------------------- data
def load(csv):
    df = pd.read_csv(csv)
    need = set(FEATURES + [EF, "DEATH_EVENT", "time"])
    if need - set(df.columns):
        sys.exit(f"CSV is missing columns: {sorted(need - set(df.columns))}")
    df = df[(df[EF] >= 5) & (df[EF] <= 85)].dropna(subset=FEATURES + [EF, "DEATH_EVENT"]).reset_index(drop=True)
    df["phenotype"] = np.where(df[EF] <= 40, 0, np.where(df[EF] < 50, 1, 2))   # HFrEF/HFmrEF/HFpEF
    return df


# ----------------------------------------------------------------------------- models
def make_models(kind, seed=SEED, quick=False):
    """Fixed hyper-parameters exactly as in the manuscript. Boosting libraries are optional."""
    n = 100 if quick else None
    m = {}
    if kind == "reg":
        m["Ridge"] = Ridge(alpha=1.0)
        m["Random Forest"] = RandomForestRegressor(n_estimators=n or 250, max_depth=6, random_state=seed, n_jobs=-1)
    else:
        m["Logistic Regression"] = LogisticRegression(max_iter=1000, class_weight="balanced")
        m["Random Forest"] = RandomForestClassifier(n_estimators=n or 250, max_depth=6, class_weight="balanced",
                                                    random_state=seed, n_jobs=-1)
    try:
        import xgboost as xgb
        m["XGBoost"] = (xgb.XGBRegressor if kind == "reg" else xgb.XGBClassifier)(
            n_estimators=n or 250, max_depth=4, learning_rate=0.03, subsample=0.8, random_state=seed, verbosity=0, n_jobs=1)
    except ImportError:
        pass
    try:
        import lightgbm as lgb
        kw = dict(n_estimators=n or 250, max_depth=4, learning_rate=0.03, random_state=seed, verbose=-1, n_jobs=1)
        m["LightGBM"] = lgb.LGBMRegressor(**kw) if kind == "reg" else lgb.LGBMClassifier(class_weight="balanced", **kw)
    except ImportError:
        pass
    try:
        import catboost as cb
        kw = dict(iterations=n or 350, depth=4, learning_rate=0.03, random_seed=seed, verbose=0, thread_count=1)
        m["CatBoost"] = cb.CatBoostRegressor(**kw) if kind == "reg" else cb.CatBoostClassifier(auto_class_weights="Balanced", **kw)
    except ImportError:
        pass
    return m


def pipe(model, cols):
    # All 10 predictors are numeric (binary ones coded 0/1), hence the "num__" prefix in the SHAP figures.
    pre = ColumnTransformer([("num", Pipeline([("imp", SimpleImputer(strategy="median")),
                                               ("sc", StandardScaler())]), cols)])
    return Pipeline([("pre", pre), ("model", model)])


def fit(p, X, y, balance=False):
    """XGBoost has no class_weight argument: balance through sample weights (documented in the paper)."""
    name = type(p.named_steps["model"]).__name__
    if balance and name == "XGBClassifier":
        return p.fit(X, y, model__sample_weight=compute_sample_weight("balanced", y))
    return p.fit(X, y)


def ci(x, level=0.95):
    x = np.asarray(x, float)
    lo, hi = np.percentile(x, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return float(np.mean(x)), float(np.std(x, ddof=1)), float(lo), float(hi)


# ----------------------------------------------------------------------------- T1 regression
def task_a(df, a):
    X, y = df[FEATURES], df[EF].values
    rows = []
    cv = list(RepeatedKFold(n_splits=10, n_repeats=a.repeats, random_state=SEED).split(X))
    models = {"Mean predictor": DummyRegressor(strategy="mean"), **make_models("reg", quick=a.quick)}
    for name, mdl in models.items():
        f = {"MAE": [], "RMSE": [], "R2": []}
        for tr, te in cv:
            p = clone(pipe(mdl, FEATURES)).fit(X.iloc[tr], y[tr]); pr = np.asarray(p.predict(X.iloc[te])).ravel().astype(int)
            f["MAE"].append(mean_absolute_error(y[te], pr)); f["RMSE"].append(mean_squared_error(y[te], pr) ** .5)
            f["R2"].append(r2_score(y[te], pr))
        r = {"model": name}
        for k, v in f.items():
            m, s, lo, hi = ci(v); r[k] = round(m, 3); r[k + "_SD"] = round(s, 3); r[k + "_CI95"] = f"[{lo:.3f}, {hi:.3f}]"
        rows.append(r)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- T2 phenotype
def task_b(df, a):
    rows, recalls = [], []
    for variant, cols in [("without EF (10 predictors)", FEATURES), ("with EF (11 predictors)", FEATURES + [EF])]:
        X, y = df[cols], df["phenotype"].values
        cv = list(RepeatedStratifiedKFold(n_splits=5, n_repeats=a.repeats, random_state=SEED).split(X, y))
        models = {"Majority class": DummyClassifier(strategy="most_frequent"), **make_models("clf", quick=a.quick)}
        for name, mdl in models.items():
            f = {"Accuracy": [], "BalancedAcc": [], "MacroF1": []}; oof = np.zeros((a.repeats, len(y)), int)
            for k, (tr, te) in enumerate(cv):
                p = fit(clone(pipe(mdl, cols)), X.iloc[tr], y[tr], balance=True); pr = np.asarray(p.predict(X.iloc[te])).ravel().astype(int)
                oof[k // 5, te] = pr
                f["Accuracy"].append(accuracy_score(y[te], pr)); f["BalancedAcc"].append(balanced_accuracy_score(y[te], pr))
                f["MacroF1"].append(f1_score(y[te], pr, average="macro", labels=[0, 1, 2], zero_division=0))
            r = {"variant": variant, "model": name}
            for k_, v in f.items():
                m, s, lo, hi = ci(v); r[k_] = round(m, 3); r[k_ + "_SD"] = round(s, 3); r[k_ + "_CI95"] = f"[{lo:.3f}, {hi:.3f}]"
            rows.append(r)
            # pooled out-of-fold per-class recall (averaged over repeats) -> far more cases than the 60-patient hold-out
            rec = np.mean([recall_score(y, oof[i], labels=[0, 1, 2], average=None, zero_division=0) for i in range(a.repeats)], axis=0)
            recalls.append({"variant": variant, "model": name, **{f"recall_{c}": round(float(v), 3) for c, v in zip(CLASSES, rec)},
                            "n_" + "_".join(CLASSES): "/".join(str(int((y == i).sum())) for i in range(3))})
    return pd.DataFrame(rows), pd.DataFrame(recalls)


# ----------------------------------------------------------------------------- T3 mortality (+ T7 calibration)
def calib_slope_intercept(y, p):
    p = np.clip(p, 1e-6, 1 - 1e-6); z = np.log(p / (1 - p)).reshape(-1, 1)
    lr = LogisticRegression(C=1e6, max_iter=1000).fit(z, y)
    return float(lr.coef_[0, 0]), float(lr.intercept_[0])


def task_c(df, a):
    y = df["DEATH_EVENT"].values
    prev = y.mean(); out, calib_rows, aucs = [], [], {}
    for variant, cols in [("with EF (11 predictors)", FEATURES + [EF]), ("without EF (10 predictors)", FEATURES)]:
        X = df[cols]
        cv = list(RepeatedStratifiedKFold(n_splits=5, n_repeats=a.repeats, random_state=SEED).split(X, y))   # SAME splits for both variants
        models = {"Prevalence only": DummyClassifier(strategy="prior"), **make_models("clf", quick=a.quick)}
        for name, mdl in models.items():
            f = {"AUC": [], "Accuracy": [], "F1@0.5": [], "Brier": []}; oofp = np.zeros((a.repeats, len(y)))
            for k, (tr, te) in enumerate(cv):
                p = fit(clone(pipe(mdl, cols)), X.iloc[tr], y[tr], balance=True); pp = p.predict_proba(X.iloc[te])[:, 1]
                oofp[k // 5, te] = pp
                f["AUC"].append(roc_auc_score(y[te], pp)); f["Brier"].append(brier_score_loss(y[te], pp))
                f["Accuracy"].append(accuracy_score(y[te], pp >= .5)); f["F1@0.5"].append(f1_score(y[te], pp >= .5, zero_division=0))
            aucs[(variant, name)] = np.array(f["AUC"])
            r = {"variant": variant, "model": name}
            for k_, v in f.items():
                m, s, lo, hi = ci(v); r[k_] = round(m, 3); r[k_ + "_SD"] = round(s, 3); r[k_ + "_CI95"] = f"[{lo:.3f}, {hi:.3f}]"
            # bootstrap CI on the pooled out-of-fold AUC (repeat 0)
            rng = np.random.default_rng(SEED); b = []
            for _ in range(a.boot):
                i = rng.integers(0, len(y), len(y))
                if len(set(y[i])) == 2: b.append(roc_auc_score(y[i], oofp[0][i]))
            r["pooledAUC_boot95"] = f"[{np.percentile(b, 2.5):.3f}, {np.percentile(b, 97.5):.3f}]"
            r["Brier_prevalence_ref"] = round(prev * (1 - prev), 3)
            if name not in ("Prevalence only",):
                sl, ic = calib_slope_intercept(y, oofp.mean(0)); r["calib_slope"] = round(sl, 3); r["calib_intercept"] = round(ic, 3)
            out.append(r)
            if name == "XGBoost" or (name == "Random Forest" and "XGBoost" not in models):
                bins = pd.qcut(oofp.mean(0), 5, duplicates="drop"); g = pd.DataFrame({"p": oofp.mean(0), "y": y, "bin": bins}).groupby("bin", observed=True)
                for b_, d in g:
                    lo, hi = stats.beta.interval(.95, d.y.sum() + .5, len(d) - d.y.sum() + .5)   # Jeffreys interval
                    calib_rows.append({"variant": variant, "model": name, "bin": str(b_), "n": len(d), "mean_pred": round(d.p.mean(), 3),
                                       "observed": round(d.y.mean(), 3), "obs_CI95": f"[{lo:.2f}, {hi:.2f}]"})
    # paired comparison on identical splits (repeated-CV folds are not independent: report as descriptive)
    pair = []
    for variant in ["with EF (11 predictors)", "without EF (10 predictors)"]:
        for m in [k[1] for k in aucs if k[0] == variant and k[1] not in ("Random Forest", "Prevalence only")]:
            d = aucs[(variant, "Random Forest")] - aucs[(variant, m)]
            w = stats.wilcoxon(d).pvalue if np.any(d != 0) else 1.0
            pair.append({"variant": variant, "comparison": f"Random Forest - {m}", "mean_AUC_diff": round(d.mean(), 4),
                         "diff_CI95": f"[{np.percentile(d, 2.5):.4f}, {np.percentile(d, 97.5):.4f}]", "wilcoxon_p(descriptive)": round(float(w), 4)})
    return pd.DataFrame(out), pd.DataFrame(calib_rows), pd.DataFrame(pair)


# ----------------------------------------------------------------------------- T4 strata
STRATA = {"age>=65": lambda d: d.age >= 65, "age<65": lambda d: d.age < 65,
          "diabetes or hypertension": lambda d: (d.diabetes == 1) | (d.high_blood_pressure == 1),
          "neither": lambda d: (d.diabetes == 0) & (d.high_blood_pressure == 0),
          "creatinine>=1.2": lambda d: d.serum_creatinine >= 1.2, "creatinine<1.2": lambda d: d.serum_creatinine < 1.2,
          "male": lambda d: d.sex == 1, "female": lambda d: d.sex == 0, "full cohort": lambda d: d.age > -1}


def strata(df, a):
    rows = []; reg = make_models("reg", quick=a.quick)["Random Forest"]
    clf = make_models("clf", quick=a.quick)["Random Forest"]
    for s, fn in STRATA.items():
        d = df[fn(df)].reset_index(drop=True); r = {"stratum": s, "n": len(d), "deaths": int(d.DEATH_EVENT.sum()),
                                                  "HFrEF/HFmrEF/HFpEF": "/".join(str(int((d.phenotype == i).sum())) for i in range(3))}
        try:   # Task A: R2 of Random Forest vs mean predictor
            cv = list(RepeatedKFold(n_splits=5, n_repeats=max(2, a.repeats // 2), random_state=SEED).split(d))
            r2 = [r2_score(d[EF].values[te], clone(pipe(reg, FEATURES)).fit(d[FEATURES].iloc[tr], d[EF].values[tr]).predict(d[FEATURES].iloc[te])) for tr, te in cv]
            r["TaskA_RF_R2"] = round(float(np.mean(r2)), 3)
        except Exception as e:
            r["TaskA_RF_R2"] = "n/a"
        mm = d.phenotype.value_counts(); r["TaskB_majority_acc"] = round(float(mm.max() / len(d)), 3)
        for task, ycol, cols in [("TaskC_RF_AUC_withEF", "DEATH_EVENT", FEATURES + [EF]), ("TaskC_RF_AUC_noEF", "DEATH_EVENT", FEATURES)]:
            if d[ycol].sum() >= 10 and (len(d) - d[ycol].sum()) >= 10:
                cv = list(RepeatedStratifiedKFold(n_splits=5, n_repeats=max(2, a.repeats // 2), random_state=SEED).split(d[cols], d[ycol]))
                v = [roc_auc_score(d[ycol].values[te], fit(clone(pipe(clf, cols)), d[cols].iloc[tr], d[ycol].values[tr], True).predict_proba(d[cols].iloc[te])[:, 1]) for tr, te in cv]
                r[task] = f"{np.mean(v):.3f} [{np.percentile(v, 2.5):.3f}, {np.percentile(v, 97.5):.3f}]"
            else:
                r[task] = "too few events"
        rows.append(r)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- T5 hold-out
def holdout(df, a):
    cols = FEATURES; X, y = df[cols], df["phenotype"].values
    tr, te = train_test_split(np.arange(len(df)), test_size=60, stratify=y, random_state=SEED)   # 60 patients, stratified, seed 42
    mdl = make_models("clf", quick=a.quick).get("XGBoost") or make_models("clf", quick=a.quick)["Random Forest"]
    p = fit(clone(pipe(mdl, cols)), X.iloc[tr], y[tr], True); pr = np.asarray(p.predict(X.iloc[te])).ravel().astype(int); name = type(mdl).__name__
    cm = pd.DataFrame(confusion_matrix(y[te], pr, labels=[0, 1, 2]), index=[f"true_{c}" for c in CLASSES], columns=[f"pred_{c}" for c in CLASSES])
    rep = pd.DataFrame({"class": CLASSES, "precision": precision(y[te], pr), "recall": recall_score(y[te], pr, labels=[0, 1, 2], average=None, zero_division=0),
                        "n": np.bincount(y[te], minlength=3)}).round(3)
    base = f1_score(y[te], np.zeros_like(y[te]), average="macro", labels=[0, 1, 2], zero_division=0)
    meta = {"model": name, "split": "train_test_split(test_size=60, stratify=phenotype, random_state=42)", "train_n": len(tr), "test_n": len(te),
            "accuracy": round(accuracy_score(y[te], pr), 3), "macroF1": round(f1_score(y[te], pr, average="macro", labels=[0, 1, 2], zero_division=0), 3),
            "always_HFrEF_accuracy": round(float((y[te] == 0).mean()), 3), "always_HFrEF_macroF1": round(base, 3),
            "note": "The hold-out is disjoint from the training rows used to fit this model; it is NOT part of the cross-validation tables."}
    return cm, rep, meta


def precision(y, p):
    from sklearn.metrics import precision_score
    return precision_score(y, p, labels=[0, 1, 2], average=None, zero_division=0)


# ----------------------------------------------------------------------------- T6 attribution stability
def stability(df, a):
    rows = []; y = df["DEATH_EVENT"].values; ranks = {}
    for cols_name, cols in [("mortality with EF", FEATURES + [EF]), ("mortality without EF", FEATURES)]:
        imps = []
        for seed in range(a.seeds):
            tr, te = train_test_split(np.arange(len(df)), test_size=.25, stratify=y, random_state=seed)
            m = RandomForestClassifier(n_estimators=100 if a.quick else 250, max_depth=6, class_weight="balanced", random_state=seed, n_jobs=-1)
            p = clone(pipe(m, cols)).fit(df[cols].iloc[tr], y[tr])
            pi = permutation_importance(p, df[cols].iloc[te], y[te], scoring="roc_auc", n_repeats=10, random_state=seed)
            imps.append(pi.importances_mean)
        imps = np.array(imps); mean = imps.mean(0)
        rho = [stats.spearmanr(imps[i], imps[j])[0] for i in range(len(imps)) for j in range(i + 1, len(imps))]
        for c, mu, sd in sorted(zip(cols, mean, imps.std(0, ddof=1)), key=lambda t: -t[1]):
            rows.append({"task": cols_name, "feature": c, "perm_importance_AUC_drop": round(mu, 4), "SD_over_seeds": round(sd, 4)})
        rows.append({"task": cols_name, "feature": "(mean pairwise Spearman rho of rankings across seeds)", "perm_importance_AUC_drop": round(float(np.mean(rho)), 3), "SD_over_seeds": ""})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- optional Cox
def cox(df):
    from lifelines import CoxPHFitter
    from lifelines.utils import concordance_index
    out = []
    for name, cols in [("Cox, ejection fraction + serum creatinine [Chicco & Jurman]", [EF, "serum_creatinine"]),
                       ("Cox, 10 non-LVEF predictors", FEATURES), ("Cox, 11 predictors", FEATURES + [EF])]:
        sc = []
        for tr, te in StratifiedKFold(5, shuffle=True, random_state=SEED).split(df, df.DEATH_EVENT):
            m = CoxPHFitter(penalizer=0.1).fit(df.iloc[tr][cols + ["time", "DEATH_EVENT"]], "time", "DEATH_EVENT")
            sc.append(concordance_index(df.iloc[te].time, -m.predict_partial_hazard(df.iloc[te][cols]), df.iloc[te].DEATH_EVENT))
        out.append({"model": name, "CV_c_index": round(float(np.mean(sc)), 3), "SD": round(float(np.std(sc, ddof=1)), 3)})
    return pd.DataFrame(out)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--csv", required=True, type=Path); ap.add_argument("--out", type=Path, default=Path("hf_results"))
    ap.add_argument("--repeats", type=int, default=10, help="CV repeats (default 10)")
    ap.add_argument("--boot", type=int, default=2000); ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--quick", action="store_true", help="fewer trees; for a smoke test only")
    ap.add_argument("--cox", action="store_true"); a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    df = load(a.csv); print(f"{len(df)} rows; phenotypes {np.bincount(df.phenotype).tolist()}; deaths {int(df.DEATH_EVENT.sum())}")
    def save(name, t):
        t.to_csv(a.out / f"{name}.csv", index=False); print(f"\n== {name} ==\n{t.to_string(index=False)}")
    save("T1_task_A_regression", task_a(df, a))
    t2, t2r = task_b(df, a); save("T2_task_B_phenotype", t2); save("T2b_pooled_per_class_recall", t2r)
    t3, t7, t3p = task_c(df, a); save("T3_task_C_mortality", t3); save("T3b_paired_AUC_comparisons", t3p); save("T7_calibration_bins", t7)
    save("T4_strata", strata(df, a))
    cm, rep, meta = holdout(df, a); save("T5_holdout_confusion", cm.reset_index()); save("T5_holdout_report", rep)
    (a.out / "T5_holdout_meta.json").write_text(json.dumps(meta, indent=2)); print(meta)
    save("T6_attribution_stability", stability(df, a))
    if a.cox:
        try: save("T8_cox_baseline", cox(df))
        except ImportError: print("pip install lifelines to run --cox")
    info = {"seed": SEED, "args": {k: str(v) for k, v in vars(a).items()}, "python": platform.python_version(),
            "csv_sha256": hashlib.sha256(a.csv.read_bytes()).hexdigest(), "packages": {}}
    for pkg in ["numpy", "pandas", "scipy", "sklearn", "xgboost", "lightgbm", "catboost", "lifelines"]:
        try: info["packages"][pkg] = __import__(pkg).__version__
        except Exception: pass
    (a.out / "run_info.json").write_text(json.dumps(info, indent=2)); print(f"\nAll tables written to {a.out.resolve()}")


if __name__ == "__main__":
    main()
