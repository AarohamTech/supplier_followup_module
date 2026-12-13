# PO Cancellation API (v2): request from H-Connect, approval from ERP

**For:** ERP development team
**From:** H-Connect team
**Status:** Implemented in H-Connect. Waiting for the ERP endpoint.

## How it works

1. **H-Connect sends a cancel request** listing one or more POs and the material
   lines to cancel. It includes the remark, who created the request, and every
   field of each material line.
2. **The ERP acknowledges it** (`RECEIVED`). Nothing is cancelled yet. H-Connect
   shows the lines as **"Pending cancellation"**.
3. **The ERP approves or rejects** the request in its own process.
4. **The ERP notifies H-Connect** by calling our API:
   - **APPROVED**: H-Connect marks those lines **Cancelled**.
   - **REJECTED**: H-Connect clears the pending flag and shows the rejection
     reason to the requester. The lines go back to normal.

```
H-Connect                                              ERP
─────────                                              ───
POST /api/login ───────────────────────────────────▶   token
POST /api/crm/PoCancelRequest ─────────────────────▶   (stores request)
     (POs + material lines + remark + created by)
                 ◀───────────────────────────────────  { "Status": "RECEIVED" }

        … ERP approves or rejects in its own process …

                 ◀───────────────────────────────────  POST /api/webhooks/po-cancel-confirm
                                                       (APPROVED / REJECTED per line)
{ "ok": true } ────────────────────────────────────▶
```

H-Connect never cancels a line on its own. A line is cancelled only when the
ERP notifies **APPROVED** for it.

---

## 1. Cancel request (H-Connect → ERP)

```
POST http://hariomapp.dyndns-server.com:8599/api/crm/PoCancelRequest
Authorization: Bearer <token from POST /api/login>
Content-Type: application/json
```

### Sample: PO 000449 cancelled in full (2 lines), and 1 line of PO 000512

```json
{
  "RequestId": "HC-CXL-20261213-00007",
  "CompanyId": "102",
  "CreatedBy": "1010000028",
  "CreatedByName": "Ninad Pawar",
  "CreatedAt": "2026-12-13T10:00:00Z",
  "Remark": "Customer order cancelled",
  "Pos": [
    {
      "PoNo": "000449",
      "PoShortRefTrnNo": "2627-001703",
      "PoRefTrnNo": "118262770111005059",
      "SupplierName": "VEDANT TOOLS PVT LTD",
      "PoDate": "2026-06-14",
      "CancelType": "FULL",
      "Lines": [
        {
          "LineId": 4821,
          "CustMaterialCode": 1011313343,
          "PoMaterialCode": 1011325383,
          "RefTrnNo": "119262770111000130",
          "MaterialName": "BLIND SLEEVE 70 X 100",
          "Uom": "NOS",
          "Qty": 1800,
          "CancelRemark": "Customer order cancelled",
          "CrmFields": {
            "CRMNo": "2627-001703",
            "PoNo": "000449",
            "PoShortRefTrnNo": "2627-001703",
            "PoRefTrnNo": "118262770111005059",
            "PoRefTrnDate": "2026-06-14",
            "PoLongName": "VEDANT TOOLS PVT LTD",
            "PoStatus": "APPROVED",
            "PoType": "LOCAL",
            "MaterialName": "BLIND SLEEVE 70 X 100",
            "MaterialUom": "NOS",
            "Quantity": 1800,
            "PoQty": 1800,
            "GrnQty": 0,
            "PendQty": 1800,
            "Rate": 42.5,
            "ShipmentDate": "2026-07-10",
            "LongName": "SHRIRAM FOUNDRY PVT LTD - DEWAS",
            "RefTrnNo": "119262770111000130",
            "RefTrnDate": "2026-06-10",
            "UserId": "1010000028"
          }
        },
        {
          "LineId": 4822,
          "CustMaterialCode": 1011313350,
          "PoMaterialCode": 1011325390,
          "RefTrnNo": "119262770111000130",
          "MaterialName": "BLIND SLEEVE 50 X 80",
          "Uom": "NOS",
          "Qty": 1200,
          "CancelRemark": "Customer order cancelled",
          "CrmFields": {
            "CRMNo": "2627-001703",
            "PoNo": "000449",
            "PoShortRefTrnNo": "2627-001703",
            "PoRefTrnNo": "118262770111005059",
            "PoRefTrnDate": "2026-06-14",
            "PoLongName": "VEDANT TOOLS PVT LTD",
            "PoStatus": "APPROVED",
            "PoType": "LOCAL",
            "MaterialName": "BLIND SLEEVE 50 X 80",
            "MaterialUom": "NOS",
            "Quantity": 1200,
            "PoQty": 1200,
            "GrnQty": 0,
            "PendQty": 1200,
            "Rate": 31.0,
            "ShipmentDate": "2026-07-10",
            "LongName": "SHRIRAM FOUNDRY PVT LTD - DEWAS",
            "RefTrnNo": "119262770111000130",
            "RefTrnDate": "2026-06-10",
            "UserId": "1010000028"
          }
        }
      ]
    },
    {
      "PoNo": "000512",
      "PoShortRefTrnNo": "2627-001788",
      "PoRefTrnNo": "118262770111005144",
      "SupplierName": "SAI ENGINEERING WORKS",
      "PoDate": "2026-07-02",
      "CancelType": "PARTIAL",
      "Lines": [
        {
          "LineId": 5310,
          "CustMaterialCode": 1011320019,
          "PoMaterialCode": 1011304822,
          "RefTrnNo": "119262770111000412",
          "MaterialName": "MS FLANGE 150 NB",
          "Uom": "NOS",
          "Qty": 40,
          "CancelRemark": "Wrong size ordered",
          "CrmFields": {
            "CRMNo": "2627-001788",
            "PoNo": "000512",
            "PoShortRefTrnNo": "2627-001788",
            "PoRefTrnNo": "118262770111005144",
            "PoRefTrnDate": "2026-07-02",
            "PoLongName": "SAI ENGINEERING WORKS",
            "PoStatus": "APPROVED",
            "PoType": "LOCAL",
            "MaterialName": "MS FLANGE 150 NB",
            "MaterialUom": "NOS",
            "Quantity": 40,
            "PoQty": 40,
            "GrnQty": 0,
            "PendQty": 40,
            "Rate": 410.0,
            "ShipmentDate": "2026-07-25",
            "LongName": null,
            "RefTrnNo": null,
            "RefTrnDate": null,
            "UserId": "1010000028"
          }
        }
      ]
    }
  ]
}
```

