"""Invoice Ledger tab — review and correct invoice tax fields.

Bulk edits go through ``st.data_editor``; single invoices through a form. Every
edited field is locked in ``src.database.update_invoice_fields`` so a later
re-extraction (OCR) never overwrites it.
"""
from __future__ import annotations

import hashlib
from datetime import date
from typing import Optional

import pandas as pd
import streamlit as st

from app.flash import flash, show_flash
from app.views.fixed_assets import render_register_from_invoice
from src.database import (
    get_invoices,
    parse_locked_fields,
    unlock_invoice_fields,
    update_invoice_fields,
)
from src.logger import get_logger
from src.payments.fx_rates import (
    FX_CROSS_CHECK_THRESHOLD_PCT,
    get_exchange_differences,
    record_exchange_difference,
)
from src.tax.tax_codes import EXCLUDED_REASONS, TAX_TREATMENTS_IN, TAX_TREATMENTS_OUT
from src.vendor_registry import load_registry

log = get_logger(__name__)

_ALL_PERIODS = "All periods"
_NO_DATE = "No date"
_ISO_DATE_RE = r"^\d{4}-\d{2}-\d{2}$"

# Bulk-grid columns in display order, and the read-only subset of them.
_BULK_COLUMNS = [
    "filename", "counterparty", "invoice_date", "invoice_number",
    "subtotal_eur", "iva_amount", "total_eur", "currency",
    "tax_treatment", "deductible_pct_vat", "deductible_pct_irpf",
    "is_capital_asset", "asset_class", "excluded", "excluded_reason",
    "eur_received", "payment_date", "vat_treatment",
    "fx_source", "fx_stale", "fx_cross_check_diff_pct",
    "locked", "reviewed_at",
]
_BULK_READONLY = [
    "filename", "counterparty", "vendor", "invoice_number", "subtotal_eur", "iva_amount",
    "total_eur", "currency", "vat_treatment",
    "fx_source", "fx_stale", "fx_cross_check_diff_pct",
    "locked", "reviewed_at",
]
UNKNOWN_VENDOR = "⚠ unknown"


def _treatments(direction: str) -> tuple[str, ...]:
    return TAX_TREATMENTS_IN if direction == "in" else TAX_TREATMENTS_OUT


def _quarter_label(invoice_date: object) -> str:
    """``'2025-04-04'`` → ``'2025-Q2'`` (accounting date = invoice_date).

    ``invoice_date`` may arrive as ``None``, a pandas float ``NaN`` (a NULL
    column mixed with dated rows gets upcast to float64), or an unparseable
    string — all of those fall back to ``_NO_DATE`` so the row stays visible.
    """
    if not isinstance(invoice_date, str) or len(invoice_date) < 7:
        return _NO_DATE
    try:
        month = int(invoice_date[5:7])
    except ValueError:
        return _NO_DATE
    return f"{invoice_date[:4]}-Q{(month - 1) // 3 + 1}"


def _to_date(value: object) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _form_key(invoice_id: str, rec: dict, version: int) -> str:
    """Widget-key prefix of the edit form, changing whenever the stored record does.

    A keyed widget only takes its ``value=`` on the first render of its key, so the
    prefix follows the record (a bulk-grid save restamps ``reviewed_at``, a re-extract
    ``extracted_at``) and the editor version: the form never keeps showing values that
    "Save & mark reviewed" would then write back over newer ones.
    """
    stamp = "|".join(str(rec.get(f)) for f in ("reviewed_at", "extracted_at", "locked_fields"))
    return f"ledger_{invoice_id}_{hashlib.sha256(stamp.encode()).hexdigest()[:8]}_{version}"


def _editor_version() -> int:
    return st.session_state.setdefault("ledger_editor_version", 0)


def _bump_editor_version() -> None:
    """Remount the data_editor (fresh key) so applied edits don't linger as pending."""
    st.session_state["ledger_editor_version"] = _editor_version() + 1


