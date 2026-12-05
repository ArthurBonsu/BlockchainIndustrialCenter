"""
seq2seq_model.py — encoder-decoder LSTM forecaster with Monte Carlo Dropout.

Implements Stage 3 (trajectory forecasting) and Stage 4 (Bayesian confidence
bounds) of the AUNet predictive pipeline. Seq2SeqForecaster is instantiated
in two configurations built from the same architecture, so the ablation
between them isolates exactly one factor — the cascade auxiliary input —
rather than comparing two different models:

  - full AUNet forecaster: encoder/decoder driven by [U_net, cascade_aux]
  - temporal-only ablation (stands in for Wu et al. 2024's lack of a
    comparable failure-propagation stage): identical architecture,
    encoder/decoder driven by U_net alone, with the Cox/GNN-derived
    cascade auxiliary input withheld

mc_dropout_bounds() produces the dropout-only predictive interval, and
backtest_residual_sigma() / calibrated_interval() combine it with a
backtested residual-variance term (Kendall and Gal, 2017) to correct for
the dropout-only interval's under-coverage, as discussed in the
manuscript's Network-Level Uncertainty Trajectory results.
"""
import numpy as np
import torch
import torch.nn as nn


class Encoder(nn.Module):
    def __init__(self, in_dim, hidden, dropout=0.2):
        super().__init__()
        self.lstm = nn.LSTM(in_dim, hidden, batch_first=True, dropout=0.0)
        self.drop = nn.Dropout(dropout)

    def forward(self, x):
        x = self.drop(x)
        _, (h, c) = self.lstm(x)
        return h, c


class Decoder(nn.Module):
    def __init__(self, in_dim, hidden, dropout=0.2):
        super().__init__()
        self.lstm = nn.LSTM(in_dim, hidden, batch_first=True)
        self.drop = nn.Dropout(dropout)
        self.out = nn.Linear(hidden, 1)

    def step(self, x_t, h, c):
        x_t = self.drop(x_t)
        out, (h, c) = self.lstm(x_t, (h, c))
        y = self.out(out)
        return y, h, c


class Seq2SeqForecaster(nn.Module):
    """in_dim=2 -> full AUNet (U_net + cascade_aux); in_dim=1 -> temporal-only proxy."""
    def __init__(self, in_dim=2, hidden=24, dropout=0.2):
        super().__init__()
        self.in_dim = in_dim
        self.encoder = Encoder(in_dim, hidden, dropout)
        self.decoder = Decoder(in_dim, hidden, dropout)

    def forward(self, enc_x, horizon, cascade_future=None, teacher=None):
        """
        enc_x: (B, T_enc, in_dim)
        cascade_future: (B, horizon) auxiliary series for future steps, or None
        teacher: (B, horizon) ground truth for teacher forcing during training, or None
        """
        B = enc_x.shape[0]
        h, c = self.encoder(enc_x)
        last_u = enc_x[:, -1, 0:1]  # (B,1) last observed U_net
        preds = []
        for t in range(horizon):
            if self.in_dim == 2:
                aux_t = (cascade_future[:, t:t + 1] if cascade_future is not None
                         else torch.zeros_like(last_u))
                dec_in = torch.cat([last_u, aux_t], dim=1).unsqueeze(1)
            else:
                dec_in = last_u.unsqueeze(1)
            y, h, c = self.decoder.step(dec_in, h, c)
            y = y.squeeze(1)
            preds.append(y)
            last_u = teacher[:, t:t + 1] if teacher is not None else y
        return torch.cat(preds, dim=1)  # (B, horizon)


def make_windows(series, aux, T_enc, horizon):
    X, AUX_ENC, AUX_FUT, Y = [], [], [], []
    n = len(series)
    for i in range(n - T_enc - horizon + 1):
        X.append(series[i:i + T_enc])
        AUX_ENC.append(aux[i:i + T_enc])
        AUX_FUT.append(aux[i + T_enc:i + T_enc + horizon])
        Y.append(series[i + T_enc:i + T_enc + horizon])
    return (np.array(X), np.array(AUX_ENC), np.array(AUX_FUT), np.array(Y))


