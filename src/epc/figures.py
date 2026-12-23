"""Figures of the paper.

- fig_climate_assignment: climate zones of the regulation shaded by their degree-days (Table 2),
  and the quality-controlled records at their settlement, coloured by where their degree-days
  come from (own Table 1 value, seat town's Table 1 value, zone value).
- fig_era_by_class: records per construction era, stacked by EPC class.
- fig_energy_by_type_violin: delivered energy of the quality-controlled records by building
  type, in-use vs. design-phase certificates (split violins).
- fig_pred_vs_actual_delivered / _primary: predicted against certified energy, in-use vs.
  design-phase certificates, both feature sets.
- fig_r2_map: R2 by climate zone and municipality.
- fig_worst_performers: share of the EPBD Art. 9 worst performers among in-use certificates
  (worst 43 % residential / 16 % non-residential) found by the RF and by two no-model rankings
  (construction year; type x era median), against random.
- fig_permutation_importance_grouped: grouped permutation importance of the two feature sets
  (rows) for delivered and primary energy (columns).
- fig_mdape_shares_municipality: MdAPE of each municipality (at least 150 records) against its
  share of design-phase certificates and of non-residential buildings, both targets, with
  Spearman rho and a Theil-Sen line.

MdAPE = median absolute percentage error, median |pred - actual| / actual, in %. Segments are
compared by MdAPE: R2 depends on the spread of the actual values within the segment.

Every figure is written as PDF to Output/national/figures/. Colour pairs are checked for protan-,
deutan- and tritanopia, with a second cue (marker shape, hatching, line style) where colour
separates categories. Run with pipeline/06_figures.py.
"""
import warnings

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

from epc.climate import CLIMATE_ZONES, HDD19_TABLE2_BY_ZONE, ZONE_CRS
from epc.config import (BLUE, FIG_DIR, GRAY_OTHER, GRID, INK, INK_SECONDARY, RED, REGISTER_CLIMATE,
                        RESULTS_DIR, SEEDS, SURFACE)
from epc.pools import is_cleaned

warnings.filterwarnings("ignore")
SEQ_BLUE_CMAP = LinearSegmentedColormap.from_list("seq_blue", ["#cde2fb", "#86b6ef", "#2a78d6", "#0d366b"])
# Source of the degree-days -> (colour, marker, legend label). Yellow / red / violet: every pair
# stays distinguishable under protan-, deutan- and tritanopia;
# the marker shape is a second cue for print and colour-blind readers.
HDD_SOURCE_STYLE = {
    "table1": ("#eda100", "o", "own Table 1 value"),
    "seat_table1": ("#6250d6", "s", "seat town's Table 1 value"),
    "zone": (RED, "^", "zone value (Table 2)"),
}
# Certificate type: blue / orange, colour-blind safe (categorical slots 1 and 2).
CERT_COLORS = {"In-use": BLUE, "Design-phase": "#eb6834"}
SMALL_GROUP_N = 30      # groups below this are drawn hatched and lighter (unreliable shape)
ENERGY_XMAX = 650       # kWh/m2/yr; about 1% of records lie above and are not drawn


def apply_style():
    """Matplotlib style of the paper figures, with larger text for
    print and fonts embedded as TrueType in the PDFs."""
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "axes.edgecolor": GRID,
        "axes.labelcolor": INK, "text.color": INK, "xtick.color": INK,
        "ytick.color": INK, "axes.grid": True, "axes.axisbelow": True,
        "grid.color": GRID, "grid.linewidth": 0.8, "axes.spines.top": False,
        "axes.spines.right": False, "axes.spines.left": False, "font.size": 13,
        "axes.labelsize": 13, "axes.titlesize": 13, "xtick.labelsize": 12, "ytick.labelsize": 12,
        "legend.fontsize": 12, "pdf.fonttype": 42, "ps.fonttype": 42,
    })


def _save(fig, stem):
    """Write the figure as PDF (vector, for the paper) to FIG_DIR."""
    out = FIG_DIR / f"{stem}.pdf"
    fig.savefig(out, bbox_inches="tight", facecolor=fig.get_facecolor())
    print(f"Written: {out}")
    plt.close(fig)


