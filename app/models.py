# app/models.py
from sqlalchemy import Column, Integer, String, Float, DateTime, Text
from app.database import Base
import datetime

class PropertyListing(Base):
    __tablename__ = "property_listings"

    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(Integer, unique=True, index=True)
    telegram_chat_id = Column(Integer) # Will store positive short ID
    telegram_sender_id = Column(Integer)
    telegram_message_text = Column(Text)
    telegram_message_date = Column(DateTime)
    telegram_edit_date = Column(DateTime, nullable=True)
    telegram_chat_title = Column(String, nullable=True) # Added for chat title

    listing_type = Column(String, index=True)
    availability_status = Column(String)
    lot_type_floor_range = Column(String, nullable=True)
    property_type = Column(String, index=True)
    location = Column(String, index=True)
    price = Column(Float, nullable=True)
    tenure = Column(String, nullable=True)
    bedroom = Column(Integer, nullable=True)
    bathroom = Column(Integer, nullable=True)
    built_up_sqft = Column(Integer, nullable=True)
    land_sqft = Column(Integer, nullable=True)
    land_title = Column(String, nullable=True)
    contact_name = Column(String, nullable=True)
    contact_number = Column(String, nullable=True)

    raw_ai_response = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)