### Request fields

| Field | Type | Notes |
|---|---|---|
| `RequestId` | string | Unique ID for this request, generated by H-Connect, format `HC-CXL-YYYYMMDD-NNNNN`. **Send it back in the notification.** |
| `CompanyId` | string | ERP company / desk ID, e.g. `102`. |
| `CreatedBy` | string | Employee code of the person who raised the request (email for admin users without one). |
| `CreatedByName` | string | That person's name. |
| `CreatedAt` | string | UTC timestamp, ISO 8601. |
| `Remark` | string | Reason for the whole request. Max 500 characters. |
| `Pos[]` | array | One entry per PO. At least one. |
| `Pos[].PoNo` | string | CRM PO number. **Repeats across suppliers**, so read it together with `SupplierName` / `PoShortRefTrnNo`. |
| `Pos[].PoShortRefTrnNo` | string | Supplier PO document number. |
| `Pos[].PoRefTrnNo` | string | PO transaction number. |
| `Pos[].SupplierName` | string | Supplier name. |
| `Pos[].PoDate` | string | Supplier PO date, `YYYY-MM-DD`. |
| `Pos[].CancelType` | string | `FULL`: every line of the PO is listed. `PARTIAL`: only some lines are listed. |
| `Pos[].Lines[]` | array | Material lines to cancel under this PO. At least one. |
| `Lines[].LineId` | number | **H-Connect's ID for this line. Send it back in the notification.** It tells us exactly which line was approved or rejected. |
| `Lines[].CustMaterialCode` | number | **Required.** Customer material code (CRM `CustMaterialCode`). |
| `Lines[].PoMaterialCode` | number | **Required.** PO material code (CRM `PoMaterialCode`). |
| `Lines[].RefTrnNo` | string | **Required.** Customer-order transaction number (CRM `RefTrnNo`). |
| `Lines[].MaterialName` | string | Material name, for reading. |
| `Lines[].Uom` | string | Unit. |
| `Lines[].Qty` | number | Line quantity. |
| `Lines[].CancelRemark` | string | Reason for this line. Max 500 characters. Defaults to the overall `Remark`. |
| `Lines[].CrmFields` | object | **Every field of this material line, exactly as `GetPendingUserDesk` returned it**, using the ERP's own field names. Use any of them to find the line in the ERP (TrnNo, SiNo, DocType, …). The sample shows a subset; real requests carry every field. |

`CustMaterialCode`, `PoMaterialCode` and `RefTrnNo` are sent both as line fields
and inside `CrmFields`. Together with `PoNo` they identify the material line in
the ERP. Only lines whose PO has been generated can be cancelled, so
`PoMaterialCode` is always set.

The whole line is cancelled; partial quantities are not supported. Each `LineId`
appears only once per request. Maximum 500 lines per request.

### Response: acknowledge only

The ERP only confirms it received the request. The decision comes later, through
the notification in section 2.

```json
{
  "RequestId": "HC-CXL-20261213-00007",
  "Status": "RECEIVED",
  "ErpRequestNo": "PCR/2627/0153",
  "Message": ""
}
```

| Field | Notes |
|---|---|
| `RequestId` | Same value as in the request. |
| `Status` | `RECEIVED`. |
| `ErpRequestNo` | Optional. The ERP's own number for this request. H-Connect stores and displays it. |
| `Message` | Optional. |

| HTTP | Meaning | In H-Connect |
|---|---|---|
| 200 | Received. | The lines show "Pending cancellation – sent to ERP". |
| 400 | Invalid body. Put the reason in `Message`. | The lines stay pending and the requester sees the error. |
| 401 | Token missing or expired. | H-Connect logs in again and retries once. |
| 5xx or no response | ERP problem. | The lines stay pending. H-Connect can resend the request. |

