"""Bulgarian EPC register: cleaning, climate, energy prediction and register evaluation.

Modules
-------
config      shared settings (paths, seeds, models, feature sets)
cleaning    clean and validate the raw SEDA export
climate     settlement, climate zone and heating degree-days of every record
pools       climate-assigned register and training data
prediction  feature sets, imputation, models, cross-validation
scoring     train the models and compute the metrics
importance  permutation feature importance
epc_class   EPC class (A-G) and worst-performing buildings from predicted energy
figures     figures of the paper

The numbered scripts in pipeline/ run these steps in order (see run_all.py).
"""
