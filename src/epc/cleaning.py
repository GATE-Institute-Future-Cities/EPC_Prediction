"""Clean and validate the national EPC register exported by SEDA.

Steps: rename the raw columns, drop older duplicates of re-issued certificates, harmonise the
building types, flag implausible values (energy ranges, geometry consistency, carrier-specific
checks, class consistency with the regulation thresholds), derive features (age, floors,
CO2 intensity, estimated main carrier, regulation period, ...) and mark every record that
passes all checks as quality_ok.

Input : raw SEDA export (.xlsx), e.g. Data/<raw SEDA export>.xlsx
Output: Output/01_cleaned_epc.xlsx with the sheets
        all_records  every record with its flags,
        ml_ready     records passing all checks,
        summary, per_category

Run with pipeline/01_clean_register.py (function run_pipeline).
"""

import pandas as pd
import numpy as np
from pathlib import Path

# ---------------------------------------------------------------------------
# Regulation in-force dates (Bulgarian State Gazette)
# ---------------------------------------------------------------------------
# Наредба РД-16-1058/2009:  in force 29.12.2009
# Наредба Е-РД-04-2/2016:   signed 22.01.2016, published 05.02.2016,
#                             in force 30 days later = 07.03.2016
# Наредба РД-02-20-3/2022:  published & in force 18.11.2022 (ДВ бр.92/2022),
#                             amended 10.01.2023 and 01.03.2024
REG_DATE_2016 = pd.Timestamp("2016-03-07")   # actual in-force date
REG_DATE_2022 = pd.Timestamp("2022-11-18")


# ============================================================================
# CONFIGURATION
# ============================================================================

# Column name mapping: raw SEDA (EN sheet) → standardised names
COL_MAP = {
    "Наименование": "name",
    "Област": "province",
    "Община": "municipality",
    "Населено място": "city",
    "Адрес": "address",
    "Година на въвеждане в експлоатация": "year_built",
    "Кадастрален идентификатор": "cadastral_id",
    "Тип": "building_type_raw",
    "Тип сертификат": "epc_type",           # Нова / Съществуваща
    "Клас актуално състояние": "class_current",
    "Клас след ЕСМ": "class_after_ecm",
    "Сертификат": "epc_number",
    "Дата на издаване на сертификата": "epc_date_issue",
    "Крайна дата на валидност на сертификата": "epc_date_expiry",
    "ЗП, m2": "footprint_m2",
    "Разг.застр. площ, m2": "gfa_m2",
    "Отопляема площ, m2": "heated_area_m2",
    "Отопляем обем, m3": "heated_vol_m3",
    "Oбем на охл., m3": "cooling_vol_m3",
    "Потребна енергия акт. състояние, KWh/m2": "ep_delivered_current",
    "Потребна енергия след ЕСМ, KWh/m2": "ep_delivered_after_ecm",
    "Първична акт. състояние, KWh/m2": "ep_primary_current",
    "Първична след ЕСМ, KWh/m2": "ep_primary_after_ecm",
    "Емисии CO2": "co2_current_tyr",
    "Генерирани СO2 след ЕСМ, т./год": "co2_after_ecm_tyr",
    "Потребна енергия акт.състояние, KWh/год.": "energy_total_current_kwh",
    "Потребна енергия след ЕСМ, KWh/год.": "energy_total_after_ecm_kwh",
    "Спестена потребна енергия, KWh/год.": "energy_saved_kwh",
    "Спестени средства, лв./год.": "funds_saved_bgn",
    "Спестени Со2, т./год.": "co2_saved_tyr",
    "Необходими инвестиции лв./год.": "investment_bgn",
    "Срок на откупуване, год.": "payback_years",
}

# Building type harmonisation: raw BG/EN types → 12 standard categories
building_type_MAP = {
    # Residential
    "Multi-family residential building/dormitory": "Residential - Multi-family",
    "Multi-family residential building/dormitory - Multi-family": "Residential - Multi-family",
    "Multi-family residential building/dormitory - Apartment complex": "Residential - Apartment-block",
    "Multi-family residential building/dormitory - Dormitory": "Residential - Apartment-block",
    "Multi-family residential building/dormitory - Single-family": "Residential - Single-family",
    "Single-family residential building": "Residential - Single-family",
    "Многофамилна жилищна сграда/общежитие": "Residential - Multi-family",
    "Многофамилна жилищна сграда/общежитие-Многофамилна": "Residential - Multi-family",
    "Многофамилна жилищна сграда/общежитие-Апартаментен комплекс": "Residential - Apartment-block",
    "Многофамилна жилищна сграда/общежитие-Общежитие": "Residential - Apartment-block",
    "Многофамилна жилищна сграда/общежитие-Еднофамилна": "Residential - Single-family",
    "Еднофамилна жилищна сграда": "Residential - Single-family",
    # Administrative
    "Administrative service buildings": "Administrative",
    "Сгради за административно обслужване": "Administrative",
    # Educational
    "Education and science buildings - schools": "Educational - schools",
    "Education and science buildings - kindergartens": "Educational - kindergartens",
    "Education and science buildings - universities": "Educational - universities",
    "Сгради за образование и наука - училища": "Educational - schools",
    "Сгради за образование и наука - детски градини": "Educational - kindergartens",
    "Сгради за образование и наука - унивеситети": "Educational - universities",
    # Healthcare
    "Healthcare buildings": "Healthcare",
    "Сгради в областта на здравеопазването": "Healthcare",
    # Commercial
    "Buildings in trade, public catering, services": "Commercial",
    "Buildings in trade, public catering, services - Shop": "Commercial",
    "Buildings in trade, public catering, services - Shops": "Commercial",
    "Buildings in trade, public catering, services - Mall": "Commercial",
    "Buildings in trade, public catering, services - Trade warehouses": "Commercial",
    "Сгради в областта на търговията,общественото хранене,услугите": "Commercial",
    "Сгради в областта на търговията,общественото хранене,услугите-Магазин": "Commercial",
    "Сгради в областта на търговията,общественото хранене,услугите-Магазини": "Commercial",
    "Сгради в областта на търговията,общественото хранене,услугите-Складове за търговия": "Commercial",
    "Сгради в областта на търговията,общественото хранене,услугите-МОЛ": "Commercial",
    # Cultural
    "Culture and arts buildings": "Cultural",
    "Culture and arts buildings - Community cultural center (chitalishte)": "Cultural",
    "Culture and arts buildings - Theater": "Cultural",
    "Culture and arts buildings - Museum": "Cultural",
    "Culture and arts buildings - Library": "Cultural",
    "Сгради в областта на културата и изкуството": "Cultural",
    "Сгради в областта на културата и изкуството-Читалище": "Cultural",
    "Сгради в областта на културата и изкуството-Театър": "Cultural",
    "Сгради в областта на културата и изкуството-Музей": "Cultural",
    "Сгради в областта на културата и изкуството-Библиотека": "Cultural",
    # Hospitality
    "Public service buildings - hospitality/hotels": "Hospitality",
    "Сгради за обществено обслужване в областта на хотелиерството": "Hospitality",
    # Sports
    "Sports buildings": "Sports",
    "Sports buildings - Hall": "Sports",
    "Sports buildings - Swimming pool": "Sports",
    "Сгради за спорт": "Sports",
    "Сгради за спорт-Зала": "Sports",
    "Сгради за спорт-Басейн": "Sports",
    # Individual-scale sub-types — categorised by function; has_individual_scale flag
    # is set in harmonise_building_types so class validation skips them
    "Скала с индивидуални граници на класовете-Административна сграда на дружество": "Administrative",
    "Скала с индивидуални граници на класовете-Правителствени сгради": "Administrative",
    "Скала с индивидуални граници на класовете-Пощи": "Administrative",
    "Скала с индивидуални граници на класовете-Магазини": "Commercial",
    "Скала с индивидуални граници на класовете-Складове за търговия": "Commercial",
    "Скала с индивидуални граници на класовете-Търговски центрове": "Commercial",
    "Скала с индивидуални граници на класовете-Многофункционални зали с културно просветно предназначение": "Cultural",
    "Скала с индивидуални граници на класовете-Обществени клубове": "Cultural",
    "Скала с индивидуални граници на класовете-Танцови зали": "Cultural",
    "Скала с индивидуални граници на класовете-Центрове за провеждане на конгреси, конференции": "Cultural",
    "Скала с индивидуални граници на класовете-Обществени бани, сауни": "Sports",
    # Ambiguous / no clean category fit — Mixed Use, flagged for review
}

# Наредба РД-02-20-3 / 2022: EPC class thresholds by building category (Annex 2)
# Values are PRIMARY ENERGY (kWh/m²/yr) upper bounds for each class.
# For "Scale with individual class boundaries" types, thresholds are computed
# per-building, so we skip automated validation for those.

