"""Reservations: timeline, booking, active-rental cards with overdue detection."""
from datetime import datetime, timedelta

import streamlit as st
from config.i18n import t, month_name
from config.roles import can
from config.settings import CURRENCY_SYMBOL, DEFAULT_LANG
from ui.components import format_eur, fmt_date
from ui.timeline import render_timeline
from ui.booking import open_add_reservation_dialog, render_last_invoice
from ui.pdf import build_timeline_pdf
from services import audit_service
from services.scheduling_service import return_state, available_vehicles
from data.repositories import vehicles as vrepo
from data.repositories import rentals as rrepo
from data.repositories import app_settings as app_cfg


# ── timeline export range helpers ───────────────────────────────────────────
def _add_months(year: int, month: int, n: int) -> tuple[int, int]:
    idx = year * 12 + (month - 1) + n
    return idx // 12, idx % 12 + 1


def _ml(year: int, month: int) -> str:
    """(year, month) -> 'June 2026' (localised month name)."""
    return f'{month_name(month)} {year}'


def _active_months(active: list[dict]) -> list[tuple[int, int]]:
    """Distinct (year, month) pairs any active rental touches, ascending."""
    months = set()
    for r in active:
        try:
            s = datetime.fromisoformat(r["start_dt"])
            e = datetime.fromisoformat(r["end_dt"])
        except Exception:
            continue
        y, m = s.year, s.month
        while (y, m) <= (e.year, e.month):
            months.add((y, m))
            y, m = _add_months(y, m, 1)
    return sorted(months)


def _timeline_export_body(user, fleet, active):
    """Popup: pick an export range, then download the occupancy-timeline PDF —
    this week / this month / a two-month range / every active month on its own
    page. The range forces the PDF's time axis (see ui.pdf.build_timeline_pdf)."""
    now = datetime.now()
    business = app_cfg.get_business_name()
    logo = app_cfg.get_logo() or ""
    lang = st.session_state.get("lang", DEFAULT_LANG)

    mode = st.radio(
        t("tl_export_range"), ["week", "month", "two", "all"],
        format_func=lambda m: {"week": t("tl_range_week"), "month": t("tl_range_month"),
                               "two": t("tl_range_two"), "all": t("tl_range_all")}[m],
        key="tl_export_mode")

    fname = "fleet_timeline"
    if mode == "week":
        ws = datetime(now.year, now.month, now.day) - timedelta(days=now.weekday())
        windows = [(ws, ws + timedelta(days=7), t("tl_range_week"))]
        fname = "timeline_week"
    elif mode == "month":
        ws = datetime(now.year, now.month, 1)
        we = datetime(*_add_months(now.year, now.month, 1), 1)
        windows = [(ws, we, _ml(now.year, now.month))]
        fname = "timeline_month"
    elif mode == "two":
        opts = _active_months(active) or [(now.year, now.month)]
        sel = st.selectbox(t("tl_pick_start_month"), opts,
                           format_func=lambda ym: _ml(*ym), key="tl_two_start")
        ws = datetime(sel[0], sel[1], 1)
        we = datetime(*_add_months(sel[0], sel[1], 2), 1)
        nxt = _add_months(sel[0], sel[1], 1)
        windows = [(ws, we, f'{_ml(*sel)} – {_ml(*nxt)}')]
        fname = "timeline_2months"
    else:  # all active months, each on its own page
        opts = _active_months(active) or [(now.year, now.month)]
        windows = [(datetime(y, m, 1), datetime(*_add_months(y, m, 1), 1), _ml(y, m))
                   for (y, m) in opts]
        fname = "timeline_all_months"

    pdf_bytes = build_timeline_pdf(fleet, active, business_name=business, lang=lang,
                                   logo=logo, now=now, windows=windows)
    st.download_button(f':material/picture_as_pdf: {t("download_pdf")}', data=pdf_bytes,
                       file_name=f"{fname}.pdf", mime="application/pdf",
                       use_container_width=True, key="tl_export_dl")