def _build_frame(records: list[dict], direction: str) -> pd.DataFrame:
    df = pd.DataFrame(records)
    name_col, nif_col = ("vendor_name", "vendor_nif") if direction == "in" else ("client_name", "client_nif")
    df["counterparty"] = df[name_col].fillna(df[nif_col]).fillna("")
    df["locked"] = df["locked_fields"].map(lambda raw: ", ".join(parse_locked_fields(raw)))
    for col in ("excluded", "is_capital_asset", "fx_stale"):
        df[col] = df[col].fillna(0).astype(bool)
    df["quarter"] = df["invoice_date"].map(_quarter_label)
    if direction == "in":
        registry = load_registry()
        df["vendor"] = [
            m.vendor.key if (m := registry.match_invoice(rec)) else UNKNOWN_VENDOR for rec in records
        ]
    return df.set_index("id")


def _bulk_columns(direction: str) -> list[str]:
    """Bulk-grid columns; expenses also show the vendor-registry match (⚠ when unknown)."""
    if direction != "in":
        return _BULK_COLUMNS
    cols = list(_BULK_COLUMNS)
    cols.insert(cols.index("counterparty") + 1, "vendor")
    return cols


def _render_bulk_editor(view: pd.DataFrame, direction: str, filter_sig: str) -> None:
    st.markdown("**Bulk edit**")
    st.caption(
        "Edit cells, then **Save changes**. Each edited cell is locked against re-extraction. "
        "Excluded rows are ignored by every tax computation."
    )
    editor_key = f"ledger_editor_{direction}_{filter_sig}_{_editor_version()}"
    st.data_editor(
        view[_bulk_columns(direction)],
        key=editor_key,
        width="stretch",
        hide_index=True,
        num_rows="fixed",
        disabled=_BULK_READONLY,
        column_config={
            "invoice_date": st.column_config.TextColumn(
                "invoice_date", help="Accounting date (quarter keying). YYYY-MM-DD.",
                validate=_ISO_DATE_RE,
            ),
            "tax_treatment": st.column_config.SelectboxColumn(
                "tax_treatment", options=list(_treatments(direction)),
            ),
            "deductible_pct_vat": st.column_config.NumberColumn(
                "VAT %", min_value=0, max_value=100, step=0.01, help="Business-use share for the VAT deduction",
            ),
            "deductible_pct_irpf": st.column_config.NumberColumn(
                "IRPF %", min_value=0, max_value=100, step=0.01, help="Business-use share for the IRPF expense",
            ),
            "is_capital_asset": st.column_config.CheckboxColumn("capital asset"),
            "excluded": st.column_config.CheckboxColumn("excluded"),
            "excluded_reason": st.column_config.SelectboxColumn(
                "excluded_reason", options=list(EXCLUDED_REASONS),
            ),
            "eur_received": st.column_config.NumberColumn("EUR received", step=0.01, format="%.2f"),
            "payment_date": st.column_config.TextColumn("payment_date", validate=_ISO_DATE_RE),
            "subtotal_eur": st.column_config.NumberColumn(format="%.2f"),
            "iva_amount": st.column_config.NumberColumn(format="%.2f"),
            "total_eur": st.column_config.NumberColumn(format="%.2f"),
            "vat_treatment": st.column_config.TextColumn("legacy vat_treatment"),
            "vendor": st.column_config.TextColumn(
                "vendor", help="Vendor-registry match; ⚠ unknown → add it in the Vendors tab",
            ),
            "fx_source": st.column_config.TextColumn("FX source", help="How the EUR figure was resolved"),
            "fx_stale": st.column_config.CheckboxColumn("FX stale", help="ECB rate fell back to an old date"),
            "fx_cross_check_diff_pct": st.column_config.NumberColumn(
                "FX diff %", format="%.1f", help=f"LLM estimate vs resolved EUR — flagged above {FX_CROSS_CHECK_THRESHOLD_PCT:g}%",
            ),
        },
    )
    edited_rows: dict = st.session_state.get(editor_key, {}).get("edited_rows", {})
    col_save, col_discard, col_info = st.columns([1, 1, 3])
    with col_info:
        st.caption(f"{len(edited_rows)} row(s) with pending edits")
    with col_discard:
        if st.button("Discard", key=f"ledger_discard_{direction}", disabled=not edited_rows):
            _bump_editor_version()
            st.rerun()
    with col_save:
        if st.button("Save changes", type="primary", key=f"ledger_save_{direction}",
                     disabled=not edited_rows):
            saved, errors = 0, []
            for pos, changes in edited_rows.items():
                invoice_id = view.index[int(pos)]
                try:
                    if update_invoice_fields(invoice_id, changes):
                        saved += 1
                except (ValueError, KeyError) as exc:
                    errors.append(f"{view.at[invoice_id, 'filename']}: {exc}")
            if saved:
                flash("ledger", "success", f"Saved {saved} invoice(s); edited fields are now locked.")
            for err in errors:
                log.warning("⚠️ Ledger bulk edit rejected — %s", err)
                flash("ledger", "error", err)
            _bump_editor_version()
            st.rerun()