def climate_map(df=None):
    """Climate zones shaded by their Table 2 degree-days; one dot per settlement (area ~ number
    of quality-controlled records), coloured by the source of the records' degree-days. Records
    placed at their municipality's seat are drawn at the seat."""
    if df is None:
        df = pd.read_excel(REGISTER_CLIMATE, sheet_name="all_records")
    q = df[is_cleaned(df) & df["hdd19"].notna()]
    zones = gpd.read_file(CLIMATE_ZONES).to_crs(ZONE_CRS)
    zones = zones[zones["climate_z"].notna()].dissolve("climate_z").reset_index()
    zones["hdd19"] = zones["climate_z"].astype(int).map(HDD19_TABLE2_BY_ZONE)

    pts = q.groupby(["settlement_lon", "settlement_lat", "hdd_source"]).size().rename("n").reset_index()
    pts = gpd.GeoDataFrame(pts, geometry=gpd.points_from_xy(pts.settlement_lon, pts.settlement_lat),
                           crs="EPSG:4326").to_crs(ZONE_CRS)

    fig, ax = plt.subplots(figsize=(11, 7.8))
    zones.plot(column="hdd19", cmap=SEQ_BLUE_CMAP, ax=ax, edgecolor=SURFACE, linewidth=1.2, legend=True,
               legend_kwds={"label": "Degree-days of the zone at 19 °C (Table 2)", "shrink": 0.55})
    for _, z in zones.iterrows():
        p = z.geometry.representative_point()
        ax.text(p.x, p.y, f"z{int(z.climate_z)}", fontsize=11.5, fontweight="bold", color=INK, ha="center")
    for source, (color, marker, label) in HDD_SOURCE_STYLE.items():
        d = pts[pts.hdd_source == source]
        ax.scatter(d.geometry.x, d.geometry.y, s=np.sqrt(d.n) * 6, color=color, marker=marker,
                   edgecolor=SURFACE, linewidth=0.6, alpha=0.9, label=f"{label} ({int(d.n.sum()):,} records)")
    leg = ax.legend(loc="upper left", bbox_to_anchor=(0, -0.01), ncol=3, frameon=False, fontsize=11,
                    title="Degree-days of the record from", title_fontsize=11)
    for handle in leg.legend_handles:
        handle.set_sizes([40])   # same marker size for every source in the legend
    ax.set_axis_off()
    fig.tight_layout()
    _save(fig, "fig_climate_assignment")


