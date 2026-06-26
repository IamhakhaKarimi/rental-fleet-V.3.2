"""
Finance page — comprehensive income / cost / profit evaluation (admin+ only).

Five tabs:
  • Overview  — headline KPIs (revenue, cost, net, margin) + revenue & cost mix
  • Monthly   — income vs cost vs net, per calendar month
  • Yearly    — income vs cost vs net, per year
  • By Vehicle— per-car profitability (income − cost = net)
  • Costs      — record operating costs and review recent entries

Income is drawn from the `charges` ledger, costs from `vehicle_costs`. Everything
is computed in cents by finance_service and only formatted to euros at display.
"""
import csv
import io
from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

from config.i18n import t, month_name
from config.roles import can
from config.settings import APP_NAME
from ui.components import format_eur, kpi_tile
from ui.pdf import build_report_pdf
from services import finance_service as fin
from services import audit_service
from services import licensing_service as lic
from data.repositories import vehicle_costs as costs_repo
from data.repositories import vehicles as vrepo
from data.repositories import app_settings as cfg
from data.repositories import admin_ops


def _alert_title(icon_name: str, text: str):
    """Section heading rendered in the alert/danger red so costs stand out and are
    easier to focus on. Uses the .msym inline Material Symbols glyph (defined in
    ui/theme.py) because the `:material/x:` directive isn't processed inside raw
    HTML; the colour is the theme's single accent red (--danger)."""
    st.markdown(
        f'<h3 style="color:var(--danger);font-family:var(--font-display);'
        f'font-weight:600;letter-spacing:-.01em;display:flex;align-items:center;'
        f'gap:8px;margin:6px 0 2px;">'
        f'<span class="msym" style="font-size:1.2rem;">{icon_name}</span>{text}</h3>',
        unsafe_allow_html=True,
    )


def _section_title(icon_name: str, text: str):
    """Like _alert_title but in the NORMAL ink colour and with comfortable vertical
    margin (so the heading never collides with the divider / content above it)."""
    st.markdown(
        f'<h3 style="font-family:var(--font-display);font-weight:600;'
        f'letter-spacing:-.01em;display:flex;align-items:center;gap:8px;'
        f'margin:22px 0 10px;">'
        f'<span class="msym" style="font-size:1.2rem;">{icon_name}</span>{text}</h3>',
        unsafe_allow_html=True,
    )


@st.cache_data(show_spinner=False)
def _report_pdf_bytes(title: str, headers: tuple, rows: tuple,
                      business_name: str, logo: str,
                      meta: tuple = (), total_row: tuple = None) -> bytes:
    """Cached PDF build — keyed on the (immutable) table contents so the bytes are
    only regenerated when the underlying numbers change, not on every rerun.
    `meta` is a tuple of (label, value) pairs; `total_row` a tuple of cells."""
    return build_report_pdf(title, list(headers), [list(r) for r in rows],
                            business_name=business_name, logo=logo,
                            meta=[list(m) for m in meta] if meta else None,
                            total_row=list(total_row) if total_row else None)


def _report_meta(period: str = "") -> list[tuple]:
    """Standard metadata pairs shown on every finance report: the business name,
    the generation date (day-granular, so the cached bytes stay stable within a
    day), and — when given — the period range the report covers."""
    meta = [
        (t("report_business"), cfg.get_business_name() or APP_NAME),
        (t("report_generated"), date.today().isoformat()),
    ]
    if period:
        meta.append((t("report_period"), period))
    return meta


