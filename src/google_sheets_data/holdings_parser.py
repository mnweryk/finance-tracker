from decimal import Decimal, InvalidOperation

from .config import GoogleSheetsConfig
from .fetcher import GoogleSheetsFetcher
from .row_dto import GoogleSheetsRowDTO


class AssetAttributes:
    """Column names expected in each worksheet asset block."""

    NAME = "Name"
    TICKER = "Ticker"
    CURRENCY = "Currency"
    QUANTITY = "Quantity"


class GoogleSheetsHoldingParser:
    """Parse Google Sheets worksheets into holding DTOs."""

    def __init__(self, config: GoogleSheetsConfig) -> None:
        """Create a parser and eagerly load all configured worksheet DTOs.

        Args:
            config: Google Sheets credentials, spreadsheet, and worksheet configuration.

        Raises:
            Exceptions raised while authenticating, fetching worksheets, or parsing data.
        """
        self.config: GoogleSheetsConfig = config
        self.spreadsheet_dto: list[GoogleSheetsRowDTO] = self.create_dtos()

    def create_dtos(self) -> list[GoogleSheetsRowDTO]:
        """Create DTOs for each configured worksheet.

        Worksheets are expected to contain portfolio totals at index 1, column headers
        at index 2, and asset rows from index 3 onward. Rows without an asset name are
        skipped, and invalid quantities are converted to zero.

        Raises:
            ValueError: A worksheet is missing required rows, names, or headers.
        """
        dtos: list[GoogleSheetsRowDTO] = []
        for worksheet in self.config.worksheets:
            raw_data = GoogleSheetsFetcher(self.config.credentials_path, self.config.spreadsheet_id).fetch_worksheet(worksheet)
            if len(raw_data) < 2:
                raise ValueError(f"Worksheet {worksheet!r}, row 2: missing portfolio totals row")
            if len(raw_data) < 3:
                raise ValueError(f"Worksheet {worksheet!r}, row 3: missing asset header row")

            blocks = self._portfolio_layout(worksheet, raw_data[1], raw_data[2])
            for row in raw_data[3:]:
                for start, end, portfolio, columns in blocks:
                    dtos.extend(self.parse_row(worksheet, row[start:end], [portfolio], end - start, columns))

        return dtos

    @staticmethod
    def _portfolio_starts(totals: list[str]) -> list[int]:
        """Find portfolio starts using the name after each total label and value."""
        starts = [0]
        for index, cell in enumerate(totals):
            if index != starts[-1] and cell == "Total Value":
                starts.append(index + 2)
        return starts

    @staticmethod
    def get_portfolios(raw_data: list[str]) -> list[str]:
        """Extract the portfolio names present in a worksheet totals row."""
        portfolios = [raw_data[0]]
        for start in GoogleSheetsHoldingParser._portfolio_starts(raw_data)[1:]:
            if start < len(raw_data) and raw_data[start]:
                portfolios.append(raw_data[start])
        return portfolios

    def _portfolio_layout(
        self, worksheet: str, totals: list[str], header_row: list[str]
    ) -> list[tuple[int, int, str, dict[str, int]]]:
        required = (AssetAttributes.NAME, AssetAttributes.QUANTITY)
        known_headers = (*required, AssetAttributes.TICKER, AssetAttributes.CURRENCY)
        headers = []
        for index, cell in enumerate(header_row):
            if not isinstance(cell, str):
                raise ValueError(f"Worksheet {worksheet!r}, row 3, column {index + 1}: expected a text header")
            headers.append(cell.strip())

        starts = self._portfolio_starts(totals)
        last_header = max((index for index, name in enumerate(headers) if name in known_headers), default=0)

        # A final Total Value marker can be followed by padded blank cells.
        # Keep candidates through the last named portfolio or recognized header.
        while len(starts) > 1:
            start = starts[-1]
            name = totals[start] if start < len(totals) else ""
            if start <= last_header or (isinstance(name, str) and name.strip()):
                break
            starts.pop()

        blocks = []
        for start, end in zip(starts, [*starts[1:], len(headers)]):
            portfolio = totals[start] if start < len(totals) else ""
            if not isinstance(portfolio, str) or not portfolio.strip():
                raise ValueError(f"Worksheet {worksheet!r}, row 2, column {start + 1}: missing portfolio name")

            columns = {}
            for offset, name in enumerate(headers[start:end]):
                if name in known_headers:
                    if name in columns:
                        raise ValueError(
                            f"Worksheet {worksheet!r}, row 3, column {start + offset + 1}: duplicate {name} header"
                        )
                    columns[name] = offset

            for name in required:
                if name not in columns:
                    raise ValueError(f"Worksheet {worksheet!r}, row 3, column {start + 1}: missing {name} header")
            blocks.append((start, end, portfolio, columns))

        return blocks

    def parse_row(self, worksheet: str, row: list[str], portfolios: list[str], step: int, column_mapping: dict[str, int],) -> list[GoogleSheetsRowDTO]:
        """Parse one worksheet row into one DTO per populated portfolio block.

        Args:
            worksheet: Worksheet name stored in each DTO as ``asset_type``.
            row: Cell values from one worksheet row.
            portfolios: Portfolio names corresponding to column blocks in the row.
            step: Number of columns in each portfolio block.
            column_mapping: Column names mapped to indices within a block.

        Returns:
            list[GoogleSheetsRowDTO]: DTOs for non-empty asset names. Invalid or missing
                quantities are represented by ``Decimal("0")``.
        """
        dtos: list[GoogleSheetsRowDTO] = []

        for i, portfolio in enumerate(portfolios):
            start = i * step
            portfolio_data = row[start : start + step]

            name_idx = column_mapping.get(AssetAttributes.NAME)
            if name_idx is None or name_idx >= len(portfolio_data):
                continue

            name = portfolio_data[name_idx].strip() if portfolio_data[name_idx] else ""
            if not name:
                continue

            qty_idx = column_mapping.get(AssetAttributes.QUANTITY)
            qty_raw = portfolio_data[qty_idx] if qty_idx is not None and qty_idx < len(portfolio_data) else "0"

            curr_idx = column_mapping.get(AssetAttributes.CURRENCY)
            curr = portfolio_data[curr_idx].strip() if curr_idx is not None and curr_idx < len(portfolio_data) and portfolio_data[curr_idx] else ""

            ticker = None
            if AssetAttributes.TICKER in column_mapping:
                ticker_idx = column_mapping[AssetAttributes.TICKER]
                if ticker_idx < len(portfolio_data) and portfolio_data[ticker_idx]:
                    ticker = portfolio_data[ticker_idx].strip()

            try:
                if "%" in qty_raw:
                    qty = Decimal(qty_raw.replace("\xa0", "").replace(" ", "").replace(",", ".").replace("%", "")) / Decimal("100")
                else:
                    qty = Decimal(qty_raw.replace("\xa0", "").replace(" ", "").replace(",", "."))
            except (ValueError, InvalidOperation):
                qty = Decimal("0")

            dtos.append(GoogleSheetsRowDTO(
                asset_type=worksheet,
                portfolio_name=portfolio,
                name=name,
                quantity=qty,
                currency=curr,
                ticker=ticker
            ))

        return dtos