def importance_figure():
    """Horizontal bars of permutation importance (mean +- SD): one row per feature set, one
    column per target (delivered left, primary right). Both panels of a row share one feature
    axis (labels on the left only), sorted by the importance in the left column (delivered); all panels
    share the x scale. The SDs are small (<= 0.025), so each bar also carries 'mean +- SD' as
    text and the error bars are drawn dark, with caps, on lighter bars.
    Feature groups of epc.importance.FEATURE_GROUPS (columns of a group shuffled together)."""
    imp = pd.read_csv(RESULTS_DIR / "permutation_importance_grouped.csv").rename(columns={"group": "feature"})
    sets = [("EPC_based", "EPC-based (certificate fields)"),
            ("Deployable", "Deployable (cadastral + NSI fields)")]
    targets = [t for t in [("delivered", "Delivered energy"), ("primary", "Primary energy (non-renewable)")]
               if t[0] in set(imp.target)]
    n_rows = [imp[imp.feature_set == fs].feature.nunique() for fs, _ in sets]
    fig, axes = plt.subplots(len(sets), len(targets), figsize=(6.6 * len(targets) + 2.5, 0.42 * sum(n_rows) + 2.6),
                             gridspec_kw={"height_ratios": n_rows}, sharex=True, sharey="row", squeeze=False)
    xmax = (imp.importance_mean + imp.importance_std).max() * 1.32   # room for the value labels
    for i, (fs, fs_title) in enumerate(sets):
        d_fs = imp[imp.feature_set == fs]
        order = d_fs[d_fs.target == targets[0][0]].set_index("feature").importance_mean.sort_values().index
        ypos = np.arange(len(order))
        for j, (t, t_title) in enumerate(targets):
            ax = axes[i, j]
            d = d_fs[d_fs.target == t].set_index("feature").reindex(order)
            mean = d.importance_mean.clip(lower=0)
            ax.barh(ypos, mean, height=0.62, color="#a9cbf3", zorder=2)
            ax.errorbar(mean, ypos, xerr=d.importance_std, fmt="none", ecolor=INK, elinewidth=1.4,
                        capsize=3.5, capthick=1.4, zorder=3)
            for y, m, s in zip(ypos, d.importance_mean, d.importance_std):
                ax.text(max(m, 0) + s + 0.012, y, f"{m:.3f} ± {s:.3f}", va="center", ha="left",
                        fontsize=10, color=INK_SECONDARY)
            ax.set_title(f"{fs_title}\n{t_title}", loc="left", fontsize=12, fontweight="bold", color=INK)
            ax.grid(axis="y", visible=False)
            ax.set_xlim(0, xmax)
            ax.tick_params(axis="y", length=0)
        axes[i, 0].set_yticks(ypos)
        axes[i, 0].set_yticklabels(order)
        for ax in axes[i, 1:]:
            ax.tick_params(axis="y", labelleft=False)
    for ax in axes[-1]:
        ax.set_xlabel("Drop in $R^2$ when the group is shuffled\n(mean ± SD over 15 repeats)")
    fig.tight_layout()
    _save(fig, "fig_permutation_importance_grouped")


TARGET_TITLES = {"delivered": "Delivered energy", "primary": "Primary energy (non-renewable)"}
FEATURE_SET_TITLES = {"Deployable": "Deployable", "EPC_based": "EPC-based"}
DEPLOYABLE_COLOR = "#eda100"


def _runs(target, feature_set):
    """Saved out-of-fold predictions of the national cleaned RF runs, one frame per seed."""
    return [pd.read_csv(RESULTS_DIR / "_runs" / f"{target}__national_cleaned__{feature_set}__RF__seed{s}.csv")
            for s in SEEDS]


def _r2(d):
    return 1 - ((d.actual - d.pred) ** 2).sum() / ((d.actual - d.actual.mean()) ** 2).sum()


def _mdape(d):
    """Median absolute percentage error (%)."""
    return 100 * ((d.pred - d.actual).abs() / d.actual).median()


TRANSLIT = dict(zip("абвгдежзийклмнопрстуфхцчшщъьюя",
                    ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s",
                     "t", "u", "f", "h", "ts", "ch", "sh", "sht", "a", "y", "yu", "ya"]))


def municipality_en(name):
    """Bulgarian streamlined transliteration of a municipality name (Столична = Sofia)."""
    name = name.replace("община ", "").strip()
    if name == "Столична":
        return "Sofia"
    words = []
    for w in name.split():
        low = w.lower()
        low = low[:-2] + "ia" if low.endswith("ия") else low
        en = "".join(TRANSLIT.get(ch, ch) for ch in low)
        words.append(en[:1].upper() + en[1:])
    return " ".join(words)