def _report_download(table: list[dict], filename: str, title: str, key: str,
                     *, total_row: dict = None, period: str = ""):
    """Render CSV + PDF download buttons for a finance report `table` (a list of
    already-formatted display dicts). Both exports carry a metadata block
    (business · generated · period) and — when `total_row` (a dict keyed by the
    same display columns) is given — a closing TOTAL line. Available to every
    Finance viewer (admin+)."""
    if not table:
        return
    df = pd.DataFrame(table)
    headers = tuple(str(c) for c in df.columns)
    rows = tuple(tuple(str(v) for v in row) for row in df.itertuples(index=False, name=None))
    total_cells = (tuple(str(total_row.get(c, "")) for c in df.columns)
                   if total_row else None)
    meta = tuple((str(k), str(v)) for k, v in _report_meta(period))

    buf = io.StringIO()
    writer = csv.writer(buf)
    for label, value in meta:
        writer.writerow([label, value])
    writer.writerow([])
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    if total_cells:
        writer.writerow(total_cells)
    csv_bytes = buf.getvalue().encode("utf-8-sig")

    d1, d2 = st.columns(2)
    d1.download_button(
        f':material/download: {t("download_csv")}',
        data=csv_bytes,
        file_name=f"{filename}.csv", mime="text/csv",
        use_container_width=True, key=f"csv_{key}")
    d2.download_button(
        f':material/picture_as_pdf: {t("download_pdf")}',
        data=_report_pdf_bytes(title, headers, rows, cfg.get_business_name(),
                               cfg.get_logo() or "", meta, total_cells),
        file_name=f"{filename}.pdf", mime="application/pdf",
        use_container_width=True, key=f"pdf_{key}")


def _eur_df(rows: list[dict], cols: list[str]) -> pd.DataFrame:
    """Convert selected cent columns to euros for charting."""
    df = pd.DataFrame(rows)
    for c in cols:
        if c in df.columns:
            df[c] = df[c] / 100.0
    return df


def render_finance(user):
    st.title(f":material/payments: {t('finance_title')}")
    st.caption(t("finance_help"))

    if not can(user, "view_finance"):
        st.error(t("access_denied"))
        return

    pnl = fin.pnl_summary()
    have_costs = costs_repo.cost_total() > 0
    if pnl["income"] == 0 and not have_costs:
        st.info(t("no_finance_data"))
        # Still allow cost entry so the first numbers can be captured.
        _costs_tab(user)
        return

    # ── headline KPIs ───────────────────────────────────────────────────────
    c1, c2, c3, c4 = st.columns(4)
    with c1: kpi_tile("total_revenue", format_eur(pnl["income"]), accent=True)
    with c2: kpi_tile("total_cost",    format_eur(pnl["cost"]))
    with c3: kpi_tile("net_profit",    format_eur(pnl["net"]), accent=pnl["net"] >= 0)
    with c4: kpi_tile("profit_margin", f'{pnl["margin"]:.0f}%')

    # Downloadable P&L summary (the headline numbers as a CSV/PDF report).
    summary = [
        {t("report_metric"): t("total_revenue"), t("invoice_amount"): format_eur(pnl["income"])},
        {t("report_metric"): t("total_cost"),    t("invoice_amount"): format_eur(pnl["cost"])},
        {t("report_metric"): t("net_profit"),    t("invoice_amount"): format_eur(pnl["net"])},
        {t("report_metric"): t("profit_margin"), t("invoice_amount"): f'{pnl["margin"]:.0f}%'},
    ]
    _report_download(summary, "finance_summary", t("finance_title"), "summary")

    st.divider()

    tabs = st.tabs([
        f":material/insights: {t('fin_tab_overview')}",
        f":material/calendar_month: {t('fin_tab_monthly')}",
        f":material/calendar_month: {t('fin_tab_yearly')}",
        f":material/directions_car: {t('fin_tab_vehicle')}",
        f":material/group: {t('fin_tab_customer')}",
        f":material/receipt_long: {t('fin_tab_costs')}",
    ])

    with tabs[0]:
        _overview_tab()
    with tabs[1]:
        _period_tab(fin.pnl_by_month(), t("monthly_eval"), "monthly")
    with tabs[2]:
        _period_tab(fin.pnl_by_year(), t("yearly_eval"), "yearly")
    with tabs[3]:
        _by_vehicle_tab()
    with tabs[4]:
        _by_customer_tab()
    with tabs[5]:
        _costs_tab(user)

    # ── Reset the finance statistics (super-admin only, RESET-confirmed) ──────
    if can(user, "edit_business_settings"):
        st.divider()
        with st.expander(f':material/warning: {t("reset_finance_btn")}'):
            st.caption(t("reset_finance_help"))
            cf = st.text_input(t("reset_confirm_label"), key="fin_reset_confirm")
            if st.button(t("reset_finance_btn"), key="fin_reset_btn", type="primary",
                         disabled=cf.strip().upper() != "RESET"):
                counts = admin_ops.reset_finance()
                audit_service.record(user, "reset_finance", "finance", "finance", str(counts))
                st.success(t("reset_done"))
                st.rerun()


