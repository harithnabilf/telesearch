# app/schemas.py
from pydantic import BaseModel, Field
from typing import Optional, List
import datetime

class TelegramMessage(BaseModel):
    id: int
    chat_id: int # This will store the positive short ID for linking
    sender_id: int
    text: str
    date: datetime.datetime
    edit_date: Optional[datetime.datetime] = None
    telegram_chat_title: Optional[str] = None # Added for chat title

    class Config:
        arbitrary_types_allowed = True

class PropertyListingBase(BaseModel):
    listing_type: str = Field(default="N/A") # Kept for data model, removed from display
    availability_status: str = Field(default="Available")
    lot_type_floor_range: Optional[str] = Field(default="N/A")
    property_type: str = Field(default="N/A")
    location: str = Field(default="N/A")
    price: Optional[float] = Field(default=0)
    tenure: Optional[str] = Field(default="N/A")
    bedroom: Optional[int] = Field(default=0)
    bathroom: Optional[int] = Field(default=0)
    built_up_sqft: Optional[int] = Field(default=0)
    land_sqft: Optional[int] = Field(default=0)
    land_title: Optional[str] = Field(default="N/A")
    contact_name: Optional[str] = Field(default="N/A")
    contact_number: Optional[str] = Field(default="N/A")

class PropertyListingExtractedCreate(PropertyListingBase):
    raw_ai_response: Optional[str] = None

class PropertyListingExtractedUpdate(PropertyListingBase):
    raw_ai_response: Optional[str] = None

class PropertyListingInDB(PropertyListingBase):
    id: int
    message_id: int
    telegram_chat_id: int # Positive short ID
    telegram_sender_id: int
    telegram_message_text: str
    telegram_message_date: datetime.datetime
    telegram_edit_date: Optional[datetime.datetime] = None
    telegram_chat_title: Optional[str] = None # Added for chat title
    created_at: datetime.datetime
    updated_at: datetime.datetime

    class Config:
        from_attributes = True

class SearchResultItem(PropertyListingInDB):
    pass

class SearchResponse(BaseModel):
    query: str
    # results: List[SearchResultItem] # Will be replaced by available/unavailable
    available_listings: List[SearchResultItem]
    unavailable_listings: List[SearchResultItem]
    total_messages_fetched: int
    messages_after_deduplication: int
    messages_after_filtering: int
    ai_processed_new: int
    ai_processed_updated: int
    db_skipped_unchanged: int
    db_skipped_failed_ai: int
    messages_filtered_post_ai_relevance: int
    total_relevant_results: int # Combined count of available and unavailable
    estimated_telegram_api_search_duration_seconds: float
    estimated_ai_processing_time_seconds: float
    total_processing_time_seconds: float