def r2_map(df=None, min_n=150):
    """Map of R2: climate zones shaded by the value of their records,
    municipalities with at least `min_n` records as dots at their main settlement, filled by
    their own value (same colour scale, dark = accurate); rows = feature sets, columns = targets.
    National cleaned pool, RF, mean over seeds."""
    if df is None:
        df = pd.read_excel(REGISTER_CLIMATE, sheet_name="all_records")
    q = df[is_cleaned(df) & df["settlement_lon"].notna()]
    main = (q.groupby(["municipality", "settlement_lon", "settlement_lat"]).size().rename("n").reset_index()
            .sort_values("n").groupby("municipality").tail(1).set_index("municipality"))
    zones = gpd.read_file(CLIMATE_ZONES).to_crs(ZONE_CRS)
    zones = zones[zones["climate_z"].notna()].dissolve("climate_z").reset_index()
    zones["zone"] = zones["climate_z"].astype(int).astype(str)

    s = pd.read_csv(RESULTS_DIR / "scores_summary.csv")
    s = s[(s.eval_set == "national") & (s.pool == "national_cleaned") & (s.model == "RF")]
    s = s.assign(segment=s.segment.astype(str), value=s.r2_mean)
    colors = ["#f3e9d2", "#86b6ef", "#2a78d6", "#0d366b"]
    cmap = LinearSegmentedColormap.from_list("acc", colors)
    norm = plt.Normalize(0, 0.8)

    fig, axes = plt.subplots(2, 2, figsize=(15, 9))
    fig.subplots_adjust(wspace=0.02, hspace=0.12, right=0.86)
    for i, fs in enumerate(FEATURE_SET_TITLES):
        for j, target in enumerate(("delivered", "primary")):
            ax = axes[i, j]
            st = s[(s.target == target) & (s.feature_set == fs)]
            zr = st[st.grouping == "climate_zone"].set_index("segment").value
            z = zones.assign(value=zones.zone.map(zr))
            z.plot(column="value", cmap=cmap, norm=norm, ax=ax, edgecolor=SURFACE, linewidth=1.2)
            for _, row in z.iterrows():
                p = row.geometry.representative_point()
                ax.text(p.x, p.y, f"z{row.zone}: {row.value:.2f}", fontsize=9.5, fontweight="bold",
                        color=INK, ha="center", va="center", zorder=5,
                        bbox=dict(boxstyle="round,pad=0.15", facecolor=SURFACE, edgecolor="none", alpha=0.85))
            m = st[(st.grouping == "municipality") & (st.n >= min_n)].set_index("segment")
            m = m.join(main[["settlement_lon", "settlement_lat"]])
            pts = gpd.GeoDataFrame(m, geometry=gpd.points_from_xy(m.settlement_lon, m.settlement_lat),
                                   crs="EPSG:4326").to_crs(ZONE_CRS)
            ax.scatter(pts.geometry.x, pts.geometry.y, s=np.sqrt(pts.n) * 5, c=pts.value, cmap=cmap,
                       norm=norm, edgecolor=INK, linewidth=0.7, zorder=3)
            sofia = pts.loc["община Столична"]
            ax.annotate(f"Sofia {sofia.value:.2f}", (sofia.geometry.x, sofia.geometry.y), xytext=(8, -12),
                        textcoords="offset points", fontsize=10, color=INK, fontweight="bold", zorder=6,
                        bbox=dict(boxstyle="round,pad=0.15", facecolor=SURFACE, edgecolor="none", alpha=0.85))
            ax.set_axis_off()
            ax.set_title(f"{TARGET_TITLES[target]}, {FEATURE_SET_TITLES[fs]}", loc="left", fontsize=12,
                         fontweight="bold", color=INK)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    fig.colorbar(sm, cax=fig.add_axes([0.88, 0.3, 0.015, 0.4]), label="$R^2$ (RF, mean over five seeds)")
    _save(fig, "fig_r2_map")


SHARE_AXES = [("design", "Design-phase certificates (%)"), ("nonres", "Non-residential buildings (%)")]
PRIMARY_COLOR = "#eda100"


def mdape_by_group(level, min_n=0, feature_set="EPC_based"):
    """MdAPE (%), design-phase share (%) and non-residential share (%) of each group of
    `level` (municipality, climate_zone) with at least `min_n` records, per target; national
    cleaned RF runs, computed per seed then averaged."""
    rows = []
    for target in TARGET_TITLES:
        for d in _runs(target, feature_set):
            for k, g in d.groupby(level):
                if len(g) < min_n:
                    continue
                rows.append({"target": target, "group": k,
                             "MdAPE": _mdape(g),
                             "design": 100 * g.is_new.mean(),
                             "nonres": 100 * (~g.building_type.str.startswith("Residential")).mean()})
    return pd.DataFrame(rows).groupby(["target", "group"]).mean().reset_index()