def _document_column(rec: dict, k: str, changes: dict) -> None:
    """Document fields (dates, parties, category, free text); fills `changes`."""
    st.markdown("*Document*")
    inv_date = st.date_input("Invoice date (accounting date)", value=_to_date(rec.get("invoice_date")),
                             min_value=date(2000, 1, 1), format="YYYY-MM-DD", key=f"{k}_invoice_date")
    sup_date = st.date_input("Supply date (informational)", value=_to_date(rec.get("supply_date")),
                             min_value=date(2000, 1, 1), format="YYYY-MM-DD", key=f"{k}_supply_date")
    changes.update({
        "invoice_number": st.text_input("Number", value=rec.get("invoice_number") or "",
                                        key=f"{k}_invoice_number"),
        "vendor_name": st.text_input("Vendor", value=rec.get("vendor_name") or "", key=f"{k}_vendor_name"),
        "vendor_nif": st.text_input("Vendor NIF / VAT id", value=rec.get("vendor_nif") or "",
                                    key=f"{k}_vendor_nif"),
        "client_name": st.text_input("Client", value=rec.get("client_name") or "", key=f"{k}_client_name"),
        "client_nif": st.text_input("Client NIF / VAT id", value=rec.get("client_nif") or "",
                                    key=f"{k}_client_nif"),
        "category": st.text_input("Category", value=rec.get("category") or "", key=f"{k}_category"),
        "description": st.text_area("Description", value=rec.get("description") or "",
                                    key=f"{k}_description"),
        "notes": st.text_area("Notes", value=rec.get("notes") or "", key=f"{k}_notes"),
        "is_rectificativa": st.checkbox("Factura rectificativa", value=bool(rec.get("is_rectificativa")),
                                        key=f"{k}_is_rectificativa"),
        "rectified_invoice_ref": st.text_input(
            "Rectifies invoice", value=rec.get("rectified_invoice_ref") or "",
            help="Number (or ledger id) of the invoice this one corrects. A received rectificativa of an "
                 "invoice from an earlier period goes to 303 boxes 40/41.",
            key=f"{k}_rectified_invoice_ref"),
    })
    changes["invoice_date"] = inv_date.isoformat() if inv_date else None
    changes["supply_date"] = sup_date.isoformat() if sup_date else None


def _amounts_column(rec: dict, k: str, direction: str, changes: dict) -> None:
    """Amount, currency and FX fields; fills `changes`."""
    st.markdown("*Amounts (EUR unless noted)*")
    for field, label in (
        ("subtotal_eur", "Subtotal"), ("iva_rate", "IVA rate %"), ("iva_amount", "IVA amount"),
        ("irpf_rate", "IRPF rate %"), ("irpf_amount", "IRPF amount"), ("total_eur", "Total"),
        ("original_amount", "Original amount"), ("fx_rate", "FX rate"),
        ("eur_received", "EUR actually received"),
    ):
        changes[field] = st.number_input(label, value=rec.get(field), format="%.4f" if field == "fx_rate"
                                         else "%.2f", key=f"{k}_{field}")
    changes["original_currency"] = st.text_input("Original currency", value=rec.get("original_currency") or "",
                                                 key=f"{k}_original_currency")
    pay_date = st.date_input("Payment date", value=_to_date(rec.get("payment_date")),
                             min_value=date(2000, 1, 1), format="YYYY-MM-DD", key=f"{k}_payment_date")
    changes["payment_date"] = pay_date.isoformat() if pay_date else None
    if direction == "in":
        changes["charged_eur"] = st.number_input(
            "EUR actually charged", value=rec.get("charged_eur"), format="%.2f",
            help="From the document, e.g. 'Charged 42.50 EUR using 1 USD = 0.8500 EUR'. Wins over the ECB rate.",
            key=f"{k}_charged_eur",
        )
    if rec.get("fx_source"):
        fx_bits = [f"FX source: {rec['fx_source']}"]
        if rec.get("fx_rate_used"):
            fx_bits.append(f"rate 1 EUR = {rec['fx_rate_used']:.4f} on {rec.get('fx_rate_date') or '?'}")
        st.caption(" · ".join(fx_bits))
        if rec.get("fx_stale"):
            st.warning("⚠️ Stale ECB fallback rate — review before relying on this figure.")
        diff_pct = rec.get("fx_cross_check_diff_pct")
        if diff_pct is not None and diff_pct > FX_CROSS_CHECK_THRESHOLD_PCT:
            st.warning(f"⚠️ LLM's own EUR estimate differs from the resolved amount by {diff_pct:.1f}%.")


