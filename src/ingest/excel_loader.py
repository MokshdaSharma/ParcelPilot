"""Excel workbook loader for ParcelPilot assessment data.

Loads accounts, orders, tickets sheets into dicts, and extracts
the snapshot timestamp from the README sheet.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import openpyxl


def _parse_timestamp(raw: str) -> datetime:
    """Parse the README snapshot timestamp string.

    Expected format: '2026-08-16 11:00 Asia/Kolkata'
    We strip the timezone name and parse the datetime portion,
    storing the original string too for reference.
    """
    # The timezone name is informational — we store the raw string
    # and parse the datetime portion for calculations
    parts = raw.strip().rsplit(' ', 1)
    dt_str = parts[0].strip()
    try:
        return datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
    except ValueError:
        # Try other formats
        return datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")


def _sheet_to_dicts(ws) -> List[Dict[str, Any]]:
    """Convert a worksheet to a list of dicts using the header row as keys.

    Rationale: Using dicts rather than tuples makes downstream code
    self-documenting and resilient to column reordering.
    """
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []

    headers = [str(h).strip() if h else f"col_{i}" for i, h in enumerate(rows[0])]
    result = []
    for row in rows[1:]:
        record = {}
        for i, val in enumerate(row):
            key = headers[i] if i < len(headers) else f"col_{i}"
            # Convert datetime objects to ISO strings for consistency
            if isinstance(val, datetime):
                record[key] = val.strftime("%Y-%m-%d %H:%M")
            elif val is None:
                record[key] = None
            else:
                record[key] = val
            
        result.append(record)
    return result


def load_readme(wb: openpyxl.Workbook) -> Dict[str, str]:
    """Extract key-value pairs from the README sheet.

    Returns dict with keys like 'Dataset snapshot', 'Currency', etc.
    """
    ws = wb['README']
    readme = {}
    for row in ws.iter_rows(values_only=True):
        vals = [v for v in row if v is not None]
        if len(vals) >= 2:
            key = str(vals[0]).strip()
            value = str(vals[1]).strip()
            readme[key] = value
        elif len(vals) == 1:
            readme[str(vals[0]).strip()] = ""
    return readme


def load_workbook(file_path: str) -> Dict[str, Any]:
    """Load the entire Excel workbook into structured data.

    Returns dict with keys:
        - 'snapshot_time': datetime parsed from README
        - 'snapshot_time_raw': original string
        - 'snapshot_tz': timezone string (e.g., 'Asia/Kolkata')
        - 'currency': currency code
        - 'readme_notes': dict of all README entries
        - 'accounts': list of account dicts
        - 'orders': list of order dicts
        - 'tickets': list of ticket dicts
    """
    wb = openpyxl.load_workbook(file_path, data_only=True)

    # README metadata
    readme = load_readme(wb)
    snapshot_raw = readme.get('Dataset snapshot', '')
    snapshot_time = _parse_timestamp(snapshot_raw)

    # Extract timezone name from raw string
    parts = snapshot_raw.strip().rsplit(' ', 1)
    snapshot_tz = parts[1] if len(parts) > 1 else ""

    # Data sheets
    accounts = _sheet_to_dicts(wb['accounts'])
    orders = _sheet_to_dicts(wb['orders'])
    tickets = _sheet_to_dicts(wb['tickets'])

    wb.close()

    return {
        'snapshot_time': snapshot_time,
        'snapshot_time_raw': snapshot_raw,
        'snapshot_tz': snapshot_tz,
        'currency': readme.get('Currency', 'INR'),
        'readme_notes': readme,
        'accounts': accounts,
        'orders': orders,
        'tickets': tickets,
    }


def validate_contract_references(
    accounts: List[Dict[str, Any]],
    available_pdfs: List[str],
) -> List[str]:
    """Validate that each account's contract_file (if any) exists in the PDF list.

    Returns list of error messages (empty if all valid).
    """
    errors = []
    pdf_set = set(available_pdfs)
    for acct in accounts:
        cf = acct.get('contract_file')
        if cf and str(cf).strip():
            if str(cf).strip() not in pdf_set:
                errors.append(
                    f"Account {acct.get('account_id')}: contract_file "
                    f"'{cf}' not found in available PDFs"
                )
    return errors
