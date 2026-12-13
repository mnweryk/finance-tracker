import pytest
from decimal import Decimal
from unittest.mock import Mock, patch

from google_sheets_data.config import GoogleSheetsConfig
from google_sheets_data.holdings_parser import GoogleSheetsHoldingParser


@pytest.mark.parametrize(
    "input, expected",
    [
        (
            [
                "Hermione", "", "Total Value", "10\xa0000,00 zł",
                "Ron", "", "Total Value", "15,00 zł",
                "Harry", "", "Total Value", "5\xa0300,00 zł",
            ],
            ["Hermione", "Ron", "Harry"],
        ),
        (
            ["Voldi", "total_value", "666"],
            ["Voldi"],
        ),
    ],
)
def test_portfolios(input, expected):
    assert GoogleSheetsHoldingParser.get_portfolios(input) == expected


def test_parse_row():
    """Test parsing asset data for each portfolio block."""
    parser = object.__new__(GoogleSheetsHoldingParser)
    worksheet = "Hogwarts Holdings"
    row = [
        "Daily Prophet", "DP", " Galleons ", "2,5", "Gringotts", "GRI", "Knuts", "600%",
    ]
    portfolios = ["Harry's Wallet", "Hermione's"]
    column_mapping = {"Name": 0, "Ticker": 1, "Currency": 2, "Quantity": 3}

    dtos = parser.parse_row(worksheet, row, portfolios, 4, column_mapping)

    assert len(dtos) == 2
    assert dtos[0].portfolio_name == "Harry's Wallet"
    assert dtos[0].name == "Daily Prophet"
    assert dtos[0].ticker == "DP"
    assert dtos[0].currency == "Galleons"
    assert dtos[0].quantity == Decimal("2.5")
    assert dtos[1].portfolio_name == "Hermione's"
    assert dtos[1].name == "Gringotts"
    assert dtos[1].ticker == "GRI"
    assert dtos[1].quantity == Decimal("6")

    assert dtos[0].asset_type == dtos[1].asset_type == worksheet


def test_create_dtos():
    """Test creating DTOs from the configured worksheet."""
    config = GoogleSheetsConfig(
        credentials_path="road/to/hogwarts/credentials.json",
        spreadsheet_id="hogwarts_spreadsheet_id",
        worksheets=["Hogwarts Holdings"],
    )
    fetcher = Mock()
    fetcher.fetch_worksheet.return_value = [
        ["Hogwarts Holdings"],
        ["Harry's Wallet", "", "Total Value", "100", "Hermione's", "", "Total Value", "250"],
        ["Name", "Ticker", "Currency", "Quantity", "Name", "Ticker", "Currency", "Quantity"],
        ["Daily Prophet", "DP", "Galleons", "2", "Gringotts", "GRI", "Knuts", "600"],
        ["Weasleys' Wizard Wheezes", "WWW", "Galleons", "1000"]
    ]

    with patch(
        "google_sheets_data.holdings_parser.GoogleSheetsFetcher",
        return_value=fetcher,
    ) as fetcher_class:
        parser = GoogleSheetsHoldingParser(config)

    assert len(parser.spreadsheet_dto) == 3

    assert parser.spreadsheet_dto[0].portfolio_name == "Harry's Wallet"
    assert parser.spreadsheet_dto[0].name == "Daily Prophet"

    assert parser.spreadsheet_dto[1].portfolio_name == "Hermione's"
    assert parser.spreadsheet_dto[1].name == "Gringotts"

    assert parser.spreadsheet_dto[2].portfolio_name == "Harry's Wallet"
    assert parser.spreadsheet_dto[2].name == "Weasleys' Wizard Wheezes"

SHEET = "Synthetic holdings"
TOTALS = ["Sample A", "", "Total Value", "17"]
TWO_TOTALS = TOTALS + ["Sample B", "", "Total Value", "4"]
HEADERS = ["Name", "Ticker", "Currency", "Quantity"]
STOCK = ["Fictional stock", "FIC", "USD"]


def _parse_sheet(totals, headers, *rows):
    config = GoogleSheetsConfig("unused-key.json", "fictional-id", [SHEET])
    with patch("google_sheets_data.holdings_parser.GoogleSheetsFetcher") as fetcher:
        fetcher.return_value.fetch_worksheet.return_value = [[SHEET], totals, headers, *rows]
        return GoogleSheetsHoldingParser(config).spreadsheet_dto


@pytest.mark.parametrize(
    "rows, position",
    [
        ([], "row 2"),
        ([[SHEET], TOTALS], "row 3"),
    ],
)
def test_missing_sheet_rows_report_worksheet_and_position(rows, position):
    config = GoogleSheetsConfig("unused-key.json", "fictional-id", [SHEET])
    with patch("google_sheets_data.holdings_parser.GoogleSheetsFetcher") as fetcher:
        fetcher.return_value.fetch_worksheet.return_value = rows
        with pytest.raises(ValueError) as error:
            GoogleSheetsHoldingParser(config)

    assert SHEET in str(error.value)
    assert position in str(error.value)