def _tax_column(rec: dict, k: str, treatments: list, reasons: list, changes: dict) -> None:
    """Tax treatment, deductibility, asset and exclusion fields; fills `changes`."""
    st.markdown("*Tax treatment*")
    current_tt = rec.get("tax_treatment") if rec.get("tax_treatment") in treatments else None
    changes["tax_treatment"] = st.selectbox(
        "Tax treatment", treatments, index=treatments.index(current_tt),
        format_func=lambda v: v or "— (unset)", key=f"{k}_tax_treatment",
    )
    changes["deductible_pct_vat"] = st.number_input(
        "Business use — VAT %", min_value=0.0, max_value=100.0,
        value=float(rec.get("deductible_pct_vat") if rec.get("deductible_pct_vat") is not None else 100.0),
        key=f"{k}_deductible_pct_vat",
    )
    changes["deductible_pct_irpf"] = st.number_input(
        "Business use — IRPF %", min_value=0.0, max_value=100.0,
        value=float(rec.get("deductible_pct_irpf") if rec.get("deductible_pct_irpf") is not None else 100.0),
        key=f"{k}_deductible_pct_irpf",
    )
    changes["is_capital_asset"] = st.checkbox("Capital asset", value=bool(rec.get("is_capital_asset")),
                                              key=f"{k}_is_capital_asset")
    changes["asset_class"] = st.text_input("Asset class", value=rec.get("asset_class") or "",
                                           key=f"{k}_asset_class")
    changes["excluded"] = st.checkbox("Excluded from tax computations", value=bool(rec.get("excluded")),
                                      key=f"{k}_excluded")
    current_reason = rec.get("excluded_reason") if rec.get("excluded_reason") in reasons else None
    changes["excluded_reason"] = st.selectbox(
        "Exclusion reason", reasons, index=reasons.index(current_reason),
        format_func=lambda v: v or "—", key=f"{k}_excluded_reason",
    )


def _render_edit_form(view: pd.DataFrame, records: dict[str, dict], direction: str) -> None:
    st.markdown("**Edit one invoice**")

    def _label(invoice_id: str) -> str:
        row = view.loc[invoice_id]
        total = row["total_eur"]
        total_txt = f"{total:,.2f}" if pd.notna(total) else "—"
        inv_date = row["invoice_date"] if pd.notna(row["invoice_date"]) else "no date"
        return f"{inv_date} · {row['counterparty'] or '—'} · {total_txt} · {row['filename']}"

    invoice_id = st.selectbox(
        "Invoice", list(view.index), format_func=_label, key=f"ledger_select_{direction}",
    )
    if invoice_id is None:
        return
    rec = records[invoice_id]
    locked = parse_locked_fields(rec.get("locked_fields"))
    st.caption(
        f"🔒 Locked: {', '.join(locked) if locked else 'none'} · "
        f"Reviewed: {rec.get('reviewed_at') or 'never'} · Legacy vat_treatment: {rec.get('vat_treatment') or '—'}"
    )
    k = _form_key(invoice_id, rec, _editor_version())
    treatments = [None, *_treatments(direction)]
    reasons = [None, *EXCLUDED_REASONS]

    with st.form(key=f"{k}_form"):
        c_doc, c_amt, c_tax = st.columns(3)
        with c_doc:
            changes: dict = {}
            _document_column(rec, k, changes)
        with c_amt:
            _amounts_column(rec, k, direction, changes)
        with c_tax:
            _tax_column(rec, k, treatments, reasons, changes)
        submitted = st.form_submit_button("Save & mark reviewed", type="primary")

    if submitted:
        try:
            changed = update_invoice_fields(invoice_id, changes)
        except (ValueError, KeyError) as exc:
            log.warning("⚠️ Ledger edit rejected for %s — %s", rec.get("filename"), exc)
            st.error(str(exc))
        else:
            flash("ledger", "success", f"Saved; locked: {', '.join(changed)}." if changed
                   else "No field changed; invoice marked reviewed.")
            _bump_editor_version()
            st.rerun()

    if locked and st.button("Unlock all fields (next re-extract may overwrite them)", key=f"{k}_unlock"):
        unlock_invoice_fields(invoice_id)
        flash("ledger", "info", "All locks released; stored values are unchanged.")
        _bump_editor_version()
        st.rerun()

    render_register_from_invoice(rec)