# ── tab: overview ────────────────────────────────────────────────────────────
def _overview_tab():
    s = fin.revenue_summary()
    c1, c2, c3 = st.columns(3)
    with c1: kpi_tile("rental_revenue",  format_eur(s["rental"]))
    with c2: kpi_tile("penalty_revenue", format_eur(s["penalty"]))
    with c3: kpi_tile("damage_revenue",  format_eur(s["damage"]))

    st.divider()
    st.subheader(t("cost_breakdown"))
    by_type = fin.cost_by_type()
    if not by_type:
        st.info(t("no_costs"))
        return
    rows = [{
        t("cost_type"): t(f'cost_{r["type"]}'),
        t("col_cost"):  format_eur(r["amount"]),
    } for r in by_type]
    totals = {t("cost_type"): t("report_total"),
              t("col_cost"): format_eur(sum(r["amount"] for r in by_type))}
    st.dataframe(pd.DataFrame(rows + [totals]), use_container_width=True, hide_index=True)
    _report_download(rows, "cost_breakdown", t("cost_breakdown"), "overview",
                     total_row=totals)


# ── tabs: monthly / yearly ───────────────────────────────────────────────────
def _period_tab(rows: list[dict], heading: str, slug: str):
    st.subheader(heading)
    if not rows:
        st.info(t("no_finance_data"))
        return

    chart = _eur_df(rows, ["income", "cost"]).rename(columns={
        "period": t("col_period"),
        "income": t("col_income"),
        "cost":   t("col_cost"),
    }).set_index(t("col_period"))
    st.bar_chart(chart[[t("col_income"), t("col_cost")]], stack=False)

    table = [{
        t("col_period"): r["period"],
        t("col_income"): format_eur(r["income"]),
        t("col_cost"):   format_eur(r["cost"]),
        t("col_net"):    format_eur(r["net"]),
    } for r in rows]
    tot_income = sum(r["income"] for r in rows)
    tot_cost = sum(r["cost"] for r in rows)
    tot_net = sum(r["net"] for r in rows)
    totals = {
        t("col_period"): t("report_total"),
        t("col_income"): format_eur(tot_income),
        t("col_cost"):   format_eur(tot_cost),
        t("col_net"):    format_eur(tot_net),
    }
    period_range = f'{rows[0]["period"]} → {rows[-1]["period"]}'
    st.dataframe(pd.DataFrame(table + [totals]), use_container_width=True, hide_index=True)
    _report_download(table, slug, heading, slug, total_row=totals, period=period_range)
    _totals_row(tot_income, tot_cost, tot_net)

    # Monthly tab: drill into any single month to see its revenue & cost detail.
    if slug == "monthly":
        _month_detail(rows)


def _month_label(ym: str) -> str:
    """'2026-06' -> 'June 2026' (localised month name) for the month dropdown."""
    try:
        y, m = ym.split("-")
        return f'{month_name(int(m))} {y}'
    except Exception:
        return ym


