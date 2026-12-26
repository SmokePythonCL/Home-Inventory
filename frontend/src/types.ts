export interface User {
  id: number;
  username: string;
  display_name: string;
  totp_enabled?: boolean;
  role: "admin" | "member";
  created_at: string;
}

export type LocationKind =
  | "room"
  | "furniture"
  | "box"
  | "drawer"
  | "shelf"
  | "other";

export interface LocationNode {
  id: number;
  parent_id: number | null;
  name: string;
  kind: LocationKind;
  short_code: string;
  nfc_uid: string | null;
  description: string | null;
  photo_path: string | null;
  full_path: string;
  direct_item_count: number;
  total_item_count: number;
  children?: LocationNode[];
}

export interface Tag {
  id: number;
  name: string;
  color: string;
  item_count?: number;
}

export type ItemType = "asset" | "consumable";
export type ItemCondition = "nuevo" | "bueno" | "usado" | "reparar" | "danado";

export interface Attachment {
  id: number;
  item_id: number;
  kind: "photo" | "receipt" | "warranty" | "manual";
  filename: string;
  file_path: string;
  mime_type: string;
  created_at: string;
}

export interface Loan {
  id: number;
  item_id: number;
  quantity: number;
  borrower_name: string;
  borrower_contact: string | null;
  loaned_by: number | null;
  loaned_by_name?: string | null;
  loaned_at: string;
  due_date: string | null;
  returned_at: string | null;
  notes: string | null;
  item_name?: string;
  item_brand?: string | null;
  item_photo_path?: string | null;
  location_path?: string | null;
  is_overdue?: boolean;
}

export interface StockMovement {
  id: number;
  item_id: number;
  delta: number;
  reason: "uso" | "reposicion" | "ajuste";
  user_id: number | null;
  user_name?: string | null;
  created_at: string;
}

export interface Item {
  id: number;
  item_type: ItemType;
  name: string;
  brand: string | null;
  model: string | null;
  serial_number: string | null;
  barcode: string | null;
  location_id: number | null;
  location_path: string | null;
  quantity: number;
  unit: string;
  min_quantity: number | null;
  condition: ItemCondition;
  purchase_date: string | null;
  purchase_price: number | null;
  warranty_until: string | null;
  photo_path: string | null;
  notes: string | null;
  tags: Tag[];
  is_loaned: boolean;
  active_loan?: { borrower_name: string; due_date: string | null } | null;
  is_low_stock: boolean;
  created_at: string;
  updated_at: string;
  attachments?: Attachment[];
  loans?: Loan[];
  stock_movements?: StockMovement[];
}

export interface StatsResponse {
  total_items: number;
  assets_count: number;
  consumables_count: number;
  locations_count: number;
  low_stock_count: number;
  active_loans_count: number;
  expiring_warranties: Array<{
    id: number;
    name: string;
    brand: string | null;
    warranty_until: string;
  }>;
  backup: {
    exists: boolean;
    filename: string;
    size_bytes: number;
    updated_at: string | null;
    age_days: number | null;
  };
  ai_enabled: boolean;
  ai_auto_capture: boolean;
  inbox_pending_count: number;
}

export interface ItemSuggestion {
  name: string | null;
  brand: string | null;
  model: string | null;
  serial_number: string | null;
  barcode: string | null;
  item_type: ItemType | null;
  unit: string | null;
  quantity: number | null;
  condition: ItemCondition | null;
  purchase_date: string | null;
  purchase_price: number | null;
  warranty_until: string | null;
  notes: string | null;
  suggested_tags: string[];
  confidence: number | null;
}

export interface AiMatches {
  suggestion: ItemSuggestion;
  tag_ids: number[];
  barcode_matches: Item[];
  similar_items: Array<{
    id: number;
    name: string;
    brand: string | null;
    model: string | null;
    quantity: number;
    unit: string;
  }>;
}

export interface AiCapturedItem extends AiMatches {
  /** Which of the files sent shows the object best. */
  photo_index: number;
  /** data: URL cut from the photo; null means use the whole photo. */
  photo: string | null;
}

export interface AiCaptureResponse {
  provider: string;
  items: AiCapturedItem[];
}

export interface AiSettingsResponse {
  enabled: boolean;
  models: Array<{ id: string; label: string }>;
  /** Why the list is empty, when it could not be fetched. */
  models_error: string | null;
  /** null = the server's default. */
  model: string | null;
  default_model: string | null;
  auto_capture: boolean;
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AiRefineResponse extends AiMatches {
  provider: string;
  reply: string;
}

export interface InboxRefineResponse {
  provider: string;
  reply: string;
  purchase: InboxPurchase;
}

export type InboxStatus = "pending" | "imported" | "ignored" | "error";

export interface InboxLine {
  id: number;
  purchase_id: number;
  position: number;
  name: string;
  brand: string | null;
  model: string | null;
  quantity: number;
  unit: string | null;
  unit_price: number | null;
  item_type: ItemType | null;
  matched_item_id: number | null;
  matched_item_name: string | null;
  matched_item_brand: string | null;
  matched_item_quantity: number | null;
  matched_item_unit: string | null;
  status: "pending" | "created" | "added" | "discarded";
  result_item_id: number | null;
}

export interface InboxPurchase {
  id: number;
  message_id: string;
  subject: string | null;
  sender: string | null;
  received_at: string | null;
  merchant: string | null;
  order_id: string | null;
  purchase_date: string | null;
  currency: string | null;
  total: number | null;
  status: InboxStatus;
  error: string | null;
  /** Address of the merchant (the quoted sender of a manual forward). Untrusted text. */
  original_sender: string | null;
  /** Why the automatic filter or the AI set it aside. */
  filter_reason: string | null;
  sender_domain: string | null;
  sender_rule: SenderAction | null;
  lines: InboxLine[];
  files: Array<{ id: number; filename: string; file_path: string; mime_type: string }>;
}

export interface MailStatus {
  enabled: boolean;
  ai_enabled: boolean;
  address: string | null;
  retention_days: number;
  last_received_at: string | null;
  last_error: string | null;
  gmail_verification: { code: string | null; url: string | null; received_at: string } | null;
  pending_count: number;
}

export type SenderAction = "allow" | "block";

export interface SenderRule {
  domain: string;
  action: SenderAction;
  source: "auto" | "manual";
  imported_count: number;
  ignored_count: number;
  updated_at: string;
}
