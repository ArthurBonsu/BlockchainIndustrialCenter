# AUNet validation pipeline

Implements and evaluates the four-stage AUNet predictive pipeline (Cox
proportional-hazards survival model, GNN cascade propagation, seq2seq
LSTM trajectory forecasting, Monte Carlo Dropout Bayesian bounds) and the
Decision Layer disruption-injection experiment described in the
manuscript, run against the Mainnet transaction export in
`../../mainnettransactions.csv`.

## Files

- `data_core.py` — loads the transaction data and computes per-entity
  Markov/cost/uncertainty statistics and the daily network-level
  uncertainty trajectory U_net(t).
- `cox_model.py` — Stage 1: Cox proportional hazards survival model
  (`lifelines.CoxPHFitter`) and high-risk entity flagging.
- `graph_gnn.py` — Stage 2: calibrated-simulation oracle-network topology
  and the graph convolutional network that produces the cascade signal.
- `seq2seq_model.py` — Stages 3-4: encoder-decoder LSTM forecaster (full
  AUNet and a temporal-only ablation on an identical architecture) with
  Monte Carlo Dropout and backtest-calibrated confidence bounds.
- `run_full_pipeline.py` — orchestrates all stages, reproduces the MAE/RMSE
  comparison table, the calibrated-interval coverage result, and the
  disruption-injection (Decision Layer on/off) experiment reported in the
  manuscript.

## Requirements

```
pip install -r requirements.txt
```

## Running

```
python run_full_pipeline.py ../../mainnettransactions.csv
```
