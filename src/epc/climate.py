"""Climate of every record: settlement, climate zone and heating degree-days at 19 C.

Steps (assign_climate):
1. Settlement: the record's `city` + `municipality` are matched to the NSI settlement points
   (match_settlements; methods, in order: exact type + name + municipality; name within the
   municipality; name within the province, if unique; otherwise the location of the
   municipality's seat). Records without a municipality stay unmatched.
2. Climate zone: the zone polygon (bg_climate_zones_7801.gpkg) that contains the settlement
   point; points just outside every polygon (coast, border) take the nearest zone.
3. Heating degree-days at 19 C (hdd19), first available of:
   - "table1"      the settlement is a town listed in Table 1;
   - "seat_table1" the seat town of its municipality is listed in Table 1;
   - "zone"        the value of its climate zone (Table 2).
   Table 1 is preferred because it is per town and includes the altitude: note 2 of the
   regulation's Annex 3 applies the zone values below 500 m and scales them by the Table 1
   degree-days above.

Regulation: Наредба № РД-02-20-3 от 9.11.2022 г., Annex 3 (Приложение № 3 към чл. 54, ал. 2,
т. 1): Table 1 = degree-days per town, Table 2 = base climate values per climate zone.

Inputs : Data/SU_BG_NSI_NM_2025_1.gpkg (NSI settlement points; source: National Statistical
         Institute, free use with attribution), Data/bg_climate_zones_7801.gpkg (climate zones
         digitised at GATE Institute from the map of the regulation).
Columns added: settlement_ekatte, settlement_match, settlement_type (town / village / other),
         settlement_lon / settlement_lat (the point used: the settlement, or the seat town),
         climate_zone (1-9), hdd19, hdd_source (table1 / seat_table1 / zone).
climate_summary() gives the tables of the assignment check (written by pipeline step 02).
"""
import geopandas as gpd
import numpy as np
import pandas as pd

from epc.config import DATA_DIR

NSI_SETTLEMENTS = DATA_DIR / "SU_BG_NSI_NM_2025_1.gpkg"
CLIMATE_ZONES = DATA_DIR / "bg_climate_zones_7801.gpkg"
ZONE_CRS = "EPSG:7801"   # projected CRS of the zone map (metres), used for distances