def mdape_share_figure(level="municipality", min_n=150, xmax=None, figsize=(12, 9)):
    """MdAPE of each group (x) against its share of design-phase certificates (left) and of
    non-residential buildings (right); rows = targets. Dashed line = Theil-Sen fit, title =
    Spearman rho over the groups. Groups with MdAPE above `xmax` (None = no limit) are drawn as a
    triangle at the edge (their true value is used for rho and the line). Returns the figure."""
    from scipy.stats import spearmanr, theilslopes

    t = mdape_by_group(level, min_n)
    colors = {"delivered": BLUE, "primary": PRIMARY_COLOR}
    fig, axes = plt.subplots(2, 2, figsize=figsize, sharex=True)
    for row, target in zip(axes, TARGET_TITLES):
        s = t[t.target == target]
        inside = s.MdAPE <= xmax if xmax else s.MdAPE == s.MdAPE
        for ax, (col, ylab) in zip(row, SHARE_AXES):
            ax.scatter(s.MdAPE[inside], s[col][inside], s=42, color=colors[target], edgecolor="white", lw=0.7,
                       zorder=3)
            if not inside.all():
                ax.scatter([xmax] * (~inside).sum(), s[col][~inside], s=55, marker=">", color=colors[target],
                           zorder=3)
            slope, icpt, _, _ = theilslopes(s[col], s.MdAPE)
            xs = np.array([s.MdAPE.min(), min(s.MdAPE.max(), xmax) if xmax else s.MdAPE.max()])
            ax.plot(xs, icpt + slope * xs, color=INK_SECONDARY, lw=1.3, ls="--", zorder=2)
            rho = spearmanr(s.MdAPE, s[col])
            ax.set_title(f"{TARGET_TITLES[target]}:  ρ = {rho.statistic:.2f}, p = {rho.pvalue:.3f}",
                         loc="left", fontsize=12, fontweight="bold", color=INK)
            ax.set_ylabel(ylab)
            if xmax:
                ax.set_xlim(None, xmax + 2)
    for ax in axes[1]:
        ax.set_xlabel("MdAPE (%)")
    fig.tight_layout()
    return fig


def mdape_share_scatter():
    """Writes fig_mdape_shares_municipality.pdf (mdape_share_figure for municipalities)."""
    fig = mdape_share_figure("municipality", min_n=150)
    _save(fig, "fig_mdape_shares_municipality")


FEATURE_SET_COLORS = {"EPC_based": BLUE, "Deployable": DEPLOYABLE_COLOR}


# No-model rankings of the worst performers: grey, told apart by hatching (second cue).
BASELINE_STYLES = {
    "construction_year": ("Construction year (no model)", GRAY_OTHER, ""),
    "archetype_median": ("Type x era median (no model)", "#e4e3dc", "///"),
}