def _exchange_prefill(inv: Optional[dict]) -> tuple[float, str, float]:
    """(EUR booked, currency, foreign amount) the exchange-difference form starts from."""
    if inv is None:
        return 0.0, "", 0.0
    return (
        float(inv.get("eur_received") or inv.get("subtotal_eur") or 0.0),
        inv.get("original_currency") or "",
        float(inv.get("original_amount") or 0.0),
    )


def _render_exchange_differences(income_records: list[dict]) -> None:
    """Record a later conversion of a foreign-currency income balance to EUR.

    The gain or loss vs. the EUR originally booked (ECB rate at accrual, or an
    earlier `eur_received`) feeds Modelo 130 box 01 (`c01_ingresos`) in the quarter of
    conversion — see `modelo_130.compute_modelo_130`.
    """
    st.markdown("**Exchange rate differences** — later conversion of a foreign-currency income balance")
    st.caption(
        "When a foreign-currency invoice was booked at the ECB rate (no EUR received yet) and the "
        "balance is later converted, record the conversion here. The gain/loss vs. the booked EUR "
        "feeds Modelo 130 income in the quarter you convert — not the invoice's own quarter."
    )

    foreign_invoices = {
        r["id"]: r for r in income_records
        if r.get("original_currency") and r.get("original_currency") != "EUR"
    }

    existing = get_exchange_differences()
    if existing:
        st.dataframe(
            pd.DataFrame(existing)[
                ["conversion_date", "currency", "foreign_amount", "eur_obtained", "booked_eur",
                 "gain_loss_eur", "notes"]
            ],
            width="stretch", hide_index=True,
        )
    else:
        st.caption("No exchange differences recorded yet.")

    # The selector sits outside the form (a selection inside a form does not rerun) and
    # the prefilled inputs are keyed by the chosen invoice, so each choice reseeds them.
    options = [None, *foreign_invoices.keys()]
    invoice_id = st.selectbox(
        "Invoice (optional)", options,
        format_func=lambda i: "— manual / no invoice —" if i is None else (
            f"{foreign_invoices[i].get('invoice_date') or '?'} · "
            f"{foreign_invoices[i].get('client_name') or foreign_invoices[i].get('client_nif') or '?'} · "
            f"{foreign_invoices[i].get('original_amount') or '?'} {foreign_invoices[i].get('original_currency')}"
        ),
        key="exchange_diff_invoice",
    )
    default_booked, default_currency, default_foreign = _exchange_prefill(foreign_invoices.get(invoice_id))
    prefill = invoice_id or "manual"

    with st.form(key="exchange_diff_form"):
        c1, c2 = st.columns(2)
        with c1:
            conversion_date = st.date_input("Conversion date", value=date.today(),
                                            min_value=date(2000, 1, 1), format="YYYY-MM-DD",
                                            key="exchange_diff_date")
            currency = st.text_input("Currency", value=default_currency,
                                     key=f"exchange_diff_currency_{prefill}")
        with c2:
            foreign_amount = st.number_input("Foreign-currency amount converted", value=default_foreign,
                                             format="%.2f", key=f"exchange_diff_foreign_amount_{prefill}")
            booked_eur = st.number_input("EUR originally booked", value=default_booked, format="%.2f",
                                         key=f"exchange_diff_booked_eur_{prefill}")
            eur_obtained = st.number_input("EUR actually obtained", value=0.0, format="%.2f",
                                           key="exchange_diff_eur_obtained")
        notes = st.text_input("Notes", value="", key="exchange_diff_notes")
        submitted = st.form_submit_button("Record exchange difference", type="primary")

    if submitted:
        if not currency.strip():
            st.error("Currency is required.")
        elif eur_obtained <= 0:
            st.error("EUR actually obtained must be greater than zero.")
        else:
            gain_loss = round(eur_obtained - booked_eur, 2)
            record_exchange_difference(
                conversion_date=conversion_date.isoformat(),
                currency=currency.strip().upper(),
                foreign_amount=foreign_amount,
                eur_obtained=eur_obtained,
                booked_eur=booked_eur,
                invoice_id=invoice_id,
                notes=notes or None,
            )
            sign = "gain" if gain_loss >= 0 else "loss"
            flash("ledger", "success", f"Recorded: {sign} of {abs(gain_loss):,.2f} EUR — feeds Modelo 130 income for "
                  f"Q{(conversion_date.month - 1) // 3 + 1} {conversion_date.year}.")
            st.rerun()