# Table 1 (Annex 3), Наредба No РД-02-20-3 от 9.11.2022 г.
# Town -> (heating days at 19 C, degree-days at 19 C, heating days at 17 C, degree-days at 17 C).
HEATING_DEGREE_DAYS_TABLE1_2022 = {
    "гр. Айтос": (175, 2400, 175, 2030), "гр. Ардино": (180, 2500, 180, 2140),
    "гр. Асеновград": (170, 2400, 167, 2060), "гр. Балчик": (180, 2400, 180, 2040),
    "гр. Белоградчик": (195, 3000, 195, 2610), "гр. Берковица": (195, 3000, 195, 2610),
    "гр. Благоевград": (170, 2400, 170, 2060), "гр. Бойчиновци": (180, 2800, 180, 2440),
    "гр. Ботевград": (190, 2800, 190, 2420), "гр. Брезник": (210, 3200, 210, 2780),
    "гр. Бургас": (170, 2300, 170, 1960), "гр. Бяла": (175, 2700, 175, 2350),
    "гр. Бяла Слатина": (175, 3000, 175, 2650), "гр. Варна": (180, 2400, 180, 2040),
    "гр. Велинград": (200, 3300, 200, 2860), "гр. Видин": (185, 2800, 185, 2430),
    "гр. Враца": (180, 2700, 180, 2340), "гр. Габрово": (190, 2800, 190, 2420),
    "гр. Генерал Тошево": (190, 2800, 190, 2420), "гр. Годеч": (200, 3100, 200, 2700),
    "гр. Горна Оряховица": (180, 2700, 180, 2340), "гр. Гоце Делчев": (180, 2600, 180, 2240),
    "гр. Горни Чифлик": (185, 2500, 185, 2130), "гр. Грудово": (175, 2400, 175, 2050),
    "гр. Девин": (210, 3000, 210, 2580), "гр. Димитровград": (175, 2400, 175, 2050),
    "гр. Добрич": (190, 2800, 190, 2420), "гр. Дряново": (185, 2700, 185, 2330),
    "гр. Дулово": (190, 2800, 190, 2420), "гр. Дупница": (190, 2700, 190, 2320),
    "гр. Елена": (190, 2800, 190, 2420), "гр. Елин Пелин": (195, 2900, 195, 2510),
    "гр. Елхово": (175, 2400, 175, 2050), "гр. Златарица": (185, 2800, 185, 2430),
    "гр. Ивайловград": (170, 2300, 170, 1960), "гр. Исперих": (190, 2800, 190, 2420),
    "гр. Ихтиман": (195, 3400, 195, 3010), "гр. Казанлък": (190, 2800, 190, 2420),
    "гр. Карлово": (180, 2600, 180, 2240), "гр. Карнобат": (175, 2400, 175, 2050),
    "гр. Кнежа": (190, 3000, 190, 2620), "гр. Копривщица": (250, 4000, 250, 3500),
    "гр. Котел": (190, 2800, 190, 2420), "гр. Крумовград": (175, 2400, 175, 2050),
    "гр. Кубрат": (185, 2800, 185, 2430), "гр. Кула": (190, 3000, 190, 2620),
    "гр. Кърджали": (175, 2400, 175, 2050), "гр. Кюстендил": (190, 2700, 190, 2320),
    "гр. Ловеч": (180, 2700, 180, 2340), "гр. Лом": (180, 2700, 180, 2340),
    "гр. Луковит": (180, 2600, 180, 2240), "гр. Мадан": (210, 3000, 210, 2580),
    "гр. Малко Търново": (170, 2200, 170, 1860), "гр. Момчилград": (180, 2500, 180, 2140),
    "гр. Монтана": (180, 2800, 180, 2440), "гр. Никопол": (175, 2600, 175, 2250),
    "гр. Нова Загора": (175, 2400, 175, 2050), "гр. Нови пазар": (190, 2800, 190, 2420),
    "гр. Омуртаг": (190, 2800, 190, 2420), "гр. Оряхово": (175, 2600, 175, 2250),
    "гр. Павликени": (180, 2700, 180, 2340), "гр. Пазарджик": (175, 2500, 175, 2150),
    "гр. Панагюрище": (195, 3000, 195, 2610), "гр. Перник": (195, 3000, 195, 2610),
    "гр. Петрич": (155, 2000, 155, 1690), "гр. Пещера": (165, 3000, 165, 2270),
    "гр. Пирдоп": (180, 3100, 180, 2740), "гр. Плевен": (180, 2700, 180, 2340),
    "гр. Пловдив": (175, 2500, 175, 2150), "гр. Поморие": (170, 2300, 170, 1960),
    "гр. Попово": (185, 2800, 185, 2430), "гр. Преслав": (190, 2800, 190, 2420),
    "гр. Провадия": (180, 2600, 180, 2240), "гр. Първомай": (180, 2600, 180, 2240),
    "гр. Радомир": (185, 3000, 185, 2630), "гр. Разград": (190, 2800, 190, 2420),
    "гр. Разлог": (220, 3300, 220, 2860), "гр. Русе": (175, 2600, 175, 2250),
    "гр. Самоков": (220, 3300, 220, 2860), "гр. Сандански": (160, 2100, 160, 1780),
    "гр. Свиленград": (165, 2200, 165, 1870), "гр. Свищов": (175, 2600, 175, 2250),
    "гр. Своге": (195, 3000, 195, 2610), "гр. Севлиево": (185, 2800, 185, 2430),
    "гр. Силистра": (180, 2700, 180, 2340), "гр. Сливен": (175, 2400, 175, 2050),
    "гр. Сливница": (200, 3100, 200, 2700), "гр. Смолян": (240, 3600, 240, 3120),
    "гр. София": (190, 2900, 190, 2520), "гр. Созопол": (160, 2100, 160, 2780),
    "гр. Стара Загора": (170, 2300, 170, 1960), "гр. Тервел": (190, 2800, 190, 2420),
    "гр. Тетевен": (195, 3000, 195, 2610), "гр. Тополовград": (170, 2400, 170, 2600),
    "гр. Троян": (195, 3000, 195, 2610), "гр. Трън": (220, 3500, 220, 3060),
    "гр. Трявна": (190, 2800, 190, 2420), "гр. Тутракан": (180, 2700, 180, 2340),
    "гр. Търговище": (190, 2800, 190, 2420), "гр. Велико Търново": (180, 2600, 180, 2240),
    "гр. Харманли": (170, 2300, 170, 1960), "гр. Хасково": (175, 2300, 175, 1950),
    "гр. Хисаря": (175, 2500, 175, 2150), "гр. Царево": (160, 2100, 160, 1780),
    "гр. Чепеларе": (250, 3800, 250, 3300), "гр. Чирпан": (180, 2600, 180, 2240),
    "гр. Шумен": (190, 2800, 190, 2420), "гр. Ямбол": (180, 2500, 180, 2140),
}
DD19_IDX = 1   # position of the 19 C degree-days in the Table 1 tuples