def _month_detail(rows: list[dict]):
    """Pick any month (by name) and see that month's total revenue, cost and net —
    broken down by charge type and cost type. Lets staff review months other than
    the latest from a month-name drop-down."""
    st.divider()
    _section_title("calendar_month", t("month_detail"))
    months = [r["period"] for r in rows]
    sel = st.selectbox(t("select_month"), list(reversed(months)),
                       format_func=_month_label, key="fin_month_sel")
    if not sel:
        return
    b = fin.month_breakdown(sel)
    m1, m2, m3 = st.columns(3)
    with m1: kpi_tile("col_income", format_eur(b["income"]), accent=True)
    with m2: kpi_tile("col_cost",   format_eur(b["cost"]))
    with m3: kpi_tile("col_net",    format_eur(b["net"]), accent=b["net"] >= 0)

    cL, cR = st.columns(2)
    with cL:
        st.caption(f'**{t("col_income")}**')
        inc = [{t("col_type"): t(f'charge_{r["type"]}'),
                t("col_income"): format_eur(r["amount"])} for r in b["income_by_type"]]
        if inc:
            st.dataframe(pd.DataFrame(inc), use_container_width=True, hide_index=True)
        else:
            st.caption(t("no_finance_data"))
    with cR:
        st.caption(f'**{t("col_cost")}**')
        cst = [{t("col_type"): t(f'cost_{r["type"]}'),
                t("col_cost"): format_eur(r["amount"])} for r in b["cost_by_type"]]
        if cst:
            st.dataframe(pd.DataFrame(cst), use_container_width=True, hide_index=True)
        else:
            st.caption(t("no_costs"))

    detail = [
        {t("report_metric"): t("col_income"),  t("invoice_amount"): format_eur(b["income"])},
        {t("report_metric"): t("col_cost"),    t("invoice_amount"): format_eur(b["cost"])},
        {t("report_metric"): t("net_profit"),  t("invoice_amount"): format_eur(b["net"])},
    ]
    _report_download(detail, f"month_{sel}", f'{t("month_detail")} · {sel}',
                     f"month_{sel}", period=sel)


# ── tab: by vehicle ──────────────────────────────────────────────────────────
def _by_vehicle_tab():
    st.subheader(t("by_vehicle_profit"))
    rows = fin.profit_by_vehicle()
    if not rows:
        st.info(t("no_finance_data"))
        return

    # Donut chart: each car's SHARE of total revenue (like the "My Pocket" ring) —
    # a coloured ring with a legend, biggest earner first. Built with Altair (ships
    # with Streamlit, so no extra dependency).
    veh_inc = [r for r in sorted(rows, key=lambda r: r["income"], reverse=True)
               if r["income"] > 0]
    if veh_inc:
        total_inc = sum(r["income"] for r in veh_inc) or 1
        donut_df = pd.DataFrame([{
            "label": f'{r["vehicle_id"]} · {r["make_model"]}',
            "income": r["income"] / 100.0,
            "pct": round(r["income"] / total_inc * 100, 1),
        } for r in veh_inc])
        dark = st.session_state.get("dark_mode", False)
        txt = "#E8E6E3" if dark else "#211C17"
        donut = (
            alt.Chart(donut_df)
            .mark_arc(innerRadius=70, cornerRadius=4, stroke="#ffffff", strokeWidth=2)
            .encode(
                theta=alt.Theta("income:Q", stack=True),
                color=alt.Color("label:N", legend=alt.Legend(title=t("col_model"))),
                tooltip=[
                    alt.Tooltip("label:N", title=t("col_model")),
                    alt.Tooltip("income:Q", title=t("col_income"), format=",.2f"),
                    alt.Tooltip("pct:Q", title="%", format=".1f"),
                ],
            )
            .properties(height=320)
            .configure_view(strokeWidth=0)
            .configure_legend(labelColor=txt, titleColor=txt)
        )
        st.altair_chart(donut, use_container_width=True)

    # Enrich with plate + year (incl. archived cars that still carry history).
    meta = {v["vehicle_id"]: v for v in vrepo.list_vehicles(include_deleted=True)}
    table = [{
        t("col_id"):     r["vehicle_id"],
        t("col_model"):  r["make_model"],
        t("col_plate"):  (meta.get(r["vehicle_id"]) or {}).get("license_plate") or "—",
        t("col_year"):   (meta.get(r["vehicle_id"]) or {}).get("year") or "—",
        t("col_income"): format_eur(r["income"]),
        t("col_cost"):   format_eur(r["cost"]),
        t("col_net"):    format_eur(r["net"]),
    } for r in rows]
    tot_income = sum(r["income"] for r in rows)
    tot_cost = sum(r["cost"] for r in rows)
    tot_net = sum(r["net"] for r in rows)
    totals = {
        t("col_id"):     t("report_total"),
        t("col_model"):  "",
        t("col_plate"):  "",
        t("col_year"):   "",
        t("col_income"): format_eur(tot_income),
        t("col_cost"):   format_eur(tot_cost),
        t("col_net"):    format_eur(tot_net),
    }
    st.dataframe(pd.DataFrame(table + [totals]), use_container_width=True, hide_index=True)
    _report_download(table, "by_vehicle", t("by_vehicle_profit"), "byvehicle",
                     total_row=totals)
    _totals_row(tot_income, tot_cost, tot_net)


