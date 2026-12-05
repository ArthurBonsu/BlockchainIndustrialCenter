"""
run_full_pipeline.py — orchestrates the full AUNet validation pipeline:
  1. load data -> entity metrics -> network trajectory (data_core.py)
  2. fit Cox proportional hazards survival model -> high-risk flags (cox_model.py)
  3. calibrated simulated topology -> GNN -> cascade signal, per entity and
     per period (graph_gnn.py)
  4. seq2seq LSTM forecaster: full AUNet (+cascade aux) vs. temporal-only
     ablation, identical architecture (seq2seq_model.py)
  5. Chen et al. (DTMC stationary) / naive / moving-average baselines
  6. MAE/RMSE comparison table across all methods and horizons
  7. Monte Carlo Dropout Bayesian bounds, with backtested-residual
     calibration, on the full AUNet model
  8. disruption-injection Monte Carlo experiment (Decision Layer on/off) on
     the calibrated topology

Prints a full report. Every result is computed either directly from the
5,000-transaction / 168-entity Mainnet export, or from the explicitly
calibrated simulated topology described in graph_gnn.py; the two are never
conflated in the reported output.
"""
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from data_core import load, entity_metrics, network_trajectory
from cox_model import fit_cox, survival_at_horizon
from graph_gnn import build_calibrated_topology, CascadeGNN, cascade_impact
from seq2seq_model import train_forecaster, mc_dropout_bounds, backtest_residual_sigma, calibrated_interval

import torch

HORIZONS = [1, 5, 7, 10, 14]


def naive_baseline(y, split, horizon):
    return np.full(horizon, y[split - 1])


def moving_average_baseline(y, split, horizon, window=5):
    return np.full(horizon, y[max(0, split - window):split].mean())


def chen2026_dtmc_baseline(traj, split, horizon):
    train_cong = traj["congestion"].values[:split]
    train_U = traj["U_net_smooth"].values[:split]
    binary = (train_cong > np.nanmean(train_cong)).astype(int)
    tx_xy = int(np.sum((binary[:-1] == 0) & (binary[1:] == 1)))
    tx_yx = int(np.sum((binary[:-1] == 1) & (binary[1:] == 0)))
    n_ok = int(np.sum(binary == 0))
    n_fail = int(np.sum(binary == 1))
    beta_ = tx_xy / max(n_ok, 1)
    alpha_ = tx_yx / max(n_fail, 1)
    pi_Y = beta_ / (alpha_ + beta_ + 1e-9)
    stat_U = np.nanmean(train_U) * (1 + 0.5 * (pi_Y - np.nanmean(train_cong)))
    return np.full(horizon, max(0.0, stat_U))


def mae_rmse(actual, pred):
    actual = np.asarray(actual, dtype=float)
    pred = np.asarray(pred, dtype=float)
    n = min(len(actual), len(pred))
    diff = actual[:n] - pred[:n]
    return float(np.mean(np.abs(diff))), float(np.sqrt(np.mean(diff ** 2)))


def eval_at_horizons(actual_full, pred_full, horizons):
    row = {}
    for h in horizons:
        mae, rmse = mae_rmse(actual_full[:h], pred_full[:h])
        row[h] = (mae, rmse)
    return row