def _edit_reservation_body(user, r):
    """Edit an active rental in place: change the negotiated daily rate and/or
    swap the car for any vehicle free for this rental's window. Lives in the
    'Edit Reservation' expander, above the (alert-styled) Cancel button."""
    deal_id = r["deal_id"]
    try:
        start = datetime.fromisoformat(r["start_dt"])
        end = datetime.fromisoformat(r["end_dt"])
    except Exception:
        start = end = None

    # Swap targets = the current car (kept) + every car free for this window.
    # available_vehicles() excludes the current car (it overlaps its own rental)
    # and any archived / garaged / in-maintenance car, so we prepend the current.
    avail = available_vehicles(start, end) if start and end else []
    meta = {r["vehicle_id"]: {"vehicle_id": r["vehicle_id"], "make_model": r["make_model"],
                              "license_plate": r.get("license_plate"),
                              "base_daily_rate": r["daily_rate"]}}
    options = [r["vehicle_id"]]
    for v in avail:
        if v["vehicle_id"] != r["vehicle_id"]:
            meta[v["vehicle_id"]] = v
            options.append(v["vehicle_id"])

    def _label(vid):
        v = meta.get(vid, {})
        lbl = f'{vid} · {v.get("make_model", "")}'
        if v.get("license_plate"):
            lbl += f' · {v["license_plate"]}'
        if vid == r["vehicle_id"]:
            lbl += f' · ({t("keep_current_car")})'
        return lbl

    with st.form(f'edit_form_{deal_id}'):
        new_rate_eur = st.number_input(
            f'{t("negotiated_rate")} ({CURRENCY_SYMBOL})', min_value=0,
            value=int(round((r["daily_rate"] or 0) / 100)), step=5,
            key=f'edit_rate_{deal_id}')
        new_vid = st.selectbox(t("change_car"), options, format_func=_label,
                               key=f'edit_car_{deal_id}')
        if st.form_submit_button(f':material/check: {t("apply_btn")}', type="primary"):
            changed, detail = False, []
            if new_vid != r["vehicle_id"]:
                if not rrepo.change_rental_vehicle(deal_id, new_vid):
                    st.error(t("not_available_window"))
                    return
                changed = True
                detail.append(f'{r["vehicle_id"]}→{new_vid}')
            new_rate_cents = int(new_rate_eur) * 100
            if new_rate_cents != (r["daily_rate"] or 0):
                rrepo.update_rental_rate(deal_id, new_rate_cents)
                changed = True
                detail.append(f'rate={format_eur(new_rate_cents)}')
            if changed:
                audit_service.record(user, "edit_rental", "rental", deal_id,
                                     " · ".join(detail))
                st.success(t("rental_updated"))
                st.rerun()