# ── tab: by customer ─────────────────────────────────────────────────────────
def _by_customer_tab():
    st.subheader(t("by_customer_revenue"))
    rows = fin.revenue_by_customer()
    if not rows:
        st.info(t("no_finance_data"))
        return
    # Damage and overdue (due-date) charges get their own columns so each
    # customer's penalty/damage billing is visible alongside total revenue.
    table = [{
        t("client_name"):             r["full_name"] or "—",
        t("col_phone"):               r["phone"] or "—",
        t("col_rentals"):             r["rentals"],
        t("col_income"):              format_eur(r["revenue"]),
        t("charge_damage"):           format_eur(r["damage"]),
        t("charge_overdue_penalty"):  format_eur(r["penalty"]),
    } for r in rows]
    tot_revenue = sum(r["revenue"] for r in rows)
    tot_damage = sum(r["damage"] for r in rows)
    tot_penalty = sum(r["penalty"] for r in rows)
    totals = {
        t("client_name"):             t("report_total"),
        t("col_phone"):               "",
        t("col_rentals"):             sum(r["rentals"] for r in rows),
        t("col_income"):              format_eur(tot_revenue),
        t("charge_damage"):           format_eur(tot_damage),
        t("charge_overdue_penalty"):  format_eur(tot_penalty),
    }
    st.dataframe(pd.DataFrame(table + [totals]), use_container_width=True, hide_index=True)
    _report_download(table, "by_customer", t("by_customer_revenue"), "bycustomer",
                     total_row=totals)
    st.caption(f"**{t('fin_totals')}**")
    m1, m2, m3 = st.columns(3)
    with m1: kpi_tile("total_revenue", format_eur(tot_revenue), accent=True)
    with m2: kpi_tile("damage_revenue", format_eur(tot_damage))
    with m3: kpi_tile("penalty_revenue", format_eur(tot_penalty))


def _totals_row(income: int, cost: int, net: int):
    """Shared income / cost / net summary tiles for a finance sub-tab."""
    st.caption(f"**{t('fin_totals')}**")
    m1, m2, m3 = st.columns(3)
    with m1: kpi_tile("total_revenue", format_eur(income), accent=True)
    with m2: kpi_tile("total_cost",    format_eur(cost))
    with m3: kpi_tile("net_profit",    format_eur(net), accent=net >= 0)


# Column layout shared by the recent-costs header row and every data row.
_COST_TABLE_COLS = [1.5, 2.0, 1.3, 0.9, 1.6, 1.4, 2.0, 1.4, 0.9]


