# ParcelPilot AI Agent — Product & Business Rules Note

This document specifies the business rules, document precedence, and product limitations configured for the ParcelPilot Support System.

## 1. Document Precedence Hierarchy

Deterministic hierarchy applies when resolving customer questions or calculating values:
1. **Active Customer Agreement** (specific clause override)
2. **Current Policy / SOP** (standard default rules)
3. **Product Operations Guide** (default product capabilities/known issues)

**Exclusions & Non-authoritative Sources:**
* **Deprecated Documents** (e.g., *Support Policy v2*) are completely excluded from searches and calculations.
* **Historical Closed Ticket Resolutions** are treated as non-authoritative. If they contradict current policies, the system flags the contradiction as a conflict rather than following the historical guidance.

---

## 2. Order Cancellation Fees

| Scenario | Northstar Logistics (ACCT-001) | Other Accounts (Standard, Growth, Enterprise) |
|---|---|---|
| **DRAFT Status** | Cancel with no fee. | Cancel with no fee. |
| **BOOKED Status (<= 30 min of booking)** | Cancel with no fee. | Cancel with no fee. |
| **BOOKED Status (> 30 min of booking)** | **Cancel with no fee** (Custom Agreement Override) | **INR 250 fee** (SOP Standard) |
| **PICKED_UP Status** | Cannot cancel. Use Return-to-Origin. | Cannot cancel. Use Return-to-Origin. |
| **DELIVERED Status** | Cannot cancel. | Cannot cancel. |

---

## 3. Failed-Pickup Service Credits

When a carrier fails to collect a shipment, the customer may be eligible for a credit:

* **SOP Defaults** (e.g., Northstar ACCT-001, Beacon ACCT-003, Axis ACCT-004):
  * **Threshold:** Pickup is delayed by **> 2 hours** past the end of the scheduled pickup window.
  * **Amount:** Lower of **INR 500** or **10%** of the shipment fee.
  * **Carrier Fault:** Required.
  * **Customer Fault:** None allowed.
  * **Approval:** Any individual credit **> INR 1,000** requires manager approval.
  * **Monthly Cap:** Northstar (ACCT-001) has a custom monthly aggregate credit cap of **INR 5,000**.

* **LumenWorks (ACCT-002) Override**:
  * **Threshold:** Pickup is delayed by **> 4 hours** past the end of the scheduled pickup window.
  * **Amount:** **Fixed INR 300** service credit (replaces default amount and formula).

---

## 4. Product Limits and Known Issues

* **Bulk CSV Upload Limit**:
  * **Product Limit:** 5,000 rows per CSV (supported on Growth and Enterprise plans).
  * **Known Issue (KI-208):** Intermittent failures occur on uploads exceeding **3,000 rows**.
  * **Workaround:** Instruct customers to split uploads into files of < 3,000 rows. Do not tell customers their plan is limited to 3,000 rows (this is a bug, not a plan cap).

* **SwiftShip Webhook Delay**:
  * **Known Issue (KI-211):** SwiftShip confirmation webhooks can arrive up to **20 minutes late**.
  * **Handling:** If a customer asks why their SwiftShip order still shows BOOKED shortly after pickup, inform them about the 20-minute webhook latency, and advise checking the carrier status page or waiting for the delay window to pass before proposing action.
