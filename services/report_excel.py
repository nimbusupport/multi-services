from io import BytesIO


def text_workbook(title, headers, rows, widths, *, wrap_column=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.sheet_view.rightToLeft = True
    sheet.freeze_panes = "A2"
    for col, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(col)].width = width

    def append(index, values):
        for col, value in enumerate(values, 1):
            cell = sheet.cell(row=index, column=col, value=value)
            cell.data_type = "s"
            if cell.row == 1:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="153964")
            elif cell.column == wrap_column:
                cell.alignment = Alignment(wrap_text=True)

    append(1, headers)
    for index, row in enumerate(rows, 2):
        append(index, row)
    if sheet.max_row == 1:
        raise ValueError("No rows for this period")
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()