@pytest.mark.parametrize(
    "totals, headers, position",
    [
        ([], HEADERS, "row 2, column 1"),
        (["  "], HEADERS, "row 2, column 1"),
        (TOTALS + ["", "", "Total Value", "4"], HEADERS * 2, "row 2, column 5"),
        (TOTALS, HEADERS * 2, "row 2, column 5"),
        (TOTALS + ["", "", "Total Value", "4"], HEADERS + ["Notes"], "row 2, column 5"),
        (TOTALS, ["Ticker", "Currency", "Quantity"], "row 3, column 1"),
        (TOTALS, ["Name", "Ticker", "Currency", ""], "row 3, column 1"),
        (TWO_TOTALS, HEADERS + ["Name", "Ticker", "Currency", ""], "row 3, column 5"),
        (TWO_TOTALS, HEADERS, "row 3, column 5"),
        (TOTALS, ["Name", "Ticker", "Quantity", "Quantity"], "row 3, column 4"),
    ],
)
def test_invalid_portfolio_layout_reports_position_without_cell_values(totals, headers, position):
    with pytest.raises(ValueError) as error:
        _parse_sheet(totals, headers, STOCK + ["17", "Fictional bond", "BND", "USD", "4"])

    message = str(error.value)
    assert SHEET in message
    assert position in message
    assert "Fictional stock" not in message
    assert "Fictional bond" not in message
    assert "Sample A" not in message
    assert "Sample B" not in message


def test_each_portfolio_uses_its_own_headers():
    holdings = _parse_sheet(
        TWO_TOTALS,
        HEADERS + ["Quantity", "Name", "Currency"],
        STOCK + ["17", "4", "Fictional bond", "USD"],
    )

    assert [(dto.portfolio_name, dto.name, dto.quantity, dto.currency, dto.ticker) for dto in holdings] == [
        ("Sample A", "Fictional stock", Decimal("17"), "USD", "FIC"),
        ("Sample B", "Fictional bond", Decimal("4"), "USD", None),
    ]


def test_empty_sheet_with_valid_layout_accepts_padding():
    assert _parse_sheet(TOTALS, HEADERS) == []
    assert _parse_sheet(TOTALS + [" ", ""], HEADERS + ["", "Notes"], [""] * 6) == []


@pytest.mark.parametrize("quantity_cells", [[], [""], ["0"], ["not numeric"]])
def test_blank_and_invalid_quantity_fallback_survives_padding(quantity_cells):
    holdings = _parse_sheet(TOTALS, HEADERS, STOCK + quantity_cells)

    assert len(holdings) == 1
    assert holdings[0].quantity == Decimal("0")


def test_optional_trailing_block_and_quantity_padding_are_equivalent():
    named_first = STOCK + ["17"]
    named_second_without_quantity = named_first + ["Fictional bond", "BND", "USD"]

    assert _parse_sheet(TWO_TOTALS, HEADERS * 2, named_first) == _parse_sheet(
        TWO_TOTALS, HEADERS * 2, named_first + [""] * 4
    )
    holdings = _parse_sheet(TWO_TOTALS, HEADERS * 2, named_second_without_quantity)
    assert holdings == _parse_sheet(TWO_TOTALS, HEADERS * 2, named_second_without_quantity + [""])
    assert [dto.quantity for dto in holdings] == [Decimal("17"), Decimal("0")]


@pytest.mark.parametrize(
    "totals, headers, row",
    [
        (["Sample A", "Total Value", "17"], HEADERS, STOCK + ["17"]),
        (["Sample A", "Total Value", "17", ""], HEADERS, STOCK + ["17"]),
        (
            ["Sample A", "Total Value", "17", "", ""],
            ["Ticker", "Currency", "Quantity", "Name", ""],
            ["FIC", "USD", "17", "Fictional stock", ""],
        ),
    ],
)
def test_single_portfolio_can_have_columns_after_its_total(totals, headers, row):
    holding, = _parse_sheet(totals, headers, row)

    assert (holding.portfolio_name, holding.name, holding.ticker, holding.currency, holding.quantity) == (
        "Sample A", "Fictional stock", "FIC", "USD", Decimal("17")
    )


def test_last_named_portfolio_can_have_columns_after_its_total():
    totals = TOTALS + ["Sample B", "Total Value", "4", ""]
    holdings = _parse_sheet(totals, HEADERS * 2, STOCK + ["17", "Fictional bond", "BND", "USD", "4"])

    assert [(holding.portfolio_name, holding.quantity) for holding in holdings] == [
        ("Sample A", Decimal("17")), ("Sample B", Decimal("4"))
    ]