def worst_performers_figure(model="RF"):
    """EPBD 2024/1275 Art. 9 worst performers, national records, in-use certificates only: share
    of the true worst 43 % (residential) / 16 % (non-residential) also among the predicted worst,
    for the two no-model rankings (construction year, oldest first; median primary energy of the
    building's type x construction era, in-sample) and the RF with both feature sets; the dashed
    line is a random selection (scores the share itself). In-use only because on all
    certificates the residential score is inflated by the design-phase records: they are 45 % of
    the residential records but almost never among the worst."""
    sel = lambda d: d[(d.eval_set == "national") & (d.subset == "existing")]
    rf = sel(pd.read_csv(RESULTS_DIR / "class_primary_target_worst_share.csv"))
    rf = rf[rf.model == model]
    base = sel(pd.read_csv(RESULTS_DIR / "class_worst_baselines.csv"))
    # (key, label, colour, hatch, values by group)
    methods = [(m, *BASELINE_STYLES[m], base[base.method == m].set_index("group").found_mean)
               for m in BASELINE_STYLES]
    methods += [(fs, f"RF, {FEATURE_SET_TITLES[fs]}", FEATURE_SET_COLORS[fs], "",
                 rf[rf.feature_set == fs].set_index("group").found_mean) for fs in ["Deployable", "EPC_based"]]
    groups = [("residential", "Residential"), ("non_residential", "Non-residential")]
    w = 0.2

    fig, ax = plt.subplots(figsize=(9, 5.6))
    for g, (grp, label) in enumerate(groups):
        for j, (_, _, colour, hatch, values) in enumerate(methods):
            v = 100 * values[grp]
            xi = g + (j - (len(methods) - 1) / 2) * w
            ax.bar(xi, v, w * 0.9, color=colour, hatch=hatch, edgecolor=INK_SECONDARY if hatch else colour,
                   linewidth=0.6, zorder=2)
            ax.text(xi, v + 1, f"{v:.0f}", ha="center", va="bottom", fontsize=10.5, zorder=4,
                    bbox=dict(facecolor=SURFACE, edgecolor="none", pad=0.6))   # readable over the random line
        share = 100 * rf[rf.group == grp].share.iloc[0]
        ax.plot([g - 0.47, g + 0.47], [share] * 2, color=INK, linestyle="--", linewidth=1.3, zorder=3)
        ax.text(g + 0.49, share, f"random\n{share:.0f}", va="center", ha="left", fontsize=10,
                color=INK_SECONDARY)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels([f"{label}\n(worst {100 * rf[rf.group == grp].share.iloc[0]:.0f} %)"
                        for grp, label in groups], fontsize=11.5)
    ax.set_xlim(-0.6, len(groups) - 0.2)
    ax.set_ylim(0, 105)
    ax.set_yticks(range(0, 101, 20))
    ax.set_ylabel("True worst performers found (%)")
    ax.grid(axis="x", visible=False)
    ax.tick_params(axis="x", length=0)
    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=c, hatch=h, edgecolor=INK_SECONDARY if h else c, linewidth=0.6)
               for _, _, c, h, _ in methods]
    fig.legend(handles, [m[1] for m in methods], loc="lower center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, -0.01), fontsize=11)
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    _save(fig, "fig_worst_performers")


TYPE_LABELS = {
    "Residential - Multi-family": "Multi-family", "Residential - Apartment-block": "Apartment block",
    "Residential - Single-family": "Single-family", "Educational - schools": "Schools",
    "Educational - kindergartens": "Kindergartens", "Educational - universities": "Universities",
}


def _energy_by_certificate(df):
    """Quality-controlled records with their certificate type; building types ordered by the
    median delivered energy of their in-use certificates (highest first), with labels
    'type (n in-use / n design-phase)'."""
    q = df[is_cleaned(df)].assign(cert=lambda d: np.where(d.is_new.astype(bool), "Design-phase", "In-use"))
    order = (q[q.cert == "In-use"].groupby("building_type").ep_delivered_current.median()
             .sort_values(ascending=False).index.tolist())
    n = q.groupby(["building_type", "cert"]).size().unstack(fill_value=0)
    labels = [f"{TYPE_LABELS.get(t, t)} ({n.loc[t, 'In-use']:,} / {n.loc[t, 'Design-phase']:,})" for t in order]
    return q, order, labels


def _energy_by_certificate_axes(ax, labels):
    """Layout of the energy-by-type figure: one row per type, top row first."""
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels)
    ax.set_ylim(len(labels) - 0.45, -0.6)
    ax.set_xlim(0, ENERGY_XMAX)
    ax.set_xlabel("Delivered energy intensity (kWh/m$^2$/yr)")
    ax.set_ylabel("Building type (n in-use / n design-phase)")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    from matplotlib.patches import Patch
    handles = [Patch(color=c, label=k) for k, c in CERT_COLORS.items()]
    handles.append(Patch(facecolor=GRAY_OTHER, hatch="///", edgecolor=SURFACE,
                         label=f"fewer than {SMALL_GROUP_N} records"))
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False)