def train_forecaster(series: np.ndarray, aux: np.ndarray, T_enc=30, horizon=14,
                      use_aux=True, epochs=300, lr=1e-2, hidden=24, dropout=0.2,
                      seed=0):
    torch.manual_seed(seed)
    np.random.seed(seed)
    split = max(int(0.80 * len(series)), T_enc + horizon + 5)

    train_series, test_series = series[:split], series
    X, AE, AF, Y = make_windows(train_series, aux[:split], T_enc, horizon)
    X = torch.tensor(X, dtype=torch.float32)
    AE = torch.tensor(AE, dtype=torch.float32)
    AF = torch.tensor(AF, dtype=torch.float32)
    Y = torch.tensor(Y, dtype=torch.float32)

    in_dim = 2 if use_aux else 1
    enc_x = torch.stack([X, AE], dim=-1) if use_aux else X.unsqueeze(-1)

    model = Seq2SeqForecaster(in_dim=in_dim, hidden=hidden, dropout=dropout)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    lossf = nn.MSELoss()

    model.train()
    for ep in range(epochs):
        opt.zero_grad()
        cascade_future = AF if use_aux else None
        teacher = Y if ep < epochs * 0.7 else None  # scheduled sampling: teacher-force early, free-run later
        pred = model(enc_x, horizon, cascade_future=cascade_future, teacher=teacher)
        loss = lossf(pred, Y)
        loss.backward()
        opt.step()

    # ---- inference: single-shot forecast from the end of the training window ----
    enc_window = series[split - T_enc:split]
    aux_window = aux[split - T_enc:split]
    aux_future_hold = np.full(horizon, aux[split - 1])  # hold last observed aux constant (documented assumption)

    enc_t = torch.tensor(enc_window, dtype=torch.float32).view(1, T_enc, 1)
    aux_t = torch.tensor(aux_window, dtype=torch.float32).view(1, T_enc, 1)
    enc_x_inf = torch.cat([enc_t, aux_t], dim=-1) if use_aux else enc_t
    aux_fut_t = torch.tensor(aux_future_hold, dtype=torch.float32).view(1, horizon) if use_aux else None

    model.eval()
    with torch.no_grad():
        point_pred = model(enc_x_inf, horizon, cascade_future=aux_fut_t).numpy().ravel()

    actual = test_series[split:split + horizon]
    n_cmp = min(len(actual), len(point_pred))

    return dict(model=model, split=split, point_pred=point_pred[:n_cmp],
                actual=actual[:n_cmp], enc_x_inf=enc_x_inf, aux_fut_t=aux_fut_t,
                horizon=horizon)


def backtest_residual_sigma(model: Seq2SeqForecaster, series, aux, T_enc, horizon,
                             split, use_aux, n_windows=15):
    """
    Rolling-origin backtest WITHIN the training region (never touches the real
    test window) to estimate per-horizon-step forecast error std. MC-Dropout
    alone only captures the model's epistemic (parameter) uncertainty; it does
    not capture systematic bias / distribution shift, which a point forecast
    can still have even with low dropout variance. Combining the two
    (sigma_total = sqrt(sigma_dropout^2 + sigma_backtest^2)) is the standard
    way to get a calibrated interval (Kendall & Gal, 2017) rather than an
    over-confident one.
    """
    model.eval()
    errs = [[] for _ in range(horizon)]
    starts = np.linspace(T_enc, max(T_enc + 1, split - horizon - 1), num=n_windows, dtype=int)
    starts = sorted(set(starts.tolist()))
    for origin in starts:
        if origin + horizon > split or origin - T_enc < 0:
            continue
        enc_w = series[origin - T_enc:origin]
        aux_w = aux[origin - T_enc:origin]
        enc_t = torch.tensor(enc_w, dtype=torch.float32).view(1, T_enc, 1)
        aux_t = torch.tensor(aux_w, dtype=torch.float32).view(1, T_enc, 1)
        enc_x = torch.cat([enc_t, aux_t], dim=-1) if use_aux else enc_t
        aux_fut = (torch.tensor(np.full(horizon, aux[origin - 1]), dtype=torch.float32).view(1, horizon)
                   if use_aux else None)
        with torch.no_grad():
            pred = model(enc_x, horizon, cascade_future=aux_fut).numpy().ravel()
        actual_w = series[origin:origin + horizon]
        for k in range(min(horizon, len(actual_w))):
            errs[k].append(actual_w[k] - pred[k])
    sigma_bt = np.array([np.std(e) if len(e) > 1 else 0.0 for e in errs])
    return sigma_bt


def mc_dropout_bounds(model: Seq2SeqForecaster, enc_x_inf, horizon, aux_fut_t=None, n_samples=100):
    """Real Monte Carlo Dropout: keep dropout ACTIVE at inference, run N
    stochastic forward passes, compute predictive mean/std -> 90% CI."""
    model.train()  # keeps nn.Dropout active
    preds = []
    with torch.no_grad():
        for _ in range(n_samples):
            p = model(enc_x_inf, horizon, cascade_future=aux_fut_t).numpy().ravel()
            preds.append(p)
    preds = np.array(preds)  # (n_samples, horizon)
    mu = preds.mean(axis=0)
    sigma_dropout = preds.std(axis=0)
    model.eval()
    return dict(mu=mu, sigma_dropout=sigma_dropout, ensemble=preds)


def calibrated_interval(mu, sigma_dropout, sigma_backtest):
    sigma_total = np.sqrt(sigma_dropout ** 2 + sigma_backtest ** 2)
    lower = np.clip(mu - 1.645 * sigma_total, 0, None)
    upper = np.clip(mu + 1.645 * sigma_total, 0, None)
    return dict(sigma_total=sigma_total, lower=lower, upper=upper)