**Sending the same request again is safe.** If the ERP receives a `RequestId` it
already has, return `RECEIVED` again. Do not create a duplicate request.

---

## 2. Approval / rejection notification (ERP → H-Connect)

Once the cancel request is approved or rejected in the ERP, call:

```
POST https://h-connect.harmonytech.in/api/webhooks/po-cancel-confirm
X-Webhook-Secret: <shared secret, sent separately>
Content-Type: application/json
```

### Sample A: whole request approved

```json
{
  "RequestId": "HC-CXL-20261213-00007",
  "ErpRequestNo": "PCR/2627/0153",
  "ActionBy": "PURCHASE HEAD",
  "ActionAt": "2026-12-14T11:30:00Z",
  "Lines": [
    { "LineId": 4821, "Status": "APPROVED", "Remark": "" },
    { "LineId": 4822, "Status": "APPROVED", "Remark": "" },
    { "LineId": 5310, "Status": "APPROVED", "Remark": "" }
  ]
}
```

### Sample B: whole request rejected

```json
{
  "RequestId": "HC-CXL-20261213-00007",
  "ErpRequestNo": "PCR/2627/0153",
  "ActionBy": "PURCHASE HEAD",
  "ActionAt": "2026-12-14T11:30:00Z",
  "Lines": [
    { "LineId": 4821, "Status": "REJECTED", "Remark": "Supplier has already dispatched material" },
    { "LineId": 4822, "Status": "REJECTED", "Remark": "Supplier has already dispatched material" },
    { "LineId": 5310, "Status": "REJECTED", "Remark": "Supplier has already dispatched material" }
  ]
}
```

### Sample C: some lines approved, some rejected

```json
{
  "RequestId": "HC-CXL-20261213-00007",
  "ErpRequestNo": "PCR/2627/0153",
  "ActionBy": "PURCHASE HEAD",
  "ActionAt": "2026-12-14T11:30:00Z",
  "Lines": [
    { "LineId": 4821, "Status": "APPROVED", "Remark": "" },
    { "LineId": 4822, "Status": "APPROVED", "Remark": "" },
    { "LineId": 5310, "Status": "REJECTED", "Remark": "GRN already posted for this line" }
  ]
}
```

### Notification fields

| Field | Type | Notes |
|---|---|---|
| `RequestId` | string | **Required.** `RequestId` from the cancel request. |
| `ErpRequestNo` | string | Optional. The ERP's own request number. |
| `ActionBy` | string | Who approved or rejected it in the ERP. |
| `ActionAt` | string | When it was approved or rejected. UTC timestamp, ISO 8601. |
| `Lines[]` | array | One entry per line that has been decided. |
| `Lines[].LineId` | number | **Required.** `LineId` from the cancel request. |
| `Lines[].Status` | string | `APPROVED` or `REJECTED`. |
| `Lines[].Remark` | string | Reason. **Required when `REJECTED`.** It is shown to the requester. |

The ERP can send one notification for the whole request, or several notifications
as lines are decided. A line can be notified only once; after it is approved or
rejected, its status is final.

### What H-Connect does

| Status | In H-Connect |
|---|---|
| `APPROVED` | The line is marked **Cancelled**. When every line of a PO is cancelled, the PO shows as Cancelled. The requester is notified. |
| `REJECTED` | The pending flag is cleared and the line returns to normal. The requester sees the ERP's `Remark` as the rejection reason. |

### H-Connect's reply

```json
{
  "ok": true,
  "RequestId": "HC-CXL-20261213-00007",
  "applied": 3,
  "Lines": [
    { "LineId": 4821, "applied": true, "Status": "APPROVED" },
    { "LineId": 4822, "applied": true, "Status": "APPROVED" },
    { "LineId": 5310, "applied": true, "Status": "REJECTED" }
  ]
}
```

If a line cannot be applied, its entry has `"applied": false` and a `reason`, for
example `"unknown LineId"` or `"already decided"`. The other lines are still
applied. Sending the same notification twice is safe; nothing changes the second time.

| HTTP | Meaning |
|---|---|
| 200 | Processed. Check `Lines[]` for each line. |
| 401 | Wrong or missing `X-Webhook-Secret`. |
| 404 | Unknown `RequestId`. |
| 422 | Invalid body, e.g. a status other than `APPROVED` or `REJECTED`, or a rejection without a `Remark`. |

If the notification fails (no response or 5xx), retry it later. Retrying is safe.

---

## 3. Checklist for the ERP team

1. Add `POST /api/crm/PoCancelRequest` on the `CRM` controller, using the same Bearer-token auth as `GetPendingUserDesk`.
2. Store each request with its `RequestId` and the `LineId` of every line. Reply `RECEIVED`.
3. After the cancellation is approved or rejected, call `POST /api/webhooks/po-cancel-confirm` with `RequestId` and the status of each `LineId`. Every rejection needs a remark.
4. If the notification fails, retry it.
5. Send us a test company ID and test PO numbers so both teams can test end to end before go-live.