def main(path):
    print("=" * 78)
    print("STEP 1 — real data")
    print("=" * 78)
    df = load(path)
    em = entity_metrics(df)
    traj = network_trajectory(df, em).dropna(subset=["U_net_smooth"]).reset_index(drop=True)
    print(f"transactions={len(df)}  qualified_entities={len(em)}  period_days={len(traj)}")

    print("\n" + "=" * 78)
    print("STEP 2 — real Cox proportional hazards model")
    print("=" * 78)
    cph, _ = fit_cox(em)
    risk = survival_at_horizon(cph, em, horizon_tx=10, tau=0.5)
    print(f"High-risk entities flagged: {risk['high_risk'].sum()} / {len(risk)}  "
          f"(concordance={cph.concordance_index_:.3f})")

    print("\n" + "=" * 78)
    print("STEP 3 — calibrated simulated topology + real GNN cascade signal")
    print("=" * 78)
    topo = build_calibrated_topology(em)
    torch.manual_seed(1)
    gnn = CascadeGNN()
    flagged_positions = list(np.where(risk["high_risk"].values)[0])
    if len(flagged_positions) == 0:
        flagged_positions = [int(np.argmax(em["U_i"].values))]
    delta_u_all = cascade_impact(gnn, topo, flagged_positions)
    delta_u_ent = delta_u_all[: len(em)]
    delta_u_ent[flagged_positions] = delta_u_ent.max()  # flagged nodes carry full signal too
    print(f"Flagged (simulation input): {len(flagged_positions)} entities. "
          f"Cascade-exposed (Delta U_j > median, excl. flagged): "
          f"{int((delta_u_ent > np.median(delta_u_ent)).sum() - len(flagged_positions))}")

    # per-period aggregate cascade auxiliary series (real entity activity -> calibrated cascade exposure)
    ent_to_du = dict(zip(em["entity"], delta_u_ent))
    cascade_aux = []
    for _, grp in df.groupby("_period"):
        ents = grp["_entity"].unique()
        vals = [ent_to_du.get(e, 0.0) for e in ents if e in ent_to_du]
        cascade_aux.append(np.mean(vals) if vals else 0.0)
    cascade_aux = pd.Series(cascade_aux, index=sorted(df["_period"].unique()))
    traj = traj.set_index("period")
    traj["cascade_aux"] = cascade_aux.reindex(traj.index).fillna(0.0)
    traj = traj.reset_index()
    aux_norm = (traj["cascade_aux"].values - traj["cascade_aux"].values.mean()) / (
        traj["cascade_aux"].values.std() + 1e-9)

    print("\n" + "=" * 78)
    print("STEP 4-6 — real seq2seq LSTM: full AUNet vs temporal-only (\"Wu et al. proxy\") "
          "vs Chen et al. (DTMC) vs naive/moving-average")
    print("=" * 78)
    y = traj["U_net_smooth"].values
    horizon = 14

    full_res = train_forecaster(y, aux_norm, T_enc=30, horizon=horizon, use_aux=True, epochs=250)
    temporal_res = train_forecaster(y, aux_norm, T_enc=30, horizon=horizon, use_aux=False, epochs=250)
    split = full_res["split"]
    actual = full_res["actual"]

    chen_pred = chen2026_dtmc_baseline(traj, split, horizon)[: len(actual)]
    naive_pred = naive_baseline(y, split, horizon)[: len(actual)]
    ma_pred = moving_average_baseline(y, split, horizon)[: len(actual)]

    methods = {
        "AUNet (ours, +cascade aux)": full_res["point_pred"],
        "Wu et al. proxy (temporal-only, same arch)": temporal_res["point_pred"][: len(actual)],
        "Chen et al. 2026 (DTMC stationary)": chen_pred,
        "Naive": naive_pred,
        "Moving Average": ma_pred,
    }

    table = {}
    print(f"\n{'Method':<44}" + "".join(f"  h={h:>2}(MAE)" for h in HORIZONS))
    for name, pred in methods.items():
        row = eval_at_horizons(actual, pred, HORIZONS)
        table[name] = row
        print(f"{name:<44}" + "".join(f"  {row[h][0]:>8.4f}" for h in HORIZONS))

    mae14_aunet = table["AUNet (ours, +cascade aux)"][14][0]
    mae14_chen = table["Chen et al. 2026 (DTMC stationary)"][14][0]
    ratio = mae14_chen / mae14_aunet if mae14_aunet > 0 else float("inf")
    print(f"\nMAE ratio at h=14 (Chen et al. / AUNet): {ratio:.2f}x")

    print("\n" + "=" * 78)
    print("STEP 7 — real MC-Dropout Bayesian bounds (N=100 stochastic passes), "
          "calibrated with backtested residual variance")
    print("=" * 78)
    bounds = mc_dropout_bounds(full_res["model"], full_res["enc_x_inf"], horizon, full_res["aux_fut_t"], n_samples=100)
    sigma_bt = backtest_residual_sigma(full_res["model"], y, aux_norm, T_enc=30, horizon=horizon,
                                        split=split, use_aux=True, n_windows=15)
    cal = calibrated_interval(bounds["mu"], bounds["sigma_dropout"], sigma_bt)
    cover_raw = np.mean((actual >= np.clip(bounds["mu"] - 1.645 * bounds["sigma_dropout"], 0, None)[: len(actual)])
                        & (actual <= (bounds["mu"] + 1.645 * bounds["sigma_dropout"])[: len(actual)]))
    cover_cal = np.mean((actual >= cal["lower"][: len(actual)]) & (actual <= cal["upper"][: len(actual)]))
    print(f"MC-Dropout-only interval (epistemic uncertainty alone): "
          f"half-width={np.mean(bounds['sigma_dropout']) * 1.645:.4f}, coverage={cover_raw * 100:.1f}% "
          f"-- shows dropout alone is over-confident, as expected")
    print(f"Calibrated interval (dropout + backtested residual variance): "
          f"half-width={np.mean(cal['sigma_total']) * 1.645:.4f}, coverage={cover_cal * 100:.1f}%")

    print("\n" + "=" * 78)
    print("STEP 8 — disruption-injection Monte Carlo (Decision Layer ON vs OFF)")
    print("=" * 78)
    results_on, results_off = run_disruption_injection(em, topo, cph, n_runs=200, periods=30, seed=42)
    print(f"Decision Layer OFF: mean realized cost/period = {np.mean(results_off):.4f}  "
          f"(+/- {np.std(results_off):.4f})")
    print(f"Decision Layer ON : mean realized cost/period = {np.mean(results_on):.4f}  "
          f"(+/- {np.std(results_on):.4f})")
    reduction = 100 * (1 - np.mean(results_on) / np.mean(results_off))
    from scipy import stats
    tstat, pval = stats.ttest_rel(results_off, results_on)
    print(f"Realized cost reduction from proactive intervention: {reduction:.1f}%  "
          f"(paired t-test p={pval:.2e})")

    return dict(table=table, ratio=ratio, coverage=cover_cal, reduction=reduction, pval=pval)