# Table 2 (Annex 3): degree-days at an average indoor temperature of 19 C, per climate zone.
HDD19_TABLE2_BY_ZONE = {1: 2400, 2: 2800, 3: 2600, 4: 2700, 5: 2300, 6: 2400, 7: 2900, 8: 2300, 9: 2100}

# Table 1 towns whose name is not the current NSI name: Table 1 name -> NSI town name.
TABLE1_NSI_NAMES = {
    "гр. Преслав": "Велики Преслав",   # renamed Велики Преслав
    "гр. Грудово": "Средец",           # renamed Средец
}
# Table 1 towns that cannot be placed: two towns are called Бяла (Ruse and Varna provinces) and
# Table 1 does not say which; no NSI town is called Горни Чифлик. Their records take the zone value.
TABLE1_UNPLACED = {"гр. Бяла", "гр. Горни Чифлик"}

# Register municipality name -> NSI municipality name.
MUNICIPALITY_NSI_NAMES = {"Добричка": "Добрич-селска"}
# Seat of the municipalities that have no settlement of the same name (NSI municipality ->
# (seat town, municipality of the seat)). Every other municipality's seat is the settlement
# with the municipality's name.
MUNICIPALITY_SEATS = {
    "Столична": ("София", "Столична"),
    "Добрич-селска": ("Добрич", "Добрич"),
    "Марица": ("Пловдив", "Пловдив"),
    "Родопи": ("Пловдив", "Пловдив"),
    "Тунджа": ("Ямбол", "Ямбол"),
}

NSI_TYPES = {"гр.": "town", "с.": "village"}   # anything else (ман.) -> "other"


def _province_name(province):
    """Register province ("област Варна", "София-град") -> NSI district name."""
    if pd.isna(province):
        return None
    if province == "София-град":
        return "София (столица)"
    return province.replace("област ", "", 1).strip()


def _split_settlement(city):
    """'гр. Бяла' -> ('гр.', 'Бяла'); prefixes such as 'с.о.' or 'к.к.' are kept as the type."""
    if pd.isna(city) or not str(city).strip():
        return None, None
    parts = str(city).strip().split(" ", 1)
    if len(parts) == 2 and parts[0].endswith("."):
        return parts[0], parts[1].strip()
    return None, str(city).strip()