CLASS_THRESHOLDS_2022 = {
    # Residential buildings (жилищни сгради)
    "Residential - Multi-family": {
        "A": (0, 90), "B": (90, 180), "C": (180, 235),
        "D": (235, 290), "E": (290, 363), "F": (363, 435), "G": (435, np.inf)
    },
    # Apartments same as multifamily
    "Residential - Apartment-block": {
        "A": (0, 90), "B": (90, 180), "C": (180, 235),
        "D": (235, 290), "E": (290, 363), "F": (363, 435), "G": (435, np.inf)
    },
    "Residential - Single-family": {
        "A": (0, 83), "B": (83, 166), "C": (166, 203),
        "D": (203, 240), "E": (240, 300), "F": (300, 360), "G": (360, np.inf)
    },
    # Administrative buildings (сгради за административно обслужване)
    "Administrative": {
        "A": (0, 134), "B": (134, 268), "C": (268, 329),
        "D": (329, 390), "E": (390, 488), "F": (488, 585), "G": (585, np.inf)
    },
    # Educational (сгради за образование)
    "Educational - schools": {
        "A": (0, 35), "B": (35, 70), "C": (70, 110),
        "D": (110, 150), "E": (150, 188), "F": (188, 225), "G": (225, np.inf)
    },
    "Educational - kindergartens": {
    "A": (0, 60), "B": (60, 120), "C": (120, 190),
    "D": (190, 260), "E": (260, 325), "F": (325, 390), "G": (390, np.inf)
    },
    "Educational - universities": {
    "A": (0, 85), "B": (85, 170), "C": (170, 215),
    "D": (215, 260), "E": (260, 325), "F": (325, 390), "G": (390, np.inf)
    },
    # Healthcare (здравеопазване)
    "Healthcare": {
        "A": (0, 135), "B": (135, 270), "C": (270, 355),
        "D": (355, 440), "E": (440, 550), "F": (550, 660), "G": (660, np.inf)
    },
    # Hospitality / Hotels (хотелиерство)
    "Hospitality": {
        "A": (0, 165), "B": (165, 330), "C": (330, 385),
        "D": (385, 440), "E": (440, 550), "F": (550, 660), "G": (660, np.inf)
    },
    # Commercial / Trade (търговия, обществено хранене, услуги)
    "Commercial": {
        "A": (0, 275), "B": (275, 550), "C": (550, 600),
        "D": (600, 650), "E": (650, 813), "F": (813, 975), "G": (975, np.inf)
    },
    # Sports (спорт)
    "Sports": {
        "A": (0, 175), "B": (175, 350), "C": (350, 400),
        "D": (400, 450), "E": (450, 563), "F": (563, 675), "G": (675, np.inf)
    },
    # Cultural (култура и изкуство)
    "Cultural": {
        "A": (0, 110), "B": (110, 220), "C": (220, 270),
        "D": (270, 320), "E": (320, 400), "F": (400, 480), "G": (480, np.inf)
    },
}

# Наредба Е-РД-04-2 / 2016: EPC class thresholds by building category (Annex 6)
CLASS_THRESHOLDS_2016 = {
    # Residential buildings (жилищни сгради)
    "Residential - Multi-family": {
        "AA": (0, 48), "A": (48, 95), "B": (95, 190), "C": (190, 240),
        "D": (240, 290), "E": (290, 363), "F": (363, 435), "G": (435, np.inf)
    },
    # Apartments same as multifamily
    "Residential - Apartment-block": {
        "AA": (0, 48), "A": (48, 95), "B": (95, 190), "C": (190, 240),
        "D": (240, 290), "E": (290, 363), "F": (363, 435), "G": (435, np.inf)
    },
    "Residential - Single-family": {
        "AA": (0, 48), "A": (48, 95), "B": (95, 190), "C": (190, 240),
        "D": (240, 290), "E": (290, 363), "F": (363, 435), "G": (435, np.inf)
    },
    # Administrative buildings (сгради за административно обслужване)
    "Administrative": {
         "AA": (0, 70), "A": (70, 140), "B": (140, 280), "C": (280, 340),
        "D": (340, 400), "E": (400, 500), "F": (400, 600), "G": (600, np.inf)
    },
    # Educational (сгради за образование)
    "Educational - schools": {
        "AA": (0, 25), "A": (25, 50), "B": (50, 100), "C": (100, 130),
        "D": (130, 160), "E": (160, 200), "F": (200, 240), "G": (240, np.inf)
    },
    "Educational - kindergartens": {
        "AA": (0, 33), "A": (33, 65), "B": (65, 130), "C": (130, 195),
        "D": (195, 260), "E": (260, 325), "F": (325, 390), "G": (390, np.inf)
    },
    "Educational - universities": {
        "AA": (0, 45), "A": (45, 90), "B": (90, 180), "C": (180, 220),
        "D": (220, 260), "E": (260, 325), "F": (325, 390), "G": (390, np.inf)
    },
    # Healthcare (здравеопазване)
    "Healthcare": {
        "AA": (0, 70),"A": (70, 140), "B": (140, 280), "C": (280, 365),
        "D": (365, 450), "E": (450, 563), "F": (563, 675), "G": (675, np.inf)
    },
    # Hospitality / Hotels (хотелиерство)
    "Hospitality": {
        "AA": (0, 85), "A": (85, 170), "B": (170, 340), "C": (340, 390),
        "D": (390, 440), "E": (440, 550), "F": (550, 660), "G": (660, np.inf)
    },
    # Commercial / Trade (търговия, обществено хранене, услуги)
    "Commercial": {
        "AA": (0, 138), "A": (138, 275), "B": (275, 550), "C": (550, 600),
        "D": (600, 650), "E": (650, 813), "F": (813, 975), "G": (975, np.inf)
    },
    # Sports (спорт)
    "Sports": {
        "AA": (0, 88), "A": (88, 175), "B": (175, 350), "C": (350, 400),
        "D": (400, 450), "E": (450, 563), "F": (563, 675), "G": (675, np.inf)
    },
    # Cultural (култура и изкуство)
    "Cultural": {
        "AA": (0, 55), "A": (55, 110), "B": (110, 220), "C": (220, 270),
        "D": (270, 320), "E": (320, 400), "F": (400, 480), "G": (480, np.inf)
    },
}
# Primary energy conversion factors (Bulgaria)
# Source: Наредба № РД-02-20-3 / 2022, Приложение 1, Част трета, Таблица 1
# f_P,nren = non-renewable primary energy factor (used for class assignment)
# f_P,ren  = renewable primary energy factor
# f_P,tot  = total primary energy factor
# K_CO2e   = CO2 emission factor (g CO2 / kWh delivered)
ENERGY_CARRIER_FACTORS_2022 = {
    # Carrier                     f_P,nren  f_P,ren  f_P,tot  K_CO2e
    "fossil_solid":              {"nren": 1.1, "ren": 0,   "tot": 1.1, "co2": 360},
    "fossil_liquid":             {"nren": 1.1, "ren": 0,   "tot": 1.1, "co2": 290},
    "fossil_gas":                {"nren": 1.1, "ren": 0,   "tot": 1.1, "co2": 220},
    "biofuel_solid":             {"nren": 0.2, "ren": 1,   "tot": 1.2, "co2": 40},
    "biofuel_liquid":            {"nren": 0.5, "ren": 1,   "tot": 1.5, "co2": 70},
    "biofuel_gas":               {"nren": 0.4, "ren": 1,   "tot": 1.4, "co2": 100},
    "district_heating":          {"nren": 1.3, "ren": 0,   "tot": 1.3, "co2": 290},
    "electricity":               {"nren": 2.3, "ren": 0.2, "tot": 2.5, "co2": 486},
    "solar_pv":                  {"nren": 0,   "ren": 1,   "tot": 1.0, "co2": 0},
    "solar_thermal":             {"nren": 0,   "ren": 1,   "tot": 1.0, "co2": 0},
    "wind":                      {"nren": 0,   "ren": 1,   "tot": 1.0, "co2": 0},
    "geothermal_aerothermal":    {"nren": 0,   "ren": 1,   "tot": 1.0, "co2": 0},
}

# CO2 intensity above this (kg/kWh) is impossible: the highest carrier factor in any regulation
# is electricity, 0.683 (2009, RD-16-1058, Appendix 3) / 0.819 (2016) / 0.486 (2022).
CO2_INTENSITY_MAX_KGKWH = 1.0
# Buildings built before this year are out of scope (flag_year_before_1850).
YEAR_BUILT_MIN = 1850

# Наредба Е-РД-04-2 / 2016
# fossil_solid: Black coal, Lignite/brown coal, Anthracite coal. Average CO2 value has been taken from 341-364
# fossil_liquid: Industrial diesel, oil and diesel, Fuel oil, Propane-butane. Average CO2 value has been taken from 227-267
# biofuel_solid: Wood pellets, briquettes, and firewood
ENERGY_CARRIER_FACTORS_2016 = {
    # Carrier                     f_P,nren  f_P,ren  f_P,tot  K_CO2e
    "fossil_solid":              {"nren": 1.2, "ren": 0,   "tot": 1.2, "co2": 352},
    "fossil_liquid":             {"nren": 1.1, "ren": 0,   "tot": 1.1, "co2": 247},
    "fossil_gas":                {"nren": 1.1, "ren": 0,   "tot": 1.1, "co2": 202},
    "biofuel_solid":             {"nren": 0, "ren": 1.05,   "tot": 1.05, "co2": 43},
    "district_heating":          {"nren": 1.3, "ren": 0,   "tot": 1.3, "co2": 290},
    "electricity":               {"nren": 3, "ren": 0, "tot": 3, "co2": 819},
}

