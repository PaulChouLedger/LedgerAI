#!/usr/bin/env python3
"""Writes the workbook of this scenario: documents/Order_Summary_Updated.xlsx.

    .venv-sim/bin/python tools/simulate/expenses/make_documents.py

What somebody keeps of what he bought: a sheet a period, as he made them. Two sheets list items with
their totals and end in a row "GRAND TOTAL"; the third lists order numbers with a cost each, two rows
that are no order, and a last row that has only the sum. **No cell says "expense", "spent" or
"purchase"**, and no sheet says which year it is of: that is what a question about "my expenses" has to
find all the same. Everything in it is made up.
"""

from pathlib import Path

import openpyxl

DOCUMENTS = Path(__file__).resolve().parent / "documents"
COLUMNS = ["Item", "Qty", "Subtotal (excl. tax)", "Tax", "Total"]

MARCH = [
    COLUMNS,
    ["Skutt KM-1018 kiln element set", 1, 212.00, 17.49, 229.49],
    ["Shimpo VL-Whisper wheel head", 1, 148.50, 12.25, 160.75],
    ["Stoneware clay, buff, 12 kg bags", 10, 139.00, 11.47, 150.47],
    ["Porcelain clay, 10 kg bags", 4, 96.00, 7.92, 103.92],
    ["Kiln shelves, cordierite, 40 cm", 6, 174.00, 14.36, 188.36],
    ["Kiln props, assorted", 24, 43.20, 3.56, 46.76],
    ["Glaze, celadon, 5 litres", 2, 71.80, 5.92, 77.72],
    ["Glaze, tenmoku, 5 litres", 1, 38.40, 3.17, 41.57],
    ["Digital pyrometer with thermocouple", 1, 89.99, 7.42, 97.41],
    ["Respirator, P3 filters", 2, 54.00, 4.46, 58.46],
    ["GRAND TOTAL", None, 1066.89, 88.02, 1154.91],
]
APRIL = [
    COLUMNS,
    ["Slab roller, table model", 1, 615.00, 50.74, 665.74],
    ["Banding wheel, cast iron", 2, 78.00, 6.44, 84.44],
    ["Wax resist, 1 litre", 3, 29.70, 2.45, 32.15],
    ["Underglaze set, twelve colours", 1, 64.50, 5.32, 69.82],
    ["GRAND TOTAL", None, None, None, 852.15],
]
MAY_JUNE = [
    ["Invoice number", "Cost"],
    ["207-4481093-6625714", 184],
    ["207-9025517-3310946", 1320],
    ["207-1178264-9054302", 276],
    ["207-6630881-2749155", 59],
    ["88140277", 412],
    ["88140391", 95],
    ["Studio rent", 300],
    ["Shipping", 85],
    [None, 2731],
]
SHEETS = {"March": MARCH, "April": APRIL, "May-June": MAY_JUNE}


def write(path: Path = DOCUMENTS / "Order_Summary_Updated.xlsx") -> Path:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, rows in SHEETS.items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


if __name__ == "__main__":
    print(write())
