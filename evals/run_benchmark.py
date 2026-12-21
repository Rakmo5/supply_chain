"""Golden Evaluation Harness CLI for doclens-ocr (Logistics + NyayaLegal packs)."""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass
from typing import Any

from dockflow_contracts.models import ExtractionRequest
from doclens_ocr.engine import DocLensEngine


@dataclass
class GoldenSample:
    name: str
    pack_name: str
    raw_text: str
    expected_doc_type: str
    expected_fields: dict[str, str]


GOLDEN_SAMPLES: list[GoldenSample] = [
    GoldenSample(
        name="bharat_steel_challan",
        pack_name="logistics",
        raw_text=(
            "DELIVERY CHALLAN\n"
            "Challan No: DC-8821\n"
            "Date: 17/12/2026\n"
            "Supplier: Bharat Steel Works Pvt Ltd\n"
            "GSTIN: 27AABCU9603R1ZN\n"
            "PO Number: 4500019283\n"
            "Vehicle No: MH-12-AB-1234\n"
            "1 MAT-ROD-10 TMT Steel Rod 10mm 500 NOS\n"
        ),
        expected_doc_type="DELIVERY_CHALLAN",
        expected_fields={
            "challan_number": "DC-8821",
            "po_number": "4500019283",
            "supplier_gstin": "27AABCU9603R1ZN",
            "vehicle_number": "MH12AB1234",
        },
    ),
    GoldenSample(
        name="eway_bill_sample",
        pack_name="logistics",
        raw_text=(
            "E-Way Bill\n"
            "E-Way Bill No: 341008921123\n"
            "From GSTIN: 27AABCU9603R1ZN\n"
            "To GSTIN: 27AAACA1234A1ZK\n"
            "Document No: DC-8821\n"
            "Vehicle No: MH12AB1234\n"
            "Total Value: 250000.00\n"
        ),
        expected_doc_type="EWAY_BILL",
        expected_fields={
            "ewb_number": "341008921123",
            "from_gstin": "27AABCU9603R1ZN",
            "document_number": "DC-8821",
            "vehicle_number": "MH12AB1234",
        },
    ),
    GoldenSample(
        name="lorry_receipt_sample",
        pack_name="logistics",
        raw_text=(
            "LORRY RECEIPT\n"
            "LR No: LR-904\n"
            "Consignor: Bharat Steel Works\n"
            "Transporter: Sahyadri Cargo\n"
            "Vehicle No: MH12AB1234\n"
        ),
        expected_doc_type="LORRY_RECEIPT",
        expected_fields={"lr_number": "LR-904", "vehicle_number": "MH12AB1234"},
    ),
    GoldenSample(
        name="nyaya_fir_sample",
        pack_name="nyaya_legal",
        raw_text=(
            "FIRST INFORMATION REPORT\n"
            "Police Station: Shivajinagar Pune\n"
            "FIR No: 0142/2026\n"
            "Offence u/s Section 318 BNS and Section 66D\n"
        ),
        expected_doc_type="FIR",
        expected_fields={"case_or_fir_number": "0142/2026"},
    ),
]


async def run_benchmark() -> dict[str, Any]:
    engine = DocLensEngine(llm_provider=None)
    total_fields = 0
    matched_fields = 0
    doc_type_hits = 0

    for sample in GOLDEN_SAMPLES:
        req = ExtractionRequest(
            pack_name=sample.pack_name,
            filename=f"{sample.name}.txt",
            mime_type="text/plain",
            content_b64=base64.b64encode(sample.raw_text.encode("utf-8")).decode("ascii"),
        )
        res = await engine.extract(req)
        if res.doc_type == sample.expected_doc_type:
            doc_type_hits += 1

        for key, expected_val in sample.expected_fields.items():
            total_fields += 1
            if str(res.structured_data.get(key, "")).strip() == expected_val:
                matched_fields += 1

    precision = round(matched_fields / max(total_fields, 1), 4)
    return {
        "samples": len(GOLDEN_SAMPLES),
        "classification_accuracy": round(doc_type_hits / len(GOLDEN_SAMPLES), 4),
        "field_exact_match_f1": precision,
        "matched_fields": matched_fields,
        "total_fields": total_fields,
    }


if __name__ == "__main__":
    report = asyncio.run(run_benchmark())
    print(json.dumps(report, indent=2))