def render() -> None:
    """Render the Invoice Ledger tab."""
    st.subheader("Invoice Ledger — tax treatment and corrections")
    st.caption(
        "The accounting date is the **invoice date**: it decides the quarter. Supply date is informational. "
        "Any field you edit here is 🔒 locked and survives re-extraction in the Invoice OCR tab."
    )
    show_flash("ledger")

    all_invoices = get_invoices()
    if not all_invoices:
        st.info("No invoices extracted yet — use the Invoice OCR tab first.")
        return

    f_dir, f_period, f_excl, f_rev = st.columns([2, 2, 1, 1])
    with f_dir:
        direction = st.radio(
            "Direction", ["in", "out"], horizontal=True, key="ledger_direction",
            format_func=lambda d: "Expenses (in)" if d == "in" else "Income (out)",
        )
    records = [r for r in all_invoices if r["direction"] == direction]
    if not records:
        st.info(f"No {'expense' if direction == 'in' else 'income'} invoices extracted yet.")
        return
    df = _build_frame(records, direction)
    quarters = sorted({q for q in df["quarter"] if q and q != _NO_DATE}, reverse=True)
    periods = quarters + ([_NO_DATE] if (df["quarter"] == _NO_DATE).any() else [])
    with f_period:
        period = st.selectbox("Quarter (by invoice date)", [_ALL_PERIODS, *periods], key="ledger_period")
    with f_excl:
        show_excluded = st.checkbox("Show excluded", value=True, key="ledger_show_excluded")
    with f_rev:
        only_unreviewed = st.checkbox("Only unreviewed", value=False, key="ledger_only_unreviewed")

    view = df
    if period != _ALL_PERIODS:
        view = view[view["quarter"] == period]
    if not show_excluded:
        view = view[~view["excluded"]]
    if only_unreviewed:
        view = view[view["reviewed_at"].isna()]

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Invoices", len(view))
    m2.metric("Excluded", int(view["excluded"].sum()))
    m3.metric("No tax treatment", int(view["tax_treatment"].isna().sum()))
    m4.metric("Unreviewed", int(view["reviewed_at"].isna().sum()))
    n_unknown = int((view["vendor"] == UNKNOWN_VENDOR).sum()) if "vendor" in view else 0
    m5.metric("⚠ Unknown vendor", n_unknown if direction == "in" else "—")
    fx_flagged = int(view["fx_stale"].sum()) + int((view["fx_cross_check_diff_pct"].fillna(0) > FX_CROSS_CHECK_THRESHOLD_PCT).sum())
    m6.metric("FX flags", fx_flagged, help=f"Stale ECB fallback, or LLM estimate off by more than {FX_CROSS_CHECK_THRESHOLD_PCT:g}%")

    if view.empty:
        st.warning("No invoices match the current filters.")
        return

    filter_sig = f"{period}_{int(show_excluded)}_{int(only_unreviewed)}"
    _render_bulk_editor(view, direction, filter_sig)
    st.markdown("---")
    _render_edit_form(view, {r["id"]: r for r in records}, direction)

    if direction == "out":
        st.markdown("---")
        _render_exchange_differences(records)
