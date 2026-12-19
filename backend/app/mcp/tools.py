"""MCP tools. Each one validates its arguments with a Pydantic model and calls the shared services."""

import sqlite3
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal, Optional, Union

from pydantic import BaseModel, Field

from app.mcp.oauth import SCOPE_READ, SCOPE_WRITE
from app.schemas import InboxLineDecision, ItemCondition, ItemCreate, ItemType, ItemUpdate, LoanCreate
from app.services import inbox as inbox_service
from app.services import items as item_service
from app.services import loans as loan_service
from app.services import locations as location_service
from app.services.search import search_all

Result = Union[dict[str, Any], list[Any]]
Handler = Callable[[sqlite3.Connection, Any, dict[str, Any]], Union[Result, Awaitable[Result]]]

# Fields an assistant needs; photo paths and FTS internals add tokens and nothing else.
ITEM_FIELDS = (
    "id", "item_type", "name", "brand", "model", "serial_number", "barcode", "location_id",
    "location_path", "quantity", "unit", "min_quantity", "condition", "purchase_date",
    "purchase_price", "warranty_until", "notes", "is_loaned", "active_loan", "is_low_stock",
)


def _item(d: dict[str, Any]) -> dict[str, Any]:
    out = {k: d.get(k) for k in ITEM_FIELDS if d.get(k) is not None}
    out["tags"] = [t["name"] for t in d.get("tags", [])]
    for extra in ("loans", "stock_movements"):
        if extra in d:
            out[extra] = d[extra]
    return out


@dataclass
class Tool:
    name: str
    title: str
    description: str
    args: type[BaseModel]
    handler: Handler
    scope: str = SCOPE_READ
    destructive: bool = False

    def definition(self) -> dict[str, Any]:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": schema,
            "annotations": {
                "title": self.title,
                "readOnlyHint": self.scope == SCOPE_READ,
                "destructiveHint": self.destructive,
                "idempotentHint": self.scope == SCOPE_READ,
                "openWorldHint": False,
            },
        }


class NoArgs(BaseModel):
    pass


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200, description="Texto libre: nombre, marca, modelo, código o ubicación. Tolera errores de tipeo.")
    limit: int = Field(default=10, ge=1, le=50)


class ItemIdArgs(BaseModel):
    item_id: int


class LocationContentsArgs(BaseModel):
    location_id: Optional[int] = None
    short_code: Optional[str] = Field(default=None, description="Código corto del tag NFC/QR")


class ListLoansArgs(BaseModel):
    active_only: bool = True


class InboxListArgs(BaseModel):
    status: Literal["pending", "imported", "ignored", "error"] = "pending"