def load_settlements():
    """NSI settlement points with their climate zone (and distance to it, m) and Table 1 value.
    Columns: ekatte, name, nsi_type, settlement_type, municipality, district, lon, lat,
    climate_zone, zone_distance_m, hdd19_table1, geometry (EPSG:7801)."""
    nsi = gpd.read_file(NSI_SETTLEMENTS).to_crs(ZONE_CRS)
    s = gpd.GeoDataFrame({
        "ekatte": nsi["Identifier"], "name": nsi["Name"], "nsi_type": nsi["Type"],
        "municipality": nsi["MunName"], "district": nsi["DistrName"],
        "lon": nsi["xcoord"], "lat": nsi["ycoord"],
    }, geometry=nsi.geometry, crs=ZONE_CRS)
    s["settlement_type"] = s["nsi_type"].map(NSI_TYPES).fillna("other")

    zones = gpd.read_file(CLIMATE_ZONES).to_crs(ZONE_CRS)
    zones = zones[zones["climate_z"].notna()][["climate_z", "geometry"]]
    joined = gpd.sjoin_nearest(s, zones, how="left", distance_col="zone_distance_m")
    joined = joined[~joined.index.duplicated(keep="first")]   # ties on a shared border
    s["climate_zone"] = joined["climate_z"].astype(int)
    s["zone_distance_m"] = joined["zone_distance_m"].round(0)

    table1 = {}
    for town, values in HEATING_DEGREE_DAYS_TABLE1_2022.items():
        if town in TABLE1_UNPLACED:
            continue
        table1[TABLE1_NSI_NAMES.get(town, town.replace("гр. ", "", 1))] = values[DD19_IDX]
    is_town = s["nsi_type"] == "гр."
    s["hdd19_table1"] = np.where(is_town, s["name"].map(table1), np.nan)
    return s


def municipality_seats(settlements):
    """NSI municipality -> index (in `settlements`) of its seat settlement."""
    seats = {}
    for muni in settlements["municipality"].unique():
        seat_name, seat_muni = MUNICIPALITY_SEATS.get(muni, (muni, muni))
        cand = settlements[(settlements["name"] == seat_name) & (settlements["municipality"] == seat_muni)]
        if len(cand):
            # prefer the town if both a town and a village carry the name
            seats[muni] = cand.sort_values("nsi_type", key=lambda t: t != "гр.").index[0]
    return seats


def match_settlements(df, settlements):
    """Settlement of every record. Returns a DataFrame indexed like df with settlement_index
    (row of `settlements`, NaN if unmatched), seat_index and settlement_match
    (exact / name_in_municipality / name_in_province / municipality_seat / unmatched)."""
    seats = municipality_seats(settlements)
    name_cf = settlements["name"].str.casefold()
    keys = df[["city", "municipality", "province"]].drop_duplicates()
    rows = []
    for city, muni_raw, province in keys.itertuples(index=False):
        prefix, name = _split_settlement(city)
        muni = None if pd.isna(muni_raw) else str(muni_raw).replace("община ", "", 1).strip()
        muni = MUNICIPALITY_NSI_NAMES.get(muni, muni)
        district = _province_name(province)
        in_muni = settlements["municipality"] == muni
        same_name = name_cf == name.casefold() if name else pd.Series(False, index=settlements.index)

        idx, method = None, "unmatched"
        cand = settlements[same_name & in_muni & (settlements["nsi_type"] == prefix)]
        if len(cand):
            idx, method = cand.index[0], "exact"
        else:
            cand = settlements[same_name & in_muni]
            if len(cand):
                idx, method = cand.index[0], "name_in_municipality"
            else:
                cand = settlements[same_name & (settlements["district"] == district)]
                if len(cand) == 1:
                    idx, method = cand.index[0], "name_in_province"
                elif muni in seats:
                    idx, method = seats[muni], "municipality_seat"
        if method == "exact" and len(cand) > 1 and district is not None:
            # same type + name + municipality twice (two towns Бяла): use the province
            in_district = cand[cand["district"] == district]
            if len(in_district):
                idx = in_district.index[0]
        seat_muni = settlements.at[idx, "municipality"] if idx is not None and method != "municipality_seat" else muni
        rows.append({"city": city, "municipality": muni_raw, "province": province,
                     "settlement_index": idx, "seat_index": seats.get(seat_muni, seats.get(muni)),
                     "settlement_match": method, "_prefix": prefix})
    lookup = pd.DataFrame(rows)
    out = df[["city", "municipality", "province"]].merge(lookup, on=["city", "municipality", "province"], how="left")
    out.index = df.index   # a left merge keeps the order of df
    return out[["settlement_index", "seat_index", "settlement_match", "_prefix"]]


