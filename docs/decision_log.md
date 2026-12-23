# Methodological decisions

Choices that are not obvious from the code, with their evidence. Numbers refer to the SEDA export
of 17 July 2026.

## Data cleaning

| Topic | Decision and evidence |
|---|---|
| Certificate numbers | Of the records sharing a certificate number, only the most recent is kept (597 removed). The numbers are not strictly unique: many of the 584 shared numbers belong to different buildings. An alternative cleaning without this rule was tested (Random Forest, one seed): the national R² changes by at most 0.004 and the MdAPE by at most 0.3 points. |
| Upper limit of delivered energy | 2,000 kWh/m²/yr for every carrier: about 15 times the median and above the 99.8th percentile. It also excludes 18 wood-heated records between 2,000 and about 7,300 that may be genuine, since delivered energy counts the fuel before combustion. |
| Lower limit of delivered energy | Values between 0 and 1 kWh/m²/yr are excluded: their primary energy is normal, so only the delivered field is wrong. |
| Buildings before 1850 | Excluded (10 records, e.g. a Roman bath): there is no comparable stock to learn from, and their extreme age made the MLP diverge. |
| CO₂ intensity above 1.0 kg/kWh | Set to missing and the record kept (871 records). The value is impossible: the highest carrier factor of any of the regulations is 0.819 kg/kWh. The energy values of these records are normal. |
| Cooled volume larger than heated volume | Excluded (44 records): the cooled space is part of the conditioned volume. |
| More than 50 storeys | Excluded (16 records): GFA / footprint implies an entry error. |
| Building type corrected by name | 84 residential records whose name identifies an office, bank, hotel or shop are reassigned to administrative and kept. |
| Footprint of 0 | Treated as missing and imputed. It occurs almost only for design-phase certificates, so left as 0 it would reveal the certificate type to the Deployable model. |

Every check was compared with the other energy field, the class and the certificate type before it was
adopted, because a threshold on a single column also flags plausible buildings.

## Climate

| Topic | Decision and evidence |
|---|---|
| Degree-days | The regulation's value for the town (Table 1); else that of the municipality's seat town; else the value of the climate zone (Table 2). Table 1 is preferred because it accounts for altitude. |
| Climate in the models | Used as input features. The energy values are not corrected for climate. |

## Models and evaluation

| Topic | Decision and evidence |
|---|---|
| Features | One column per piece of information. Repeating a variable in several forms (year, age, decade) changes R² by at most 0.006 and hides its importance. |
| Construction year in Deployable | It is not in the Bulgarian cadastre; the National Statistical Institute holds it. |
| Imputation | Median of the building type, computed once on all records from input variables only, never from the target. |
| Cross-validation | 5-fold out-of-fold predictions, repeated with five seeds: a single 80/20 split gave contradictory conclusions. |
| MLP | Size variables are log-transformed: a few very large buildings otherwise make it extrapolate to absurd values. |
| Metric for segments | MdAPE. R² depends on the spread within the segment, and the RMSE is dominated by a few very large errors. |
| Worst performers | Shares of EPBD 2024/1275, Art. 9 (43% residential, 16% non-residential), reported for in-use certificates and compared with rankings that need no model. |