class CreateItemArgs(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    item_type: ItemType = Field(default="asset", description="asset = herramienta/equipo; consumable = se gasta")
    brand: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    barcode: Optional[str] = None
    location_id: Optional[int] = Field(default=None, description="Usa list_locations para obtener el id")
    quantity: float = Field(default=1, ge=0)
    unit: str = "unid"
    min_quantity: Optional[float] = Field(default=None, ge=0, description="Bajo este stock entra a la lista de compras")
    condition: ItemCondition = "bueno"
    purchase_date: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    purchase_price: Optional[float] = Field(default=None, ge=0, description="CLP")
    warranty_until: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    notes: Optional[str] = None


class UpdateItemArgs(BaseModel):
    item_id: int
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    item_type: Optional[ItemType] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    barcode: Optional[str] = None
    unit: Optional[str] = None
    min_quantity: Optional[float] = Field(default=None, ge=0)
    condition: Optional[ItemCondition] = None
    purchase_date: Optional[str] = None
    purchase_price: Optional[float] = Field(default=None, ge=0)
    warranty_until: Optional[str] = None
    notes: Optional[str] = None


class AdjustStockArgs(BaseModel):
    item_id: int
    delta: float = Field(description="Positivo para reponer, negativo para consumir")
    reason: Literal["uso", "reposicion", "ajuste"] = "ajuste"


class MoveItemsArgs(BaseModel):
    item_ids: list[int] = Field(min_length=1, max_length=200)
    location_id: Optional[int] = Field(description="Destino; null deja los ítems sin ubicación")


class CreateLoanArgs(BaseModel):
    item_id: int
    borrower_name: str = Field(min_length=1, max_length=120)
    quantity: float = Field(default=1, gt=0)
    due_date: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    notes: Optional[str] = None


class ReturnLoanArgs(BaseModel):
    loan_id: int
    notes: Optional[str] = None


class ImportInboxArgs(BaseModel):
    purchase_id: int
    lines: list[InboxLineDecision] = Field(
        min_length=1,
        description="Una decisión por línea: create (ítem nuevo), add (sumar stock a item_id o al ítem sugerido) o discard",
    )


def _search(db, a: SearchArgs, _):
    res = search_all(db, a.query, a.limit)
    return {
        "items": [_item(i) for i in res["items"]],
        "locations": [
            {k: loc[k] for k in ("id", "name", "kind", "short_code", "full_path", "total_item_count")}
            for loc in res["locations"]
        ],
    }


def _location_contents(db, a: LocationContentsArgs, _):
    if a.short_code:
        loc = location_service.location_by_code(db, a.short_code)
    elif a.location_id is not None:
        loc = location_service.location_detail(db, a.location_id)
    else:
        raise ValueError("Indica location_id o short_code")
    return {
        "id": loc["id"],
        "name": loc["name"],
        "full_path": loc["full_path"],
        "children": [{"id": c["id"], "name": c["name"], "total_item_count": c["total_item_count"]} for c in loc["children"]],
        "items": [{k: i.get(k) for k in ("id", "name", "brand", "quantity", "unit", "is_loaned")} for i in loc["items"]],
    }


def _list_locations(db, _a, _u):
    return [
        {k: loc[k] for k in ("id", "parent_id", "name", "kind", "short_code", "full_path", "total_item_count")}
        for loc in location_service.list_locations(db)
    ]


def _stats(db, _a, _u):
    from app.routers.stats import compute_stats

    stats = compute_stats(db)
    stats.pop("backup", None)
    return stats


def _create_item(db, a: CreateItemArgs, user):
    return _item(item_service.create_item(db, ItemCreate(**a.model_dump()), user["id"]))


def _update_item(db, a: UpdateItemArgs, _):
    fields = a.model_dump(exclude={"item_id"}, exclude_none=True)
    return _item(item_service.update_item(db, a.item_id, ItemUpdate(**fields)))


def _move_items(db, a: MoveItemsArgs, _):
    return {"moved": item_service.move_items(db, a.item_ids, a.location_id)}


def _import_inbox(db, a: ImportInboxArgs, user):
    from app.schemas import InboxImportRequest

    return inbox_service.import_purchase(db, a.purchase_id, InboxImportRequest(lines=a.lines), user["id"])


TOOLS: list[Tool] = [
    Tool("search_items", "Buscar en el inventario",
         "Busca ítems y ubicaciones por nombre, marca, modelo, código o nota. Devuelve dónde está cada ítem y su stock.",
         SearchArgs, _search),
    Tool("get_item", "Ver ficha de un ítem",
         "Ficha completa de un ítem, con préstamos y últimos movimientos de stock.",
         ItemIdArgs, lambda db, a, _: _item(item_service.get_item_detail(db, a.item_id))),
    Tool("list_locations", "Listar ubicaciones",
         "Todas las ubicaciones (habitación → mueble → caja) con su ruta completa y cantidad de ítems.",
         NoArgs, _list_locations),
    Tool("get_location_contents", "Ver contenido de una ubicación",
         "Ítems y sub-ubicaciones directas de una ubicación, por id o por el código corto del tag NFC/QR.",
         LocationContentsArgs, _location_contents),
    Tool("shopping_list", "Lista de compras",
         "Consumibles con stock igual o bajo su mínimo.",
         NoArgs, lambda db, _a, _u: [_item(i) for i in item_service.shopping_list(db)]),
    Tool("list_loans", "Listar préstamos",
         "Préstamos de herramientas, con quién las tiene y si están atrasados.",
         ListLoansArgs, lambda db, a, _: loan_service.list_loans(db, a.active_only)),
    Tool("inventory_stats", "Resumen del inventario",
         "Totales, stock bajo, préstamos activos y garantías por vencer en 60 días.",
         NoArgs, _stats),
    Tool("list_inbox_purchases", "Compras detectadas en el correo",
         "Compras leídas desde el correo que esperan revisión, con sus productos y el ítem existente sugerido.",
         InboxListArgs, lambda db, a, _: inbox_service.list_purchases(db, a.status)),
    Tool("create_item", "Crear ítem", "Agrega un ítem nuevo al inventario.",
         CreateItemArgs, _create_item, scope=SCOPE_WRITE),
    Tool("update_item", "Editar ítem", "Cambia campos de un ítem. Solo se modifican los campos enviados.",
         UpdateItemArgs, _update_item, scope=SCOPE_WRITE),
    Tool("adjust_stock", "Ajustar stock", "Suma o resta stock de un ítem y registra el movimiento.",
         AdjustStockArgs, lambda db, a, u: _item(item_service.adjust_stock(db, a.item_id, a.delta, a.reason, u["id"])),
         scope=SCOPE_WRITE),
    Tool("move_items", "Mover ítems", "Cambia la ubicación de uno o más ítems.",
         MoveItemsArgs, _move_items, scope=SCOPE_WRITE),
    Tool("create_loan", "Registrar préstamo", "Registra que alguien se llevó un ítem.",
         CreateLoanArgs, lambda db, a, u: loan_service.create_loan(db, LoanCreate(**a.model_dump()), u["id"]),
         scope=SCOPE_WRITE),
    Tool("return_loan", "Registrar devolución", "Marca un préstamo como devuelto.",
         ReturnLoanArgs, lambda db, a, _: loan_service.return_loan(db, a.loan_id, notes=a.notes), scope=SCOPE_WRITE),
    Tool("import_inbox_purchase", "Importar compra del correo",
         "Importa las líneas de una compra del correo: crear ítem, sumar stock o descartar.",
         ImportInboxArgs, _import_inbox, scope=SCOPE_WRITE),
]

TOOLS_BY_NAME = {t.name: t for t in TOOLS}