def assign_climate(df, settlements=None):
    """Add settlement_ekatte, settlement_match, settlement_type, climate_zone, hdd19 and
    hdd_source to a copy of df (see the module docstring)."""
    s = load_settlements() if settlements is None else settlements
    m = match_settlements(df, s)
    df = df.copy()
    at = lambda col, idx: idx.map(lambda i: s.at[i, col] if pd.notna(i) else np.nan)   # noqa: E731

    by_settlement = m["settlement_match"].isin(["exact", "name_in_municipality", "name_in_province"])
    df["settlement_ekatte"] = at("ekatte", m["settlement_index"]).where(by_settlement)
    df["settlement_match"] = m["settlement_match"]
    prefix_type = m["_prefix"].map(NSI_TYPES).fillna("other")
    df["settlement_type"] = at("settlement_type", m["settlement_index"]).where(by_settlement, prefix_type)
    df.loc[m["settlement_match"] == "unmatched", "settlement_type"] = np.nan
    df["settlement_lon"] = at("lon", m["settlement_index"])
    df["settlement_lat"] = at("lat", m["settlement_index"])
    df["climate_zone"] = at("climate_zone", m["settlement_index"])

    own = at("hdd19_table1", m["settlement_index"]).where(by_settlement)
    seat = at("hdd19_table1", m["seat_index"])
    zone = df["climate_zone"].map(HDD19_TABLE2_BY_ZONE)
    df["hdd19"] = own.fillna(seat).fillna(zone)
    df["hdd_source"] = np.select([own.notna(), seat.notna(), zone.notna()],
                                 ["table1", "seat_table1", "zone"], default=None)
    df["hdd_source"] = df["hdd_source"].replace({None: np.nan})
    return df


def climate_summary(df):
    """Tables of the climate-assignment check for records that went through assign_climate.
    Returns {name: DataFrame}: settlement_match, hdd_source, settlement_type (counts and %),
    by_zone (records, Table 2 value, min / median / max hdd19, share from each source) and
    not_by_name (records not matched by their own settlement name, grouped by city and
    municipality)."""
    n = len(df)

    def counts(col):
        c = df[col].fillna("(none)").value_counts().rename("records").to_frame()
        c["pct"] = (c["records"] / n * 100).round(1)
        return c.rename_axis(col).reset_index()

    z = df.dropna(subset=["climate_zone"])
    by_zone = z.groupby("climate_zone").agg(records=("hdd19", "size"), hdd19_min=("hdd19", "min"),
                                            hdd19_median=("hdd19", "median"), hdd19_max=("hdd19", "max"))
    by_zone.insert(1, "table2_hdd19", [HDD19_TABLE2_BY_ZONE[int(k)] for k in by_zone.index])
    src = pd.crosstab(z["climate_zone"], z["hdd_source"])
    by_zone = by_zone.join(src.add_prefix("records_"))
    by_zone.index = by_zone.index.astype(int)

    other = df[~df["settlement_match"].isin(["exact"])]
    not_by_name = (other.groupby(["settlement_match", "city", "municipality"], dropna=False).size()
                   .rename("records").reset_index().sort_values(["settlement_match", "records"], ascending=[True, False]))
    return {"settlement_match": counts("settlement_match"), "hdd_source": counts("hdd_source"),
            "settlement_type": counts("settlement_type"), "by_zone": by_zone.reset_index(),
            "not_by_name": not_by_name}
