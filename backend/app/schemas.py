from typing import Literal, Optional
from pydantic import BaseModel, Field


# --- Auth & Users ---
class SetupRequest(BaseModel):
    username: str = Field(min_length=2, max_length=50)
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=50)
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=6, max_length=128)
    role: Literal["admin", "member"] = "member"


class UserUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    role: Optional[Literal["admin", "member"]] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)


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