def energy_by_type_violin(df):
    """Split violins of delivered energy by building type: in-use certificates above the line,
    design-phase certificates below. Each half is a kernel density scaled to its own peak (so
    the width shows the shape, not the number of records), cut at the observed range; solid
    line = median, dashed = quartiles. Values above ENERGY_XMAX are used for the density but not
    drawn. Groups below SMALL_GROUP_N records are hatched and lighter."""
    from scipy.stats import gaussian_kde

    q, order, labels = _energy_by_certificate(df)
    half = 0.44
    fig, ax = plt.subplots(figsize=(10, 9.5))
    for i, t in enumerate(order):
        for cert, sign in (("In-use", -1), ("Design-phase", 1)):
            v = q.loc[(q.building_type == t) & (q.cert == cert), "ep_delivered_current"].values
            if len(v) < 3:
                continue
            small = len(v) < SMALL_GROUP_N
            kde = gaussian_kde(v)
            grid = np.linspace(v.min(), min(v.max(), ENERGY_XMAX), 400)
            dens = kde(grid)
            dens = half * dens / dens.max()
            ax.fill_between(grid, i, i + sign * dens, color=CERT_COLORS[cert], alpha=0.45 if small else 0.9,
                            hatch="///" if small else None, edgecolor=SURFACE, linewidth=0.6)
            for p, style, lw in ((50, "-", 2), (25, "--", 1.1), (75, "--", 1.1)):
                x = np.percentile(v, p)
                if x <= ENERGY_XMAX:
                    ax.plot([x, x], [i, i + sign * np.interp(x, grid, dens)], color=INK, linestyle=style,
                            linewidth=lw)
        ax.axhline(i, color=SURFACE, linewidth=1.2)
    _energy_by_certificate_axes(ax, labels)
    fig.tight_layout()
    _save(fig, "fig_energy_by_type_violin")


CLASS_ORDER = ["AA", "A", "B", "C", "D", "E", "F", "G"]
# Diverging blue (good) <-> red (poor) ramp: adjacent classes
# >= 14 deltaE (OKLab x100) under protan/deutan/tritan simulation.
CLASS_COLORS = dict(zip(CLASS_ORDER, ["#002c5e", "#2d578d", "#5884bd", "#86b4f0",
                                      "#f4928a", "#c0635d", "#8d3533", "#5c010a"]))
ERA_ORDER = ["Pre-1950"] + [f"{d}s" for d in range(1950, 2030, 10)]


def era_bucket(df):
    """Construction era of each record: the decade of year_built;
    for design-phase certificates without year_built, the decade of the issue date; decades
    after the 2020s are data-entry errors and, like missing ones, become NaN."""
    decade = df["decade"].copy()
    issued = pd.to_datetime(df["epc_date_issue"], errors="coerce")
    fill = decade.isna() & df["is_new"].astype(bool) & issued.notna()
    decade[fill] = (issued[fill].dt.year // 10) * 10
    era = decade.map(lambda d: np.nan if pd.isna(d) or d > 2029 else ("Pre-1950" if d < 1950 else f"{int(d)}s"))
    return era


def era_by_class_figure(df):
    """Number of quality-controlled records per construction era, stacked by current EPC class
    (bar height = records of the era). Records without era or class are left out."""
    q = df[is_cleaned(df)].assign(era=era_bucket)
    q = q[q.era.notna() & q.class_current.notna()]
    counts = (pd.crosstab(q.era, q.class_current).reindex(index=ERA_ORDER, columns=CLASS_ORDER)
              .fillna(0).astype(int))
    counts = counts.loc[:, counts.sum() > 0]       # classes that never occur stay out of the legend
    totals = counts.sum(axis=1)
    fig, ax = plt.subplots(figsize=(11, 6))
    bottom = np.zeros(len(counts))
    x = np.arange(len(counts))
    for cls in counts.columns:
        ax.bar(x, counts[cls].values, bottom=bottom, width=0.65, color=CLASS_COLORS[cls], label=cls,
               edgecolor=SURFACE, linewidth=1)
        bottom += counts[cls].values
    for xi, n in zip(x, totals.values):
        ax.text(xi, n + totals.max() * 0.015, f"{n:,}", ha="center", va="bottom", fontsize=11,
                color=INK)
    ax.set_xticks(x)
    ax.set_xticklabels(counts.index, rotation=35, ha="right")
    ax.set_ylabel("Number of records")
    ax.set_ylim(0, totals.max() * 1.1)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.grid(axis="x", visible=False)
    ax.tick_params(axis="x", length=0)
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labels[::-1], title="EPC class", loc="center left", bbox_to_anchor=(1.01, 0.5),
              frameon=False)
    fig.tight_layout()
    _save(fig, "fig_era_by_class")