# ---------------------------------------------------------------------------
# Carrier inference helpers — build threshold tables from factor dicts
# ---------------------------------------------------------------------------

def _carrier_label(names):
    """Readable label from a list of carrier names sharing the same factor value."""
    fossil  = sorted(n.replace("fossil_", "")  for n in names if n.startswith("fossil_"))
    biofuel = sorted(n.replace("biofuel_", "") for n in names if n.startswith("biofuel_"))
    other   = [n for n in names if not n.startswith("fossil_") and not n.startswith("biofuel_")]
    parts = []
    if fossil:
        parts.append("fossil_fuel" if set(fossil) == {"gas", "liquid", "solid"} else
                     "fossil_" + "_or_".join(fossil))
    if biofuel:
        parts.append("biofuel" if len(biofuel) > 1 else f"biofuel_{biofuel[0]}")
    parts.extend(other)
    return "_or_".join(parts) or "unknown"


def _build_eff_thresholds(factors):
    """Sorted [(upper_bound, label)] for efficiency_ratio = delivered/primary.
    Only carriers with nren >= 1.0 are included (eff_centre ≤ 1.0).
    Biofuels (nren < 1, eff > 1) are excluded — covered by the eff > 1.0
    → biomass_or_renewable rule applied before this table.
    """
    groups = {}  # eff_centre → [carrier names]
    for name, f in factors.items():
        if f["nren"] >= 1.0:
            eff = round(1.0 / f["nren"], 4)
            groups.setdefault(eff, []).append(name)

    ordered = sorted(groups.items())  # [(eff_centre, [names])]
    thresholds = []
    for i in range(len(ordered) - 1):
        mid = (ordered[i][0] + ordered[i + 1][0]) / 2
        thresholds.append((mid, _carrier_label(ordered[i][1])))
    if ordered:
        thresholds.append((np.inf, _carrier_label(ordered[-1][1])))
    return thresholds  # ascending


def _build_co2_thresholds(factors):
    """Sorted [(upper_bound, label)] for co2_intensity (kg CO2 / kWh delivered)."""
    groups = {}  # co2_centre_kg → [carrier names]
    for name, f in factors.items():
        if f["co2"] > 0:
            co2 = round(f["co2"] / 1000, 4)
            groups.setdefault(co2, []).append(name)

    ordered = sorted(groups.items())
    thresholds = []
    for i in range(len(ordered) - 1):
        mid = (ordered[i][0] + ordered[i + 1][0]) / 2
        thresholds.append((mid, _carrier_label(ordered[i][1])))
    if ordered:
        thresholds.append((np.inf, _carrier_label(ordered[-1][1])))
    return thresholds  # ascending


def _apply_thresh(val, thresholds):
    """Map a scalar value to a label using sorted [(upper_bound, label)]."""
    if pd.isna(val) or val <= 0:
        return "unknown"
    for upper, label in thresholds:
        if val <= upper:
            return label
    return thresholds[-1][1] if thresholds else "unknown"


# Canonical carrier sets for each label produced by the threshold builders.
# Compound labels (e.g. "fossil_liquid_or_district_heating") represent the set
# of all carriers that could plausibly produce that signal value.
_LABEL_TO_CARRIERS = {
    "unknown":                          set(),
    "biomass_or_renewable":             {"biofuel_solid", "biofuel_liquid", "biofuel_gas"},
    "fossil_fuel":                      {"fossil_gas", "fossil_liquid", "fossil_solid"},
    "fossil_gas_or_liquid":             {"fossil_gas", "fossil_liquid"},
    "fossil_liquid_or_district_heating":{"fossil_liquid", "district_heating"},
    "fossil_gas":                       {"fossil_gas"},
    "fossil_liquid":                    {"fossil_liquid"},
    "fossil_solid":                     {"fossil_solid"},
    "district_heating":                 {"district_heating"},
    "electricity":                      {"electricity"},
    "biofuel_solid":                    {"biofuel_solid"},
    "biofuel_liquid":                   {"biofuel_liquid"},
    "biofuel_gas":                      {"biofuel_gas"},
    "biofuel":                          {"biofuel_solid", "biofuel_liquid", "biofuel_gas"},
}


def _resolve_carrier(eff_label, co2_label):
    """Resolve estimated carrier by intersecting the candidate sets of both signals.

    Returns a single carrier name when the intersection has one element,
    the more-specific label when the intersection is unambiguous but plural,
    or 'unknown' when the two signals are genuinely contradictory (empty intersection).

    Examples:
      eff='district_heating', co2='fossil_liquid_or_district_heating'
        → intersection={district_heating} → 'district_heating'
      eff='fossil_fuel', co2='fossil_gas'
        → intersection={fossil_gas} → 'fossil_gas'
      eff='district_heating', co2='fossil_gas'
        → intersection={} → 'unknown'
    """
    s_eff = _LABEL_TO_CARRIERS.get(eff_label, {eff_label})
    s_co2 = _LABEL_TO_CARRIERS.get(co2_label, {co2_label})
    if not s_eff or not s_co2:
        return "unknown"
    inter = s_eff & s_co2
    if not inter:
        return "unknown"
    if len(inter) == 1:
        return next(iter(inter))
    # Both ambiguous but consistent — return the more specific (smaller) label
    return eff_label if len(s_eff) <= len(s_co2) else co2_label


# Pre-compute threshold tables once at import time
_EFF_THRESH = {
    "reg_2022": _build_eff_thresholds(ENERGY_CARRIER_FACTORS_2022),
    "reg_2016": _build_eff_thresholds(ENERGY_CARRIER_FACTORS_2016),
    "pre_2016": _build_eff_thresholds(ENERGY_CARRIER_FACTORS_2016),  # same assumption
}
_CO2_THRESH = {
    "reg_2022": _build_co2_thresholds(ENERGY_CARRIER_FACTORS_2022),
    "reg_2016": _build_co2_thresholds(ENERGY_CARRIER_FACTORS_2016),
    "pre_2016": _build_co2_thresholds(ENERGY_CARRIER_FACTORS_2016),  # same assumption
}

# ============================================================================
# STEP 1: LOAD & STANDARDISE
# ============================================================================

def load_and_standardise(filepath, sheet_name=None):
    """Load raw SEDA export and standardise column names."""
    print(f"Loading {filepath}...")

    ext = Path(filepath).suffix.lower()
    if ext == ".xls":
        xls = pd.ExcelFile(filepath, engine="xlrd")
    else:
        xls = pd.ExcelFile(filepath, engine="openpyxl")

    available = xls.sheet_names
    print(f"  Sheets: {available}")

    # Auto-detect: prefer 'EN' sheet, fall back to first
    if sheet_name is None:
        sheet_name = "EN" if "EN" in available else available[0]

    df = pd.read_excel(xls, sheet_name=sheet_name)
    print(f"  Sheet '{sheet_name}': {len(df)} rows × {len(df.columns)} cols")

    # Rename columns that match our mapping
    rename = {}
    for raw_col, std_col in COL_MAP.items():
        matches = [c for c in df.columns if c.strip() == raw_col.strip()]
        if matches:
            rename[matches[0]] = std_col
    df = df.rename(columns=rename)

    # Drop duplicate/redundant columns (the trailing-number duplicates)
    drop_cols = [c for c in df.columns if c not in rename.values() and c not in COL_MAP.values()]
    if drop_cols:
        print(f"  Dropping {len(drop_cols)} unmapped columns: {drop_cols[:5]}...")
        df = df.drop(columns=drop_cols, errors="ignore")

    print(f"  Standardised: {len(df)} rows × {len(df.columns)} cols")
    return df


# ============================================================================
# STEP 2: BASIC CLEANING
# ============================================================================