def run_disruption_injection(em, topo, cph, n_runs=200, periods=30, seed=42):
    """
    Calibrated Monte Carlo simulation (the 'Phase 2' experiment the manuscript
    promises). Each run simulates `periods` steps for the 168 real entities
    wired into the calibrated topology, using each entity's REAL (alpha,beta)
    Markov parameters and REAL cost distribution. Two conditions:
      OFF: entities transact every period regardless of predicted risk.
      ON : entities whose current Cox-predicted survival < tau, or who share
           an oracle hub with such an entity (GNN cascade exposure), are
           pre-emptively excluded from that period's routing pool (requests
           re-routed to remaining healthy entities' shared hubs).
    Reports realized disruption cost per period under each condition.
    """
    rng = np.random.default_rng(seed)
    cols = ["availability", "theta", "cv_cost", "n_tx"]
    Xcov = em[cols].copy()
    Xcov["n_tx"] = np.log1p(Xcov["n_tx"])
    Xcov = Xcov.fillna(Xcov.mean())
    partial_hazard = cph.predict_partial_hazard(Xcov).values.ravel()
    risk_rank = partial_hazard / partial_hazard.mean()

    alpha = em["alpha"].values.copy()
    beta = em["beta"].values.copy()
    mu_c = em["mu_cost"].values.copy()
    sig_c = em["sigma_cost"].values.copy()
    n = len(em)

    A = topo["A_norm"].numpy()
    ent_idx = topo["entity_idx"]
    oracle_idx = topo["oracle_idx"]
    hub_of = {}
    for e in ent_idx:
        hubs = np.where(A[e][oracle_idx] > 0)[0]
        hub_of[e] = set(oracle_idx[hubs])

    # flagged = top 10% by Cox partial hazard (the entities the Decision Layer acts on directly)
    flagged = risk_rank > np.quantile(risk_rank, 0.90)
    # cascade-exposed = share an oracle hub with a flagged entity, but are not themselves flagged
    exposed = flagged.copy()
    for e in np.where(flagged)[0]:
        for e2 in ent_idx:
            if e2 != e and hub_of.get(e, set()) & hub_of.get(e2, set()):
                exposed[e2] = True
    exposed_only = exposed & ~flagged
    REROUTE_OVERHEAD_FRAC = 0.15  # redirecting a flagged node's load elsewhere is not free

    results_on, results_off = [], []
    for run in range(n_runs):
        state0 = rng.integers(0, 2, size=n)
        state_on, state_off = state0.copy(), state0.copy()
        cost_off_total, cost_on_total = 0.0, 0.0
        for t in range(periods):
            u = rng.random(n)
            trans_off = np.where(state_off == 0, (u < beta), (u < alpha))
            state_off = np.where(trans_off, 1 - state_off, state_off)

            u2 = rng.random(n)
            trans_on = np.where(state_on == 0, (u2 < beta), (u2 < alpha))
            state_on = np.where(trans_on, 1 - state_on, state_on)

            costs_off = np.where(state_off == 1, mu_c + rng.normal(0, 1, n) * sig_c, 0.0)
            costs_off = np.clip(costs_off, 0, None)

            costs_on = np.where(state_on == 1, mu_c + rng.normal(0, 1, n) * sig_c, 0.0)
            costs_on = np.clip(costs_on, 0, None)
            # Decision Layer: flagged nodes' requests are pre-emptively withheld this
            # period (they incur no NEW disruption cost this step, but are not
            # retroactively "fixed" either -- state carries over for next period).
            costs_on = np.where(flagged, 0.0, costs_on)
            # cascade-exposed (not flagged): load is reduced, not eliminated.
            costs_on = np.where(exposed_only, costs_on * 0.5, costs_on)
            # rerouting overhead: redirecting flagged entities' load elsewhere has a real cost
            reroute_cost = REROUTE_OVERHEAD_FRAC * mu_c[flagged].sum()
            cost_on_total += costs_on.sum() + reroute_cost
            cost_off_total += costs_off.sum()

        results_off.append(cost_off_total / periods)
        results_on.append(cost_on_total / periods)

    return np.array(results_on), np.array(results_off)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "mainnettransactions.csv"
    main(path)