def pred_vs_actual_figure(target="delivered", lo=10, hi=2000):
    """Predicted against actual energy intensity (log axes, hexagon density) for in-use
    certificates (top row) and design-phase certificates (bottom row), Deployable (left) and
    EPC-based (right). Points: out-of-fold predictions of the first seed (each record once);
    R2 and MdAPE above each panel: mean over the five seeds. Values outside [lo, hi] are
    drawn at the edge. Black line: perfect prediction."""
    from matplotlib.colors import LogNorm

    cmap = LinearSegmentedColormap.from_list("density", ["#dce9fa", "#86b6ef", "#2a78d6", "#0d366b"])
    rows = [("In-use certificates", lambda d: ~d.is_new.astype(bool)),
            ("Design-phase certificates", lambda d: d.is_new.astype(bool))]
    ticks = [10, 30, 100, 300, 1000]
    fig, axes = plt.subplots(2, 2, figsize=(12, 12.5), sharex=True, sharey=True)
    for j, fs in enumerate(["Deployable", "EPC_based"]):
        runs = _runs(target, fs)
        for i, (row_title, rule) in enumerate(rows):
            ax = axes[i, j]
            d = runs[0][rule(runs[0])]
            hb = ax.hexbin(d.actual.clip(lo, hi), d.pred.clip(lo, hi), xscale="log", yscale="log", gridsize=40,
                           cmap=cmap, mincnt=1, norm=LogNorm(1, 300), linewidths=0.2,
                           extent=(np.log10(lo), np.log10(hi), np.log10(lo), np.log10(hi)))
            ax.plot([lo, hi], [lo, hi], color=INK, linewidth=1.3)
            r2 = np.mean([_r2(r[rule(r)]) for r in runs])
            mdape = np.mean([_mdape(r[rule(r)]) for r in runs])
            ax.set_title(f"{row_title}, {FEATURE_SET_TITLES[fs]}\n"
                         f"n = {len(d):,}   $R^2$ = {r2:.2f}   MdAPE = {mdape:.0f}%",
                         loc="left", fontsize=13, color=INK)
            ax.set_xlim(lo, hi)
            ax.set_ylim(lo, hi)
            ax.set_aspect("equal")
            ax.set_xticks(ticks)
            ax.set_xticklabels(ticks)
            ax.set_yticks(ticks)
            ax.set_yticklabels(ticks)
            ax.minorticks_off()
    unit = "kWh/m$^2$/yr"
    what = TARGET_TITLES[target].lower()
    cbar = fig.colorbar(hb, ax=axes, shrink=0.45, pad=0.03, label="Records per hexagon")
    # one shared label per axis, centred on the panels (not on panels + colour bar)
    left, right = axes[0, 0].get_position().x0, axes[0, 1].get_position().x1
    bottom, top = axes[1, 0].get_position().y0, axes[0, 0].get_position().y1
    fig.text((left + right) / 2, bottom - 0.05, f"Certified {what} ({unit})", ha="center", va="top", fontsize=13)
    fig.text(left - 0.07, (bottom + top) / 2, f"Predicted {what} ({unit})", ha="right", va="center",
             rotation=90, fontsize=13)
    _save(fig, f"fig_pred_vs_actual_{target}")


def make_figures():
    """Write every figure to Output/national/figures/ (needs the results of steps 02-05)."""
    apply_style()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    df = pd.read_excel(REGISTER_CLIMATE, sheet_name="all_records")
    climate_map(df)
    era_by_class_figure(df)
    energy_by_type_violin(df)
    pred_vs_actual_figure("delivered")
    pred_vs_actual_figure("primary")
    r2_map(df)
    worst_performers_figure()
    importance_figure()
    mdape_share_scatter()
