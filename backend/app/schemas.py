from datetime import date
from typing import Annotated, Literal, Optional
from pydantic import AfterValidator, BaseModel, Field, HttpUrl, field_validator


def _iso_date_or_none(value: Optional[str]) -> Optional[str]:
    """Model output is not trusted: anything that is not a real YYYY-MM-DD date becomes None."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10]).isoformat()
    except ValueError:
        return None


# --- Auth & Users ---
MIN_PASSWORD_LENGTH = 10


def _fits_bcrypt(value: str) -> str:
    if len(value.encode()) > 72:
        raise ValueError("La contraseña es demasiado larga (máximo 72 bytes)")
    return value


NewPassword = Annotated[str, Field(min_length=MIN_PASSWORD_LENGTH), AfterValidator(_fits_bcrypt)]


class SetupRequest(BaseModel):
    username: str = Field(min_length=2, max_length=50)
    display_name: str = Field(min_length=1, max_length=80)
    password: NewPassword


class LoginRequest(BaseModel):
    username: str
    password: str
    captcha_token: Optional[str] = None


class TotpLoginRequest(BaseModel):
    challenge: str
    code: str = Field(max_length=20)


class PasswordConfirmation(BaseModel):
    password: str


class TotpEnableRequest(BaseModel):
    secret: str = Field(max_length=64, description="El que entregó setup: prueba que se pasó por la contraseña")
    code: str = Field(max_length=20)


class TotpDisableRequest(BaseModel):
    password: str
    code: str = Field(max_length=20)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: NewPassword


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=50)
    display_name: str = Field(min_length=1, max_length=80)
    password: NewPassword
    role: Literal["admin", "member"] = "member"


class UserUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    role: Optional[Literal["admin", "member"]] = None
    password: Optional[NewPassword] = None


# --- Locations ---
LocationKind = Literal["room", "furniture", "box", "drawer", "shelf", "other"]


class LocationCreate(BaseModel):
    parent_id: Optional[int] = None
    name: str = Field(min_length=1, max_length=120)
    kind: LocationKind = "other"
    nfc_uid: Optional[str] = None
    description: Optional[str] = None


class LocationUpdate(BaseModel):
    parent_id: Optional[int] = None
    clear_parent: bool = False
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    kind: Optional[LocationKind] = None
    nfc_uid: Optional[str] = None
    description: Optional[str] = None


# --- Tags ---
class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    color: str = Field(default="#D97706", max_length=20)


class TagUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    color: Optional[str] = Field(default=None, max_length=20)


# --- Items ---
ItemType = Literal["asset", "consumable"]
ItemCondition = Literal["nuevo", "bueno", "usado", "reparar", "danado"]


class ItemCreate(BaseModel):
    item_type: ItemType = "asset"
    name: str = Field(min_length=1, max_length=200)
    brand: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    barcode: Optional[str] = None
    location_id: Optional[int] = None
    quantity: float = Field(default=1, ge=0)
    unit: str = Field(default="unid", max_length=20)
    min_quantity: Optional[float] = Field(default=None, ge=0)
    condition: ItemCondition = "bueno"
    purchase_date: Optional[str] = None
    purchase_price: Optional[float] = Field(default=None, ge=0)
    warranty_until: Optional[str] = None
    notes: Optional[str] = None
    tag_ids: list[int] = Field(default_factory=list)


class ItemUpdate(BaseModel):
    item_type: Optional[ItemType] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    brand: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    barcode: Optional[str] = None
    location_id: Optional[int] = None
    clear_location: bool = False
    quantity: Optional[float] = Field(default=None, ge=0)
    unit: Optional[str] = Field(default=None, max_length=20)
    min_quantity: Optional[float] = Field(default=None, ge=0)
    clear_min_quantity: bool = False
    condition: Optional[ItemCondition] = None
    purchase_date: Optional[str] = None
    purchase_price: Optional[float] = Field(default=None, ge=0)
    warranty_until: Optional[str] = None
    notes: Optional[str] = None
    tag_ids: Optional[list[int]] = None


class StockAdjustRequest(BaseModel):
    delta: float
    reason: Literal["uso", "reposicion", "ajuste"] = "ajuste"


class PhotoFromUrlRequest(BaseModel):
    url: HttpUrl
    keep_current: bool = Field(default=True, description="Guardar la foto actual como adjunto en vez de borrarla")


class BulkUpdateItemsRequest(BaseModel):
    item_ids: list[int] = Field(min_length=1)
    location_id: Optional[int] = None
    clear_location: bool = False
    add_tag_ids: list[int] = Field(default_factory=list)
    remove_tag_ids: list[int] = Field(default_factory=list)
    condition: Optional[ItemCondition] = None
    delete: bool = False


# --- Loans ---
class LoanCreate(BaseModel):
    item_id: int
    quantity: float = Field(default=1, gt=0)
    borrower_name: str = Field(min_length=1, max_length=120)
    borrower_contact: Optional[str] = None
    loaned_at: Optional[str] = None
    due_date: Optional[str] = None
    notes: Optional[str] = None


class LoanReturnRequest(BaseModel):
    returned_at: Optional[str] = None
    notes: Optional[str] = None


# --- AI capture ---
class ItemSuggestion(BaseModel):
    """What the vision model read from photos of one product. Every field is optional."""

    name: Optional[str] = Field(default=None, description="Nombre corto y genérico en español, ej. 'Taladro percutor'")
    brand: Optional[str] = None
    model: Optional[str] = Field(default=None, description="Modelo o referencia del fabricante")
    serial_number: Optional[str] = Field(default=None, description="Solo si se lee en una placa o etiqueta")
    barcode: Optional[str] = Field(default=None, description="EAN/UPC si se ve el código y sus dígitos")
    item_type: Optional[ItemType] = Field(
        default=None, description="asset = herramienta o equipo duradero; consumable = se gasta (pilas, tornillos, aceite)"
    )
    unit: Optional[str] = Field(default=None, description="unid, caja, paquete, kg, g, L, ml, m, rollo")
    quantity: Optional[float] = Field(default=None, ge=0, description="Cantidad visible o del envase")
    condition: Optional[ItemCondition] = None
    purchase_date: Optional[str] = Field(default=None, description="YYYY-MM-DD, solo si aparece en una boleta")
    purchase_price: Optional[float] = Field(default=None, ge=0, description="Precio total en CLP, solo si aparece en una boleta")
    warranty_until: Optional[str] = Field(default=None, description="YYYY-MM-DD, solo si se indica")
    notes: Optional[str] = Field(default=None, description="Especificaciones útiles: potencia, voltaje, medidas, capacidad")
    suggested_tags: list[str] = Field(default_factory=list, description="1 a 3 categorías cortas, ej. 'eléctrica', 'jardín'")
    confidence: Optional[float] = Field(default=None, ge=0, le=1)

    _dates = field_validator("purchase_date", "warranty_until", mode="before")(_iso_date_or_none)


class DetectedItem(ItemSuggestion):
    """One object found in the photos, and where."""

    photo_index: int = Field(default=0, description="Índice de la imagen donde mejor se ve, desde 0")
    box_2d: Optional[list[float]] = Field(default=None, description="[ymin, xmin, ymax, xmax] de 0 a 1000")


class CaptureResult(BaseModel):
    items: list[DetectedItem] = Field(description="Un elemento por objeto distinto")


class AiSettingsUpdate(BaseModel):
    model: Optional[str] = Field(default=None, max_length=120, description="null = el modelo del servidor")
    auto_capture: Optional[bool] = None


# --- Mail inbox ---
class PurchaseLine(BaseModel):
    name: str = Field(description="Nombre genérico del producto en español, sin la marca")
    brand: Optional[str] = None
    model: Optional[str] = None
    quantity: float = Field(default=1, gt=0)
    unit: Optional[str] = Field(default=None, description="unid, caja, paquete, kg, L...")
    unit_price: Optional[float] = Field(default=None, ge=0, description="Precio unitario en la moneda del correo")
    item_type: Optional[ItemType] = Field(
        default=None, description="asset = herramienta o equipo duradero; consumable = se gasta"
    )


class PurchaseExtraction(BaseModel):
    is_purchase: bool = Field(description="true solo si el correo confirma una compra o pedido con productos")
    merchant: Optional[str] = None
    order_id: Optional[str] = None
    purchase_date: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    currency: Optional[str] = Field(default=None, description="Código ISO, ej. CLP, USD")
    total: Optional[float] = Field(default=None, ge=0)
    items: list[PurchaseLine] = Field(default_factory=list)

    _dates = field_validator("purchase_date", mode="before")(_iso_date_or_none)


# --- Conversational refinement of an AI reading ---
class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class RefineRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class ItemRefinement(BaseModel):
    reply: str = Field(description="Una o dos frases en español: qué cambiaste o la respuesta a la pregunta")
    suggestion: ItemSuggestion


class PurchaseRefinement(BaseModel):
    reply: str = Field(description="Una o dos frases en español: qué cambiaste o la respuesta a la pregunta")
    extraction: PurchaseExtraction


InboxStatus = Literal["pending", "imported", "ignored", "error"]
InboxLineAction = Literal["create", "add", "discard"]


class InboxLineDecision(BaseModel):
    line_id: int
    action: InboxLineAction
    item_id: Optional[int] = Field(default=None, description="Ítem existente al que sumar stock (action=add)")
    location_id: Optional[int] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    item_type: Optional[ItemType] = None
    quantity: Optional[float] = Field(default=None, gt=0)


class SenderRuleUpdate(BaseModel):
    action: Literal["allow", "block"]


class InboxImportRequest(BaseModel):
    lines: list[InboxLineDecision] = Field(min_length=1)
    attach_receipt: bool = True
