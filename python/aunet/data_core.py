"""
data_core.py — data loading and entity/network statistics for AUNet.

Loads the Etherscan Mainnet export (5,000 transactions, Dec 2020 - Jan 2022)
and derives, per entity with at least `min_tx` transactions: Markov chain
availability (alpha, beta), node-level uncertainty U_i, cost statistics
(mean/variance/coefficient of variation), newsvendor cost-model quantities
(S*, E[cost]), and survival-analysis fields (duration, event) used by
cox_model.py. network_trajectory() aggregates these into the daily
network-level uncertainty index U_net(t).
"""
import numpy as np
import pandas as pd
from scipy.stats import norm

COL = {
    "unix_ts":   "UnixTimestamp",
    "from_addr": "From",
    "to_addr":   "To",
    "fee_eth":   "TxnFee(ETH)",
    "fee_usd":   "TxnFee(USD)",
    "eth_price": "Historical $Price/Eth",
    "status":    "Status",
    "errcode":   "ErrCode",
}


def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, low_memory=False)
    rename = {v: k for k, v in COL.items() if v in df.columns}
    df = df.rename(columns=rename)
    df["_ts"] = pd.to_datetime(df["unix_ts"], unit="s", errors="coerce")

    err = pd.Series(False, index=df.index)
    if "errcode" in df.columns:
        err |= df["errcode"].notna() & (df["errcode"].astype(str).str.strip() != "")
    if "status" in df.columns:
        s = df["status"].astype(str).str.strip().str.lower()
        err |= s.isin(["1", "error", "failed", "fail"])
    df["_error"] = err.astype(int)

    df["_fee_gwei"] = (pd.to_numeric(df.get("fee_eth", 0), errors="coerce").fillna(0) * 1e9)
    df["_fee_usd"] = pd.to_numeric(df.get("fee_usd", 0), errors="coerce").fillna(0)
    df["_entity"] = df["from_addr"].astype(str).str.strip().str.lower()

    df = df.dropna(subset=["_ts"]).sort_values("_ts").reset_index(drop=True)
    df["_period"] = df["_ts"].dt.to_period("D")
    return df


def entity_metrics(df: pd.DataFrame, min_tx: int = 3) -> pd.DataFrame:
    rows = []
    for entity, grp in df.groupby("_entity"):
        grp = grp.sort_values("_ts")
        e_arr = grp["_error"].values
        n_tx = len(e_arr)
        if n_tx < min_tx:
            continue

        tx_xy = int(np.sum((e_arr[:-1] == 0) & (e_arr[1:] == 1)))
        tx_yx = int(np.sum((e_arr[:-1] == 1) & (e_arr[1:] == 0)))
        n_ok = int(np.sum(e_arr == 0))
        n_f = int(np.sum(e_arr == 1))

        beta_i = tx_xy / max(n_ok, 1)
        alpha_i = tx_yx / max(n_f, 1)
        pi_y = beta_i / (alpha_i + beta_i + 1e-9)
        avail_i = 1.0 - pi_y

        costs = grp["_fee_gwei"].values
        mu_c = costs.mean()
        sig_c = costs.std(ddof=1) if len(costs) > 1 else 0.0
        cv_c = sig_c / (mu_c + 1e-9)
        theta_i = n_f / max(n_tx, 1)

        U_i = (1.0 - avail_i) * (1.0 + theta_i) * (1.0 + cv_c)
        R_i = 1.0 - theta_i

        h = mu_c * 0.10
        m = mu_c * 0.25
        crit = m / (m + h + 1e-9)
        S_star = mu_c + sig_c * norm.ppf(crit)
        E_cost = (h + m) * sig_c * norm.pdf(norm.ppf(crit))

        # survival-analysis fields consumed by cox_model.py
        first_fail_idx = np.argmax(e_arr) if n_f > 0 else n_tx - 1
        duration = int(first_fail_idx) + 1       # tx-index of first failure, or censor at last tx
        event = int(n_f > 0)                     # 1 = observed failure, 0 = censored (never failed)

        rows.append(dict(
            entity=entity, n_tx=n_tx, n_fail=n_f,
            alpha=alpha_i, beta=beta_i, pi_Y=pi_y,
            availability=avail_i, theta=theta_i,
            mu_cost=mu_c, sigma_cost=sig_c, cv_cost=cv_c,
            U_i=U_i, R_i=R_i, h=h, m=m, S_star=S_star, E_cost=E_cost,
            duration=duration, event=event,
        ))
    em = pd.DataFrame(rows).sort_values("U_i", ascending=False).reset_index(drop=True)
    return em


def network_trajectory(df: pd.DataFrame, em: pd.DataFrame) -> pd.DataFrame:
    em2 = em.copy()
    em2["rank"] = em2["R_i"].rank(ascending=False)
    em2["w_i"] = em2["R_i"] / em2["rank"]
    em2["w_i"] /= em2["w_i"].sum()
    u_map = dict(zip(em2["entity"], em2["U_i"]))
    w_map = dict(zip(em2["entity"], em2["w_i"]))

    records = []
    for period, grp in df.groupby("_period"):
        ents = grp["_entity"].unique()
        w_U = sum(w_map.get(e, 0) * u_map.get(e, 0) for e in ents)
        cong = grp["_error"].mean()
        fees = grp["_fee_gwei"]
        c_var = fees.std() / (fees.mean() + 1e-9)
        redund = 1.0 / max(len(ents), 1)
        g_net = 0.4 * cong + 0.4 * c_var + 0.2 * redund
        records.append(dict(
            period=period, ts=period.start_time, n_tx=len(grp),
            n_fail=int(grp["_error"].sum()), n_active=len(ents),
            congestion=cong, cost_variance=c_var,
            U_net=w_U + g_net,
            mean_fee_gwei=fees.mean(), mean_fee_usd=grp["_fee_usd"].mean(),
        ))
    traj = pd.DataFrame(records).sort_values("ts").reset_index(drop=True)
    w = max(3, len(traj) // 15)
    traj["U_net_smooth"] = traj["U_net"].rolling(w, min_periods=1, center=True).mean()
    return traj


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "mainnettransactions.csv"
    df = load(path)
    em = entity_metrics(df)
    traj = network_trajectory(df, em)
    print(f"transactions={len(df)}  qualified_entities={len(em)}  periods={len(traj)}")
    print(em[["entity", "n_tx", "n_fail", "availability", "U_i", "R_i", "duration", "event"]].head(8))
    print(traj[["ts", "U_net", "U_net_smooth"]].head(5))