def _costs_tab(user):
    # The page header "Costs" is the ALERT-coloured one; the two inner section
    # titles below render in the normal ink colour (with breathing-room margin).
    _alert_title("payments", t("fin_tab_costs"))

    _section_title("add", t("add_cost_section"))
    fleet = vrepo.list_vehicles()
    if not fleet:
        st.info(t("no_cars"))
        return
    ids = [v["vehicle_id"] for v in fleet]
    labels = {v["vehicle_id"]: f'{v["vehicle_id"]} · {v["make_model"]}' for v in fleet}

    with st.form("add_cost_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        veh = c1.selectbox(t("select_vehicle"), ids, format_func=lambda i: labels[i])
        ctype = c2.selectbox(t("cost_type"), costs_repo.COST_TYPES,
                             format_func=lambda x: t(f"cost_{x}"))
        c3, c4 = st.columns(2)
        amount = c3.number_input(f'{t("cost_amount")} (€)', min_value=0, value=0, step=10)
        cdate = c4.date_input(t("cost_date"), date.today(), max_value=lic.max_date())
        note = st.text_input(t("cost_note"))
        if st.form_submit_button(t("add_cost_btn"), type="primary"):
            if amount > 0:
                costs_repo.add_cost(veh, ctype, int(amount) * 100, cdate.isoformat(), note.strip())
                audit_service.record(user, "add_cost", "vehicle_cost", veh,
                                     f'{ctype} {format_eur(int(amount) * 100)}')
                st.success(t("cost_added"))
                st.rerun()
            else:
                st.warning(t("fields_required"))

    st.divider()
    _section_title("list", t("recent_costs"))
    recent = costs_repo.list_costs(limit=100)
    if not recent:
        st.info(t("no_costs"))
        return
    tc1, _ = st.columns(2)
    with tc1:
        kpi_tile("total_cost", format_eur(costs_repo.cost_total()))

    # Download (CSV/PDF) of the full recent-costs table, including fleet metadata.
    dl_table = [{
        t("col_id"):     c["vehicle_id"],
        t("col_model"):  c.get("make_model") or "—",
        t("col_plate"):  c.get("license_plate") or "—",
        t("col_year"):   c.get("year") or "—",
        t("col_type"):   t(f'cost_{c["type"]}'),
        t("cost_date"):  (c["period_date"] or "")[:10],
        t("cost_note"):  c.get("note") or "—",
        t("cost_amount"): format_eur(c["amount"]),
    } for c in recent]
    costs_total = {
        t("col_id"):      t("report_total"),
        t("col_model"):   "",
        t("col_plate"):   "",
        t("col_year"):    "",
        t("col_type"):    "",
        t("cost_date"):   "",
        t("cost_note"):   "",
        t("cost_amount"): format_eur(sum(c["amount"] for c in recent)),
    }
    _report_download(dl_table, "recent_costs", t("recent_costs"), "costs",
                     total_row=costs_total)

    # Tabular layout with a column-name header row + fleet metadata (plate, year);
    # the trailing column keeps the per-row delete action.
    head = st.columns(_COST_TABLE_COLS)
    for col, key in zip(head, ["col_id", "col_model", "col_plate", "col_year",
                               "col_type", "cost_date", "cost_note", "cost_amount",
                               "col_actions"]):
        col.markdown(f'<span class="utbl-head">{t(key)}</span>', unsafe_allow_html=True)
    st.divider()
    for c in recent:
        row = st.columns(_COST_TABLE_COLS)
        row[0].markdown(f'**{c["vehicle_id"]}**')
        row[1].write(c.get("make_model") or "—")
        row[2].write(c.get("license_plate") or "—")
        row[3].write(str(c.get("year") or "—"))
        row[4].write(t(f'cost_{c["type"]}'))
        row[5].write((c["period_date"] or "")[:10])
        row[6].write(c.get("note") or "—")
        row[7].markdown(format_eur(c["amount"]))
        if row[8].button(t("delete_btn"), key=f'delc_{c["cost_id"]}', use_container_width=True):
            costs_repo.delete_cost(c["cost_id"])
            audit_service.record(user, "delete_cost", "vehicle_cost", c["vehicle_id"])
            st.rerun()