def render_reservations(user):
    st.title(f":material/list: {t('reservations_title')}")
    st.caption(t("reservations_help"))

    fleet  = vrepo.list_vehicles()
    active = rrepo.list_active_rentals_with_vehicle()

    # Only ONE st.dialog may open per script run, so a single dispatcher decides
    # which to open: a pending invoice (after a save or a Print-Invoice click) wins,
    # then a queued "+ Add reservation" / "Download Timeline" request. The action
    # buttons below only SET a flag + rerun (never open a dialog inline), so a
    # pending invoice and an action click can never request two dialogs at once.
    if st.session_state.get("res_last_deal"):
        render_last_invoice("res")
    elif st.session_state.pop("res_open_add", False):
        open_add_reservation_dialog(user, "res")
    elif st.session_state.pop("res_open_tl", False):
        st.dialog(t("download_timeline"), width="large")(
            _timeline_export_body)(user, fleet, active)

    # ── top action bar: + Add reservation | Download Timeline (range modal) ──
    # "+ Add reservation" opens the quick-registration panel (moved off the page
    # into a modal); "Download Timeline" opens a range picker before exporting.
    if can(user, "create_reservation"):
        ab1, ab2 = st.columns(2)
        if ab1.button(f':material/add: {t("add_reservation")}', type="primary",
                      use_container_width=True, key="res_add_open"):
            st.session_state["res_open_add"] = True
            st.rerun()
        if ab2.button(f':material/picture_as_pdf: {t("download_timeline")}',
                      use_container_width=True, key="res_tl_open"):
            st.session_state["res_open_tl"] = True
            st.rerun()

    st.divider()

    # ── active rental cards ────────────────────────────────────────────────
    st.subheader(f":material/folder_open: {t('active_reservations')} ({len(active)})")
    if not active:
        st.info(t("no_active_reservations"))

    # Search across client, car make/model, colour, plate, phone and deal id.
    if active:
        query = st.text_input(t("search_active"), key="res_active_search",
                              label_visibility="collapsed", placeholder=t("search_active"))
        if query.strip():
            q = query.strip().lower()
            active = [r for r in active if q in " ".join(str(r.get(k) or "") for k in (
                "client_name", "make_model", "color", "license_plate", "phone", "deal_id"
            )).lower()]
            if not active:
                st.caption(t("no_search_results"))

    for r in active:
        state, hrs = return_state(r["end_dt"])
        is_overdue = state == "overdue"
        is_soon = state == "due_soon"
        # Overdue = alert red; due-soon + active stay greyscale (darker = nearer due).
        border_color = "#DC2626" if is_overdue else ("#3F3F46" if is_soon else "#6B7280")

        with st.container(border=True):
            # coloured header stripe via markdown
            if is_overdue:
                badge = (f'<span style="background:#DC2626;color:#fff;padding:2px 8px;'
                         f'border-radius:6px;font-size:12px;font-weight:700">'
                         f'<span class="msym" style="font-size:13px;vertical-align:-2px">warning</span> {t("overdue_badge")} · {t("overdue_detail").format(h=hrs)}</span>')
            elif is_soon:
                badge = (f'<span style="background:#3F3F46;color:#fff;padding:2px 8px;'
                         f'border-radius:6px;font-size:12px;font-weight:700">'
                         f'<span class="msym" style="font-size:13px;vertical-align:-2px">schedule</span> {t("due_soon_badge")} · {t("due_soon_detail").format(h=hrs)}</span>')
            else:
                badge = ""
            # Main title = client name; the rental id stays as a small muted ref.
            st.markdown(
                f'<div class="active-hl" style="--hl:{border_color}">'
                f'<b style="font-size:1.05rem">{r["client_name"]}</b>  {badge}'
                f'<div style="color:var(--muted);font-size:12px">{r["deal_id"]}</div>'
                f'</div>', unsafe_allow_html=True
            )

            car = r["make_model"]
            if r.get("color"):
                car += f' · {r["color"]}'
            ca, cb, cc = st.columns([2.4, 2, 3])
            ca.markdown(f':material/call: {r["phone"]}  \n:material/badge: {r.get("id_passport","—")}')
            cb.markdown(
                f':material/directions_car: **{car}**  \n'
                f':material/pin: {r.get("license_plate") or "—"}'
            )

            s = fmt_date(r["start_dt"], with_time=True)
            e = fmt_date(r["end_dt"], with_time=True)
            cc.markdown(f'**{t("col_period")}:** {s} → {e}')
            cc.caption(
                f'{t("col_rate")}: {format_eur(r["daily_rate"])}/{t("per_day")} · '
                f'{t("col_days")}: {r["rental_days"]} · '
                f'{t("col_total")}: {format_eur(r["total_amount"])} · '
                f'{t("col_deposit")}: {format_eur(r["deposit"])}'
            )

            # Print Invoice — opens the print-ready invoice popup (language switch
            # inside). Stashes the deal id where render_last_invoice("res") picks
            # it up on the next run (one st.dialog at a time, so no nesting).
            pcol = st.columns([1.6, 3.4])[0]
            if pcol.button(f':material/receipt_long: {t("print_invoice")}',
                           key=f'resprint_{r["deal_id"]}', use_container_width=True):
                st.session_state["res_last_deal"] = r["deal_id"]
                st.rerun()

            # ── Edit Reservation (change rate / swap car) — above the Cancel btn ──
            if can(user, "create_reservation"):
                with st.expander(f':material/edit: {t("edit_reservation")}'):
                    _edit_reservation_body(user, r)

            if can(user, "cancel_reservation"):
                # Return / settlement workflow
                with st.expander(f':material/build: {t("manage_rental")}'):
                    with st.form(f'return_form_{r["deal_id"]}'):
                        rc1, rc2 = st.columns(2)
                        late_eur = rc1.number_input(
                            f'{t("late_fee")} ({CURRENCY_SYMBOL})', min_value=0,
                            value=0, step=5, key=f'late_{r["deal_id"]}')
                        dmg_eur = rc2.number_input(
                            f'{t("damage_charge")} ({CURRENCY_SYMBOL})', min_value=0,
                            value=0, step=10, key=f'dmg_{r["deal_id"]}')
                        notes = st.text_area(t("return_notes"), key=f'rn_{r["deal_id"]}')
                        signed = st.checkbox(t("contract_signed"), value=True,
                                             key=f'cs_{r["deal_id"]}')
                        if st.form_submit_button(f':material/check_circle: {t("return_btn")}', type="primary"):
                            rrepo.settle_and_close(
                                r["deal_id"], r["vehicle_id"],
                                int(late_eur) * 100, int(dmg_eur) * 100,
                                notes, signed)
                            audit_service.record(
                                user, "return_rental", "rental", r["deal_id"],
                                f'late={int(late_eur)}€ damage={int(dmg_eur)}€')
                            st.success(t("return_done"))
                            st.rerun()

                # Cancel = destructive/alert action — styled red via the
                # `st-key-cnc_` prefix in ui/theme.py — pinned at the card foot.
                _, cancel_col = st.columns([2, 1])
                if cancel_col.button(f':material/block: {t("cancel_btn")}',
                                     key=f'cnc_{r["deal_id"]}', use_container_width=True):
                    rrepo.cancel_rental(r["deal_id"])
                    audit_service.record(user, "cancel_rental", "rental", r["deal_id"],
                                         r["vehicle_id"])
                    st.success(t("cancel_done"))
                    st.rerun()

    st.divider()

    # ── timeline (its own toolbar: Day/Week/Month/Year · ‹range› · Show-done ·
    #    search). It gets ALL rentals so "Show done" can reveal closed ones; its
    #    filtering is independent of the active-card search above. (Quick
    #    registration now lives in the "+ Add reservation" modal up top.) ────────
    render_timeline(fleet, rrepo.list_all_rentals_with_vehicle())