def clean_basic(df):
    """Remove clearly invalid records, fix types, handle duplicates."""
    n0 = len(df)
    flags = pd.DataFrame(index=df.index)

    # --- 2a. Fix "AA" class → "A"
    # for col in ["class_current", "class_after_ecm"]:
    #     if col in df.columns:
    #         df[col] = df[col].replace({"AA": "A"})

    # --- 2b. Remove non-building records (street lighting, water systems)
    non_building_keywords = ["ОСВЕТЛЕНИЕ", "УЛИЧНО", "ВИО НА"]
    mask_non_building = df["name"].str.contains(
        "|".join(non_building_keywords), case=False, na=False
    )
    flags["is_non_building"] = mask_non_building
    print(f"  Non-building records flagged: {mask_non_building.sum()}")

    # --- 2c. Year built: replace 0 with NaN (unknown)
    df["year_built"] = df["year_built"].replace(0, np.nan)
    flags["year_missing"] = df["year_built"].isna()
    print(f"  Year built unknown (was 0): {flags['year_missing'].sum()}")

    # --- 2d. Remove exact duplicate EPC numbers (keep most recent)
    # A handful of rows carry a category label instead of a real certificate
    # number (e.g. "ПАМЕТНИК НА КУЛТУРАТА" / "НИСКО ТЕМПЕР. СГРАДА", shared
    # across unrelated buildings) -- every genuine cert number in this export
    # contains at least one digit, so digit-less values are excluded from the
    # dedup key rather than treated as if they identified the same building.
    if "epc_number" in df.columns and "epc_date_issue" in df.columns:
        dedup_key = df["epc_number"].where(
            df["epc_number"].astype(str).str.contains(r"\d", na=False)
        )
        dupes = dedup_key.duplicated(keep=False) & dedup_key.notna()
        flags["duplicate_epc"] = dupes
        n_dupes = dupes.sum()
        if n_dupes > 0:
            # Keep the one with latest issue date
            df = df.assign(_dedup_key=dedup_key).sort_values("epc_date_issue", ascending=False)
            df = df.drop_duplicates(subset="_dedup_key", keep="first")
            df = df.drop(columns="_dedup_key")
            print(f"  Duplicate EPCs: {n_dupes} rows → kept latest, now {len(df)} rows")
            flags = flags.loc[df.index]

    # --- 2e. Ensure numeric columns are numeric
    numeric_cols = [
        "footprint_m2", "gfa_m2", "heated_area_m2", "heated_vol_m3",
        "cooling_vol_m3", "ep_delivered_current", "ep_delivered_after_ecm",
        "ep_primary_current", "ep_primary_after_ecm",
        "co2_current_tyr", "co2_after_ecm_tyr",
        "energy_total_current_kwh", "energy_total_after_ecm_kwh",
        "energy_saved_kwh", "funds_saved_bgn", "co2_saved_tyr",
        "investment_bgn", "payback_years",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # --- 2f. Heated volume: 0 is physically impossible for a real building (same
    # logic as year_built in 2c) -- replace with NaN, after numeric coercion above,
    # so it reads as missing everywhere downstream (correlations, ML features)
    # instead of a fake literal 0.
    if "heated_vol_m3" in df.columns:
        df["heated_vol_m3"] = df["heated_vol_m3"].replace(0, np.nan)
        flags["heated_vol_missing"] = df["heated_vol_m3"].isna()
        print(f"  Heated volume unknown (was 0): {flags['heated_vol_missing'].sum()}")


    print(f"  Basic cleaning: {n0} → {len(df)} rows")
    return df, flags



# ============================================================================
# STEP 3: BUILDING TYPE HARMONISATION
# ============================================================================

def harmonise_building_types(df):
    """Map raw building types to 12 standard categories; correct residential records whose
    name identifies an office, bank, hotel or shop (type_corrected_by_name)."""

    # Strip leading/trailing whitespace and newlines from raw type before mapping
    df["building_type_raw"] = df["building_type_raw"].str.strip()
    df["building_type"] = df["building_type_raw"].map(building_type_MAP)

    # Flag individual-scale records — class validation must skip these
    # (РД-16-1058 §16 — buildings on an individual scale instead of fixed thresholds)
    INDIV_SCALE_PREFIX = "Скала с индивидуални граници на класовете"
    df["has_individual_scale"] = df["building_type_raw"].fillna("").str.startswith(
        INDIV_SCALE_PREFIX
    )
    print(f"  Individual-scale records: {df['has_individual_scale'].sum()}")

    # Catch unmapped types — leave as NaN so flag_building_type_notmapped catches them
    unmapped = df[df["building_type"].isna() & df["building_type_raw"].notna()]
    if len(unmapped) > 0:
        print(f"  WARNING: {len(unmapped)} rows with unmapped building types "
              f"(left as NaN, will be excluded by flag_building_type_notmapped):")
        for t in unmapped["building_type_raw"].unique()[:10]:
            print(f"    - {t}")

    # Name-based reclassification: catch admin/office buildings misclassified as residential
    admin_keywords = r"АДМИН|ОФИС |БИЗНЕС|БАНК(?!ОВ)|ТЪРГОВСК|ХОТЕЛ|БИЗНЕС"
    is_residential = df["building_type"].str.contains("Residential", na=False)
    name_is_admin = df["name"].str.contains(admin_keywords, case=False, na=False)
    misclassified = is_residential & name_is_admin

    # Don't reclassify if name also contains residential keywords
    residential_keywords = r"ЖИЛ|ЖИЛИЩ|АПАРТАМЕНТ"
    name_is_residential = df["name"].str.contains(residential_keywords, case=False, na=False)
    misclassified = misclassified & ~name_is_residential

    # Marker of a corrected record, not a quality problem: deliberately NOT named flag_*, since
    # every flag_* column excludes the record from quality_ok.
    df["type_corrected_by_name"] = misclassified
    n_mis = misclassified.sum()
    if n_mis > 0:
        print(f"  Type corrected by name: {n_mis} 'residential' with admin/office names")
        # Reclassify pure admin/office buildings
        df.loc[misclassified, "building_type"] = "Administrative"

    print(f"  Category distribution:")
    for cat, count in df["building_type"].value_counts().items():
        print(f"    {cat}: {count}")

    # --- Commercial subtypes as a separate detailed column, not folded into
    # building_type itself. Checked delivered-energy distributions before deciding
    # the split: unspecified has median ep_delivered_current ~132 kWh/m2, while
    # Shop/Warehouse/Mall all cluster tightly at ~260-270 despite being different
    # raw categories -- so the meaningful split is unspecified vs. specified, not
    # a 3-4 way split by raw category (which would've left Warehouse/Mall too thin
    # individually anyway: 34/19 in the Table1-matched population). Administrative's
    # raw categories were checked the same way and found not viable (1905
    # unspecified vs 9/2/1 for Company/Government/Post office) -- too small to be
    # a usable feature, so building_type_detailed just falls back to building_type
    # for every non-Commercial row.
    COMMERCIAL_SUBTYPE_MAP = {
        "Сгради в областта на търговията,общественото хранене,услугите": "Commercial - unspecified",
        "Сгради в областта на търговията,общественото хранене,услугите-Магазин": "Commercial - Shop/Warehouse/Mall",
        "Скала с индивидуални граници на класовете-Магазини": "Commercial - Shop/Warehouse/Mall",
        "Сгради в областта на търговията,общественото хранене,услугите-Складове за търговия": "Commercial - Shop/Warehouse/Mall",
        "Скала с индивидуални граници на класовете-Складове за търговия": "Commercial - Shop/Warehouse/Mall",
        "Сгради в областта на търговията,общественото хранене,услугите-МОЛ": "Commercial - Shop/Warehouse/Mall",
        "Скала с индивидуални граници на класовете-Търговски центрове": "Commercial - Shop/Warehouse/Mall",
    }
    df["building_type_detailed"] = df["building_type"]
    is_commercial = df["building_type"] == "Commercial"
    df.loc[is_commercial, "building_type_detailed"] = (
        df.loc[is_commercial, "building_type_raw"].map(COMMERCIAL_SUBTYPE_MAP)
    )
    # Any Commercial row whose raw string didn't match the map (shouldn't happen,
    # building_type_MAP already covers these) falls back to plain "Commercial"
    df["building_type_detailed"] = df["building_type_detailed"].fillna(df["building_type"])

    print(f"  Commercial subtypes (building_type_detailed): "
          f"{df.loc[is_commercial, 'building_type_detailed'].value_counts().to_dict()}")

    return df


# ============================================================================
# STEP 4: OUTLIER DETECTION & RANGE VALIDATION
# ============================================================================

def validate_ranges(df):
    """Flag outliers and physically impossible values."""
    flags = {}

    # --- 4a. Energy demand ranges
    # Delivered energy: positive and reasonable range 0-2000 kWh/m²/yr (data centres can be higher).
    # The limit applies to every carrier. Solid biofuel can legitimately exceed it (delivered
    # energy is the fuel input, and stove efficiencies are as low as 31-42%), so 18 wood-heated
    # records between 2,000 and ~7,300 are excluded too.
    col = "ep_delivered_current"
    if col in df.columns:
        flags["ep_delivered_extreme"] = (df[col] > 2000) | (df[col] < 0)
        flags["ep_delivered_zero"] = df[col] == 0
        print(f"  Delivered energy >2000: {flags['ep_delivered_extreme'].sum()}")
        print(f"  Delivered energy = 0:   {flags['ep_delivered_zero'].sum()}")

    # Primary energy: positive and reasonable range 0-5000 kWh/m²/yr
    col = "ep_primary_current"
    if col in df.columns:
        flags["ep_primary_extreme"] = (df[col] > 5000) | (df[col] < 0)
        flags["ep_primary_zero"] = df[col] == 0
        print(f"  Primary energy >5000:   {flags['ep_primary_extreme'].sum()}")

    # --- 4b. Negative post-ECM energy (physically suspect)
    col = "ep_delivered_after_ecm"
    if col in df.columns:
        flags["ep_after_ecm_negative"] = df[col] < 0
        print(f"  Post-ECM energy < 0:    {flags['ep_after_ecm_negative'].sum()}")

    # --- 4c. Geometry consistency
    # Heated area > GFA (impossible for single building unless basement counted)
    if "heated_area_m2" in df.columns and "gfa_m2" in df.columns:
        flags["heated_gt_gfa"] = df["heated_area_m2"] > df["gfa_m2"] * 1
        print(f"  Heated area > GFA:  {flags['heated_gt_gfa'].sum()}")

    # GFA < footprint (impossible for single building)
    if "gfa_m2" in df.columns and "footprint_m2" in df.columns:
        flags["gfa_lt_footprint"] = (
            (df["gfa_m2"] < df["footprint_m2"] * 1) &
            (df["footprint_m2"] > 0)
        )
        print(f"  GFA < footprint:    {flags['gfa_lt_footprint'].sum()}")

    # Heated volume outliers (> 1M m³ is suspicious for any single building)
    if "heated_vol_m3" in df.columns:
        flags["volume_extreme"] = df["heated_vol_m3"] > 1_000_000
        print(f"  Heated volume > 1M m³:  {flags['volume_extreme'].sum()}")

    # Storey height proxy: heated_vol / heated_area — flag if < 2 m or > 10 m
    if "heated_vol_m3" in df.columns and "heated_area_m2" in df.columns:
        mask_h = (df["heated_area_m2"] > 0) & (df["heated_vol_m3"] > 0)
        storey_h = pd.Series(np.nan, index=df.index)
        storey_h[mask_h] = df.loc[mask_h, "heated_vol_m3"] / df.loc[mask_h, "heated_area_m2"]
        flags["storey_height"] = ((storey_h < 2) | (storey_h > 10)) & storey_h.notna()
        print(f"  Storey height <2m or >10m: {flags['storey_height'].sum()}")

    # Cooling volume > heated volume (impossible: the cooled space is part of the conditioned
    # envelope). Catches data-entry errors, some off by orders of magnitude.
    if "cooling_vol_m3" in df.columns and "heated_vol_m3" in df.columns:
        flags["cooling_gt_heated_vol"] = df["cooling_vol_m3"] > df["heated_vol_m3"]
        print(f"  Cooling volume > heated volume: {flags['cooling_gt_heated_vol'].sum()}")

    # Implied number of floors (GFA / footprint) above 50: no building of this register is that
    # tall, so GFA or footprint is wrong (e.g. a decimal error: GFA 58,854 m2 for a 636 m2
    # footprint and 4,898 m2 heated area).
    if "gfa_m2" in df.columns and "footprint_m2" in df.columns:
        mask_f = df["footprint_m2"] > 0
        floors = pd.Series(np.nan, index=df.index)
        floors[mask_f] = df.loc[mask_f, "gfa_m2"] / df.loc[mask_f, "footprint_m2"]
        flags["floors_extreme"] = (floors > 50) & floors.notna()
        print(f"  Implied floors (GFA / footprint) > 50: {flags['floors_extreme'].sum()}")

    # --- 4d. Missing required ML fields
    # Non-building structures (street lighting, water systems) — exclude from ML
    # Check both `name` and `building_type_raw` so records like
    # "Улично осветление на селище" get caught regardless of which field carries it.
    non_building_keywords = ["ОСВЕТЛЕНИЕ", "УЛИЧНО", "ВИО НА"]
    pattern = "|".join(non_building_keywords)
    nb_mask = pd.Series(False, index=df.index)
    if "name" in df.columns:
        nb_mask = nb_mask | df["name"].str.contains(pattern, case=False, na=False)
    if "building_type_raw" in df.columns:
        nb_mask = nb_mask | df["building_type_raw"].str.contains(
            pattern, case=False, na=False
        )
    flags["is_non_building"] = nb_mask
    print(f"  Non-building records:         {flags['is_non_building'].sum()}")

    if "building_type" in df.columns:
        flags["building_type_notmapped"] = df["building_type"].isna()
        print(f"  Missing building_type:        {flags['building_type_notmapped'].sum()}")

    if "heated_area_m2" in df.columns and "gfa_m2" in df.columns:
        flags["missing_both_areas"] = (
            df["heated_area_m2"].isna() & df["gfa_m2"].isna()
        ) | ((df["heated_area_m2"] == 0) & (df["gfa_m2"] == 0))
        print(f"  Missing heated_area AND gfa:  {flags['missing_both_areas'].sum()}")

        # heated_area==0 while gfa>0: gfa and ep_delivered_current are both normal
        # for these rows (proves the certificate's own calc didn't run against a
        # genuinely empty building), heated_vol_m3 is co-missing (also 0) for most
        # of them, and 91% are building_type=="Hospitality" -- a systematic blank
        # field for that category in the raw export, not a real zero-area building.
        # The mirror case (gfa==0, heated_area>0) doesn't need a matching flag:
        # it's already fully caught by flag_heated_gt_gfa above.
        flags["missing_heated_area"] = (df["heated_area_m2"] == 0) & (df["gfa_m2"] > 0)
        print(f"  Heated area = 0 but GFA > 0 (missing): {flags['missing_heated_area'].sum()}")

    if "ep_delivered_current" in df.columns:
        flags["missing_ep_delivered"] = (df["ep_delivered_current"].isna()) | (df["ep_delivered_current"] == 0)
        print(f"  Missing ep_delivered_current: {flags['missing_ep_delivered'].sum()}")

    # --- 4e. Combine into a single quality score
    flag_df = pd.DataFrame(flags, index=df.index)
    df["n_quality_flags"] = flag_df.sum(axis=1).astype(int)
    df["quality_ok"] = df["n_quality_flags"] == 0

    # Attach individual flags
    for col_name, series in flags.items():
        df[f"flag_{col_name}"] = series

    n_ok = df["quality_ok"].sum()
    print(f"  Quality: {n_ok}/{len(df)} rows pass all checks ({100*n_ok/len(df):.1f}%)")

    return df



# ============================================================================
# STEP 5: CLASS VALIDATION AGAINST НАРЕДБА THRESHOLDS
# ============================================================================

def validate_classes(df):
    """Check if assigned EPC class matches primary energy against Наредба thresholds.

    Regulation periods
    ------------------
    pre_2016  : РД-16-1058/2009 — relative (EPmax,r / EPmax,s) scale, no fixed
                kWh/m² thresholds → cannot be validated here, class_expected = NaN
    reg_2016  : Е-РД-04-2/2016 (in force 07.03.2016) — fixed thresholds in
                CLASS_THRESHOLDS (Annex 6)
    reg_2022  : РД-02-20-3/2022 (in force 18.11.2022) — fixed thresholds in
                CLASS_THRESHOLDS_2022 (Annex 2); left empty until values confirmed
    unknown   : missing issue date → skipped
    """
    # --- Parse issue date if not already datetime
    if not pd.api.types.is_datetime64_any_dtype(df["epc_date_issue"]):
        df["epc_date_issue"] = pd.to_datetime(df["epc_date_issue"], errors="coerce")

    # --- Assign regulation period per certificate
    def _reg_period(date):
        if pd.isna(date):
            return "unknown"
        if date < REG_DATE_2016:
            return "pre_2016"
        if date < REG_DATE_2022:
            return "reg_2016"
        return "reg_2022"

    df["regulation_period"] = df["epc_date_issue"].apply(_reg_period)

    counts = df["regulation_period"].value_counts().to_dict()
    print(f"  Regulation periods: {counts}")

    # --- Lookup expected class based on regulation period
    def expected_class(row):
        cat = row.get("building_type")
        ep  = row.get("ep_primary_current")
        reg = row.get("regulation_period")
        indiv = row.get("has_individual_scale", False)

        if pd.isna(ep) or ep <= 0 or pd.isna(cat):
            return np.nan

        # Pre-2016 uses relative scale — not possible to validate with fixed thresholds
        if reg in ("pre_2016", "unknown"):
            return np.nan

        # Individual-scale buildings have per-building thresholds, not fixed ones
        if indiv:
            return np.nan

        # CLASS_THRESHOLDS_2022      = 2022 regulation (РД-02-20-3/2022), Annex 2
        # CLASS_THRESHOLDS_2016 = 2016 regulation (Е-РД-04-2/2016),  Annex 6
        if reg == "reg_2022":
            thresholds = CLASS_THRESHOLDS_2022.get(cat)
        else:
            thresholds = CLASS_THRESHOLDS_2016.get(cat)

        if not thresholds:
            return np.nan  # Mixed Use / 2022 not yet populated

        for cls, (lo, hi) in thresholds.items():
            if lo <= ep < hi:
                return cls
        return np.nan

    df["class_expected"] = df.apply(expected_class, axis=1)

    # --- Reason why a record was not validated (useful for the output file)
    def _skip_reason(row):
        reg = row.get("regulation_period")
        cat = row.get("building_type")
        indiv = row.get("has_individual_scale", False)
        if reg == "pre_2016":
            return "pre-2016: relative scale, not validated"
        if reg == "unknown":
            return "missing issue date"
        if indiv:
            return "individual scale: not validated"
        if cat == "Mixed Use":
            return "Mixed Use: no fixed thresholds"
        if not CLASS_THRESHOLDS_2022.get(cat) if reg == "reg_2022" else not CLASS_THRESHOLDS_2016.get(cat):
            return "no threshold defined for this category"
        return ""

    df["class_validation_note"] = df.apply(_skip_reason, axis=1)

    # --- Compare stated vs expected class
    mask = df["class_expected"].notna() & df["class_current"].notna()
    matches = df.loc[mask, "class_expected"] == df.loc[mask, "class_current"]
    df["flag_class_mismatch"] = False
    df.loc[mask, "flag_class_mismatch"] = ~matches

    n_checked  = mask.sum()
    n_mismatch = df["flag_class_mismatch"].sum()
    n_skipped  = len(df) - n_checked
    print(f"  Class validation: {n_mismatch}/{n_checked} mismatches "
          f"({100*n_mismatch/max(n_checked,1):.1f}%), {n_skipped} skipped")

    if n_mismatch > 0:
        mismatch_df = df.loc[df["flag_class_mismatch"],
                             ["name", "building_type", "regulation_period",
                              "class_current", "class_expected", "ep_primary_current"]]
        print("  Sample mismatches:")
        print(mismatch_df.head(10).to_string(index=False))

    return df


# ============================================================================
# STEP 6: FEATURE ENGINEERING
# ============================================================================

def engineer_features(df):
    """Create physics-informed derived features for ML."""

    # --- 6a. Efficiency ratio: delivered / primary (non-renewable)
    # This encodes the energy carrier mix
    # Based on Наредба РД-02-20-3/2022 f_P,nren values:
    #   electricity → 1/2.3 ≈ 0.43
    #   district_heating → 1/1.3 ≈ 0.77
    #   fossil gas/liquid/solid → 1/1.1 ≈ 0.91
    #   biofuel_solid → 1/0.2 = 5.0 (ratio > 1 if biomass dominant)
    if "ep_delivered_current" in df.columns and "ep_primary_current" in df.columns:
        mask = (df["ep_primary_current"] > 0) & (df["ep_delivered_current"] > 0)
        df["efficiency_ratio"] = np.nan
        df.loc[mask, "efficiency_ratio"] = (
            df.loc[mask, "ep_delivered_current"] / df.loc[mask, "ep_primary_current"]
        )

    # --- 6b. Two independent carrier guesses + agreement flag
    # carrier_from_eff : derived from efficiency_ratio = delivered / primary
    #                    ≈ 1 / f_P,nren of the dominant carrier.
    # carrier_from_co2 : derived from co2_intensity (kg CO2 / kWh delivered).
    # Both use regulation-period-appropriate thresholds auto-built from the
    # ENERGY_CARRIER_FACTORS_2016/2022 dicts. pre_2016 uses 2016 factors.
    # carrier_signals_agree : True when both columns point to the same broad group
    #   (fossil / district_heating / electricity / biomass_or_renewable).
    # Note: buildings mix carriers (gas heating + electric appliances), so both
    # signals are blended; they reflect the dominant heating carrier.

    # Compute co2_intensity first so it is available for carrier_from_co2
    if "co2_current_tyr" in df.columns and "energy_total_current_kwh" in df.columns:
        # Also require co2_current_tyr > 0: confirmed empirically that co2_current_tyr == 0
        # while energy_total_current_kwh is substantial (median ~304,000 kWh) is a missing-data
        # sentinel, not a real zero-carbon reading -- estimated_main_carrier is "unknown" for
        # every one of these rows (a real renewable-only building would resolve to a carrier).
        # _apply_thresh already treats NaN and <=0 identically, so this doesn't change
        # carrier_from_co2 -- it just stops the fake 0 from leaking into features/correlations.
        mask_co2 = (df["energy_total_current_kwh"] > 0) & (df["co2_current_tyr"] > 0)
        df["co2_intensity_kgkwh"] = np.nan
        df.loc[mask_co2, "co2_intensity_kgkwh"] = (
            df.loc[mask_co2, "co2_current_tyr"] * 1000
            / df.loc[mask_co2, "energy_total_current_kwh"]
        )
        # Above the highest carrier CO2 factor of any regulation the intensity is impossible
        # (electricity: 683 g/kWh in RD-16-1058/2009, 819 in 2016, 486 in 2022). The CO2 field
        # is broken there, not the energy (delivered energy of these records is normal), so the
        # intensity is set to missing and the record is kept. Marker, not a flag_* column.
        df["co2_intensity_implausible"] = df["co2_intensity_kgkwh"] > CO2_INTENSITY_MAX_KGKWH
        df.loc[df["co2_intensity_implausible"], "co2_intensity_kgkwh"] = np.nan
        print(f"  CO2 intensity > {CO2_INTENSITY_MAX_KGKWH} kg/kWh (set to missing): "
              f"{df['co2_intensity_implausible'].sum()}")

    if "efficiency_ratio" in df.columns:
        def _from_eff(row):
            eff = row.get("efficiency_ratio")
            if pd.isna(eff) or eff <= 0:
                return "unknown"
            if eff > 1.0:
                return "biomass_or_renewable"
            reg = row.get("regulation_period", "reg_2022")
            return _apply_thresh(eff, _EFF_THRESH.get(reg, _EFF_THRESH["reg_2022"]))

        def _from_co2(row):
            co2 = row.get("co2_intensity_kgkwh")
            reg = row.get("regulation_period", "reg_2022")
            return _apply_thresh(co2, _CO2_THRESH.get(reg, _CO2_THRESH["reg_2022"]))

        df["carrier_from_eff"] = df.apply(_from_eff, axis=1)
        df["carrier_from_co2"] = df.apply(_from_co2, axis=1)
        df["estimated_main_carrier"] = df.apply(
            lambda r: _resolve_carrier(r["carrier_from_eff"], r["carrier_from_co2"]), axis=1
        )
        # True when the two signals are mutually consistent (intersection non-empty)
        df["carrier_signals_agree"] = df["estimated_main_carrier"] != "unknown"


    # --- 6d. Heated area ratio (heated area / GFA) and compactness
    # Low ratio → large unheated spaces (garages, lobbies)
    if "heated_area_m2" in df.columns and "gfa_m2" in df.columns:
        mask = df["gfa_m2"] > 0
        df["heated_area_ratio"] = np.nan
        df.loc[mask, "heated_area_ratio"] = (
            df.loc[mask, "heated_area_m2"] / df.loc[mask, "gfa_m2"]
        )
    if "heated_area_m2" in df.columns and "heated_vol_m3" in df.columns:
        # Requiring heated_vol_m3 > 0 too (not just heated_area_m2 > 0) avoids a division
        # by zero: 4,901 rows have heated_vol_m3 == 0 while heated_area_m2 > 0, which
        # produced literal inf under the old single-condition mask.
        mask = (df["heated_area_m2"] > 0) & (df["heated_vol_m3"] > 0)
        df["compactness"] = np.nan
        df.loc[mask, "compactness"] = (
            df.loc[mask, "heated_area_m2"] / df.loc[mask, "heated_vol_m3"]
        )

    # --- 6f. Number of floors estimate
    if "gfa_m2" in df.columns and "footprint_m2" in df.columns:
        mask = df["footprint_m2"] > 0
        df["n_floors_est"] = np.nan
        df.loc[mask, "n_floors_est"] = (
            df.loc[mask, "gfa_m2"] / df.loc[mask, "footprint_m2"]
        ).round(0)
        # 0 floors is physically impossible -- gfa_m2 << footprint_m2 rounding to 0
        # is a data-quality artifact (bad gfa/footprint), not a real building.
        df.loc[df["n_floors_est"] == 0, "n_floors_est"] = np.nan

    # --- 6g. Construction decade (for stratified analysis)
    if "year_built" in df.columns:
        df["decade"] = (df["year_built"] // 10 * 10).astype("Int64")

    # --- 6h. Building age at certification
    if "year_built" in df.columns:
        df["building_age"] = 2025 - df["year_built"]

    # --- 6i. Is new construction (EPC for design vs. existing)
    if "epc_type" in df.columns:
        df["is_new"] = df["epc_type"].str.contains("Нова", case=False, na=False)

    # --- 6j. Has cooling
    if "cooling_vol_m3" in df.columns:
        df["has_cooling"] = df["cooling_vol_m3"] > 0

    # --- 6k. Implausible delivered-energy values that lie inside the 0-2000 kWh/m2/yr bound
    # of validate_ranges (found by cross-checking with the other energy column and the class).
    #
    # Near-zero delivered energy (> 0 but < 1 kWh/m2/yr, so flag_ep_delivered_zero misses it),
    # with a normal primary energy: the delivered field is corrupted (delivered energy is a
    # calculated figure and cannot be close to zero).
    if "ep_delivered_current" in df.columns:
        df["flag_ep_delivered_near_zero"] = (
            (df["ep_delivered_current"] > 0) & (df["ep_delivered_current"] < 1)
        )
        print(f"  Delivered energy >0 and <1 kWh/m2/yr:          {df['flag_ep_delivered_near_zero'].sum()}")

    # Built before 1850 (Roman bath of year 200, 17th-18th century buildings): heritage
    # buildings with no comparable stock to learn from; out of scope for the prediction.
    if "year_built" in df.columns:
        df["flag_year_before_1850"] = df["year_built"] < YEAR_BUILT_MIN
        print(f"  Built before {YEAR_BUILT_MIN}:                              {df['flag_year_before_1850'].sum()}")

    # --- 6l. Recompute quality_ok now that all flags exist.
    # validate_ranges (step 4) set the first quality_ok before estimated_main_carrier
    # (step 6) or flag_class_mismatch (step 5) existed, so it was necessarily
    # incomplete. Re-derive it from every flag_* column now that they all exist,
    # rather than leaving downstream analysts to remember to AND flag_class_mismatch
    # (etc.) back in by hand.
    if "quality_ok" in df.columns:
        flag_cols_all = [c for c in df.columns if c.startswith("flag_")]
        n_ok_before = int(df["quality_ok"].sum())
        df["n_quality_flags"] = df[flag_cols_all].fillna(False).astype(bool).sum(axis=1).astype(int)
        df["quality_ok"] = df["n_quality_flags"] == 0
        n_ok_after = int(df["quality_ok"].sum())
        print(f"  quality_ok recomputed across {len(flag_cols_all)} flags: "
              f"{n_ok_before} -> {n_ok_after} rows pass ({n_ok_before - n_ok_after} newly excluded)")

    # Report
    eng_cols = [
        "efficiency_ratio", "carrier_from_eff", "carrier_from_co2",
        "estimated_main_carrier", "carrier_signals_agree",
        "heated_area_ratio", "n_floors_est",
        "co2_intensity_kgkwh", "decade", "building_age", "is_new", "has_cooling"
    ]
    present = [c for c in eng_cols if c in df.columns]
    print(f"  Engineered {len(present)} features: {present}")

    return df


# ============================================================================
# STEP 7: SUMMARY REPORT
# ============================================================================

def generate_report(df):
    """Print a summary report of the cleaned dataset."""
    print("\n" + "=" * 70)
    print("PIPELINE SUMMARY REPORT")
    print("=" * 70)

    print(f"\nTotal records: {len(df)}")
    print(f"Quality OK: {df['quality_ok'].sum()} ({100*df['quality_ok'].mean():.1f}%)")
    print(f"Class mismatch: {df['flag_class_mismatch'].sum()} ({100*df['flag_class_mismatch'].mean():.1f}%)")

    # Class distribution
    if "class_current" in df.columns:
        print(f"\nEnergy class distribution (current):")
        for cls in ["A", "B", "C", "D", "E", "F", "G"]:
            n = (df["class_current"] == cls).sum()
            print(f"  {cls}: {n:5d}  ({100*n/len(df):5.1f}%)")

    # Category distribution
    if "building_type" in df.columns:
        print(f"\nBuilding category distribution:")
        for cat, n in df["building_type"].value_counts().items():
            print(f"  {cat}: {n}")

    # Energy statistics
    for col, label in [
        ("ep_delivered_current", "Delivered energy (kWh/m²)"),
        ("ep_primary_current", "Primary energy (kWh/m²)"),
        ("efficiency_ratio", "Efficiency ratio (delivered/primary)"),
    ]:
        if col in df.columns:
            s = df.loc[df["quality_ok"], col].dropna()
            if len(s) > 0:
                print(f"\n{label} (quality_ok rows only):")
                print(f"  mean={s.mean():.1f}, median={s.median():.1f}, "
                      f"std={s.std():.1f}, min={s.min():.1f}, max={s.max():.1f}")
    # Flag summary
    flag_cols = [c for c in df.columns if c.startswith("flag_")]
    if flag_cols:
        print(f"\nValidation flags summary:")
        for col in flag_cols:
            n = df[col].sum()
            if n > 0:
                print(f"  {col}: {n}")

    print("\n" + "=" * 70)

    # Carrier inference
    if "estimated_main_carrier" in df.columns:
        print(f"\nEstimated main carrier distribution (quality_ok):")
        for carrier, n in df.loc[df["quality_ok"], "estimated_main_carrier"].value_counts().items():
            print(f"  {carrier}: {n}")
    if "carrier_signals_agree" in df.columns:
        n_agree = int(df.loc[df["quality_ok"], "carrier_signals_agree"].sum())
        n_ok = int(df["quality_ok"].sum())
        print(f"  Signals agree (consistent): {n_agree}/{n_ok} ({100*n_agree/max(n_ok,1):.1f}%)")

    # Feature completeness
    eng_cols = [
        "efficiency_ratio",
        "heated_area_ratio", "n_floors_est", "co2_intensity_kgkwh",
        "building_age", "is_new", "has_cooling"
    ]
    print(f"\nFeature completeness (quality_ok rows):")
    df_ml = df[df["quality_ok"] & ~df["flag_class_mismatch"]]
    for col in eng_cols:
        if col in df_ml.columns:
            pct = 100 * df_ml[col].notna().mean()
            print(f"  {col}: {pct:.1f}%")




# ============================================================================
# STEP 8: EXPORT
# ============================================================================

def export(df, output_path):
    """Export cleaned dataset to XLSX with three sheets: full, ML-ready, and summary."""
    print(f"\nExporting to {output_path}...")

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        # Sheet 1: all records with flags
        df.to_excel(writer, sheet_name="all_records", index=False)

        # Sheet 2: quality_ok and class matches only, ML-ready columns
        ml_cols = [
            "name", "province", "municipality", "city","address","building_type", "building_type_detailed", "building_type_raw",
            "year_built", "decade", "building_age", "is_new",
            "epc_type", "epc_date_issue","regulation_period", "class_current", "class_expected",
            "flag_class_mismatch", "class_validation_note",
            "footprint_m2", "gfa_m2", "heated_area_m2", "heated_vol_m3",
            "cooling_vol_m3", "has_cooling",
            "n_floors_est", "heated_area_ratio", "compactness",
            "ep_delivered_current", "ep_primary_current",
            "ep_delivered_after_ecm", "ep_primary_after_ecm",
            "efficiency_ratio", "carrier_from_eff", "carrier_from_co2",
            "estimated_main_carrier", "carrier_signals_agree",
            "co2_current_tyr", "co2_intensity_kgkwh",
            "energy_total_current_kwh",
            "address", "cadastral_id",
        ]
        ml_cols = [c for c in ml_cols if c in df.columns]
        df_ml = df[df["quality_ok"] & ~df["flag_class_mismatch"]].copy()
        df_ml[ml_cols].to_excel(writer, sheet_name="ml_ready", index=False)

        # Sheet 3: comprehensive summary for validation
        summary_parts = []

        # --- Part A: Pipeline overview ---
        n_total = len(df)
        n_ok = df["quality_ok"].sum()
        n_ml = df_ml.shape[0]
        overview_rows = [
            {"Section": "PIPELINE OVERVIEW", "Metric": "", "Value": ""},
            {"Section": "", "Metric": "Total records", "Value": n_total},
            {"Section": "", "Metric": "Quality OK", "Value": n_ok},
            {"Section": "", "Metric": "Quality OK %", "Value": f"{100*n_ok/n_total:.1f}%"},
            {"Section": "", "Metric": "Class mismatches", "Value": f"{df['flag_class_mismatch'].sum()}"},
            {"Section": "", "Metric": "ML-ready records (quality_ok & no class matches)", "Value": n_ml},
            {"Section": "", "Metric": "Quality OK + class matches %", "Value": f"{100*n_ml/n_total:.1f}%"},
            {"Section": "", "Metric": "", "Value": ""},
        ]
        summary_parts.extend(overview_rows)

        # --- Part B: Energy class distribution (current state only) ---
        summary_parts.append({"Section": "ENERGY CLASS DISTRIBUTION (current state, all records)", "Metric": "", "Value": ""})
        if "class_current" in df.columns:
            for cls in ["A", "B", "C", "D", "E", "F", "G"]:
                n = (df["class_current"] == cls).sum()
                summary_parts.append({
                    "Section": "", "Metric": f"Class {cls}",
                    "Value": f"{n} ({100*n/n_total:.1f}%)"
                })
        summary_parts.append({"Section": "", "Metric": "", "Value": ""})

        # --- Part B2: Validation mismatches by regulation period ---
        summary_parts.append({"Section": "VALIDATION MISMATCHES BY REGULATION PERIOD", "Metric": "", "Value": ""})
        for period, label in [
            ("reg_2022", "Наредба РД-02-20-3/2022 (≥18.11.2022)"),
            ("reg_2016", "Наредба Е-РД-04-2/2016 (07.03.2016 – 17.11.2022)"),
            ("pre_2016", "РД-16-1058/2009 (< 07.03.2016)"),
        ]:
            sub_p = df[df["regulation_period"] == period]
            n_p = len(sub_p)
            if period == "pre_2016":
                summary_parts.append({
                    "Section": "", "Metric": label,
                    "Value": f"{n_p} records — not validated (relative EPmax,r/EPmax,s scale, no fixed kWh/m² thresholds)"
                })
            else:
                n_val = sub_p["class_expected"].notna().sum()
                n_mis = int(sub_p["flag_class_mismatch"].sum())
                pct = 100 * n_mis / n_val if n_val > 0 else 0
                n_skip = n_p - n_val
                summary_parts.append({
                    "Section": "", "Metric": label,
                    "Value": f"{n_val} validated, {n_mis} mismatches ({pct:.1f}%); {n_skip} skipped (Mixed Use / missing EP)"
                })
        summary_parts.append({"Section": "", "Metric": "", "Value": ""})

        # --- Part C: Building category distribution ---
        summary_parts.append({"Section": "BUILDING CATEGORIES (with corrections)", "Metric": "", "Value": ""})
        if "building_type" in df.columns:
            for cat, n in df["building_type"].value_counts().items():
                summary_parts.append({
                    "Section": "", "Metric": cat, "Value": n
                })
        summary_parts.append({"Section": "", "Metric": "", "Value": ""})

        # --- Part D: Energy statistics (quality_ok only) ---
        summary_parts.append({"Section": "ENERGY STATISTICS (quality_ok)", "Metric": "", "Value": ""})
        for col, label in [
            ("ep_delivered_current", "Delivered energy (kWh/m²)"),
            ("ep_primary_current", "Primary energy (kWh/m²)"),
            ("efficiency_ratio", "Efficiency ratio (delivered/primary)"),
        ]:
            if col in df.columns:
                s = df.loc[df["quality_ok"], col].dropna()
                if len(s) > 0:
                    summary_parts.append({"Section": "", "Metric": f"{label} — mean", "Value": f"{s.mean():.1f}"})
                    summary_parts.append({"Section": "", "Metric": f"{label} — median", "Value": f"{s.median():.1f}"})
                    summary_parts.append({"Section": "", "Metric": f"{label} — std", "Value": f"{s.std():.1f}"})
                    summary_parts.append({"Section": "", "Metric": f"{label} — min", "Value": f"{s.min():.1f}"})
                    summary_parts.append({"Section": "", "Metric": f"{label} — max", "Value": f"{s.max():.1f}"})
        summary_parts.append({"Section": "", "Metric": "", "Value": ""})
        # --- Part G: Validation flags ---
        summary_parts.append({"Section": "VALIDATION FLAGS", "Metric": "", "Value": ""})
        flag_cols = [c for c in df.columns if c.startswith("flag_")]
        # Always show all flags (including zeros) so missing-data checks are visible
        for col in flag_cols:
            n = int(df[col].sum())
            summary_parts.append({"Section": "", "Metric": col, "Value": n})
        summary_parts.append({"Section": "", "Metric": "", "Value": ""})

        # --- Missing data counts for key columns ---
        summary_parts.append({"Section": "MISSING DATA", "Metric": "", "Value": ""})
        for col in ["municipality", "city", "address", "cadastral_id", "building_type_raw", "epc_type", "class_current", "class_after_ecm", "epc_date_issue", "epc_date_expiry",
                    "footprint_m2", "gfa_m2", "heated_area_m2", "ep_delivered_current", "ep_delivered_after_ecm", "ep_primary_current", "ep_primary_after_ecm"]:
            m = df[col].isna().sum() or (df[col] == 0).sum()
            summary_parts.append({"Section": "", "Metric": f"{col} missing", "Value": m})

        # --- Part E: Carrier inference — overall + by regulation period ---
        if "estimated_main_carrier" in df.columns:
            # Overall
            summary_parts.append({"Section": "ESTIMATED MAIN CARRIER (quality_ok)", "Metric": "", "Value": ""})
            summary_parts.append({
                "Section": "", "Metric": "NOTE",
                "Value": "Resolved by intersecting carrier_from_eff and carrier_from_co2. "
                         "'unknown' = signals contradict each other (likely mixed carrier)."
            })
            n_ok = int(df["quality_ok"].sum())
            n_agree = int(df.loc[df["quality_ok"], "carrier_signals_agree"].sum())
            summary_parts.append({
                "Section": "", "Metric": "Signals consistent (all quality_ok)",
                "Value": f"{n_agree}/{n_ok} ({100*n_agree/max(n_ok,1):.1f}%)"
            })
            for carrier, n in df.loc[df["quality_ok"], "estimated_main_carrier"].value_counts().items():
                summary_parts.append({"Section": "", "Metric": carrier, "Value": n})
            summary_parts.append({"Section": "", "Metric": "", "Value": ""})

            # By regulation period
            summary_parts.append({"Section": "ESTIMATED MAIN CARRIER BY REGULATION PERIOD", "Metric": "", "Value": ""})
            for period, label in [
                ("reg_2022", "Наредба РД-02-20-3/2022"),
                ("reg_2016", "Наредба Е-РД-04-2/2016"),
                ("pre_2016", "РД-16-1058/2009 (pre-2016)"),
            ]:
                sub = df[df["quality_ok"] & (df["regulation_period"] == period)]
                n_p = len(sub)
                if n_p == 0:
                    continue
                n_ag = int(sub["carrier_signals_agree"].sum())
                summary_parts.append({
                    "Section": "", "Metric": label,
                    "Value": f"{n_ag}/{n_p} consistent ({100*n_ag/n_p:.1f}%)"
                })
                for carrier, n in sub["estimated_main_carrier"].value_counts().items():
                    summary_parts.append({"Section": "", "Metric": f"  {carrier}", "Value": n})
            summary_parts.append({"Section": "", "Metric": "", "Value": ""})

        # --- Part F: Feature completeness ---
        summary_parts.append({"Section": "FEATURE COMPLETENESS (quality_ok)", "Metric": "", "Value": ""})
        eng_cols = [
            "efficiency_ratio",
            "heated_area_ratio", "n_floors_est", "co2_intensity_kgkwh",
            "building_age", "is_new", "has_cooling"
        ]
        for col in eng_cols:
            if col in df_ml.columns:
                pct = 100 * df_ml[col].notna().mean()
                summary_parts.append({"Section": "", "Metric": col, "Value": f"{pct:.1f}%"})
        summary_parts.append({"Section": "", "Metric": "", "Value": ""})

        # Write summary
        pd.DataFrame(summary_parts).to_excel(writer, sheet_name="summary", index=False)

        # Sheet 4: per-category stats table
        def _cls_pct(series, cls, n_denom):
            """Return 'X.X%' of cls in series, or '' if denominator is 0."""
            if n_denom == 0:
                return ""
            return f"{100*(series == cls).sum()/n_denom:.1f}%"

        cat_rows = []
        for cat in sorted(df["building_type"].dropna().unique()):
            sub = df[(df["building_type"] == cat) & df["quality_ok"]]
            if len(sub) == 0:
                continue

            sub_pre  = sub[sub["regulation_period"] == "pre_2016"]
            sub_2016 = sub[sub["regulation_period"] == "reg_2016"]
            sub_2022 = sub[sub["regulation_period"] == "reg_2022"]
            n_val_2016 = int(sub_2016["class_expected"].notna().sum())
            n_val_2022 = int(sub_2022["class_expected"].notna().sum())

            row = {
                "category": cat,
                "n_buildings": len(sub),
                "n_pre2016": len(sub_pre),
                "n_reg2016": len(sub_2016),
                "n_reg2022": len(sub_2022),
                "ep_delivered_mean": round(sub["ep_delivered_current"].mean(), 1),
                "ep_delivered_median": round(sub["ep_delivered_current"].median(), 1),
                "ep_primary_mean": round(sub["ep_primary_current"].mean(), 1),
                "ep_primary_median": round(sub["ep_primary_current"].median(), 1),
                "efficiency_ratio_mean": round(sub["efficiency_ratio"].mean(), 3),
                "year_built_mean": round(sub["year_built"].mean(), 0),
                "gfa_mean": round(sub["gfa_m2"].mean(), 0),
                "n_mismatch_reg2016": int(sub_2016["flag_class_mismatch"].sum()),
                "n_mismatch_reg2022": int(sub_2022["flag_class_mismatch"].sum()),
            }

            # Current class % (all quality_ok for this category)
            n = len(sub)
            for cls in ["A", "B", "C", "D", "E", "F", "G"]:
                row[cls] = _cls_pct(sub["class_current"], cls, n)

            # Expected class % for reg_2016 validated records only
            for cls in ["A", "B", "C", "D", "E", "F", "G"]:
                row[f"{cls}_exp_2016"] = _cls_pct(sub_2016["class_expected"], cls, n_val_2016)

            # Expected class % for reg_2022 validated records only
            for cls in ["A", "B", "C", "D", "E", "F", "G"]:
                row[f"{cls}_exp_2022"] = _cls_pct(sub_2022["class_expected"], cls, n_val_2022)

            cat_rows.append(row)

        pd.DataFrame(cat_rows).to_excel(writer, sheet_name="per_category", index=False)

    n_ok = df["quality_ok"].sum()
    print(f"  Exported: {len(df)} total rows, {n_ok} in ml_ready sheet")
    print(f"  File: {output_path}")


# ============================================================================
# MAIN PIPELINE
# ============================================================================

def run_pipeline(input_path, output_path, sheet_name=None):
    """Run the full cleaning and feature engineering pipeline."""
    print("=" * 70)
    print("BULGARIAN EPC REGISTER: CLEANING AND FEATURE ENGINEERING")
    print("=" * 70)

    # Step 1: Load
    print("\n[1/7] Loading and standardising...")
    df = load_and_standardise(input_path, sheet_name)

    # Step 2: Basic cleaning
    print("\n[2/7] Basic cleaning...")
    df, basic_flags = clean_basic(df)

    # Step 3: Building type harmonisation
    print("\n[3/7] Harmonising building types...")
    df = harmonise_building_types(df)

    # Step 4: Range validation
    print("\n[4/7] Validating ranges and detecting outliers...")
    df = validate_ranges(df)

    # Step 5: Class validation
    print("\n[5/7] Validating EPC classes against Наредба thresholds...")
    df = validate_classes(df)

    # Step 6: Feature engineering
    print("\n[6/7] Engineering features...")
    df = engineer_features(df)

    # Step 7: Report & export
    print("\n[7/7] Generating report and exporting...")
    generate_report(df)
    export(df, output_path)

    return df
