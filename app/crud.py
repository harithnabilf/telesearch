# app/crud.py
from sqlalchemy.orm import Session
from app import models, schemas
import datetime

def get_listing_by_message_id(db: Session, message_id: int):
    return db.query(models.PropertyListing).filter(models.PropertyListing.message_id == message_id).first()

def create_listing(db: Session, message: schemas.TelegramMessage, extracted_data: schemas.PropertyListingExtractedCreate):
    db_listing = models.PropertyListing(
        message_id=message.id,
        telegram_chat_id=message.chat_id,
        telegram_sender_id=message.sender_id,
        telegram_message_text=message.text,
        telegram_message_date=message.date,
        telegram_edit_date=message.edit_date,
        telegram_chat_title=message.telegram_chat_title, # Added
        listing_type=extracted_data.listing_type,
        availability_status=extracted_data.availability_status,
        lot_type_floor_range=extracted_data.lot_type_floor_range,
        property_type=extracted_data.property_type,
        location=extracted_data.location,
        price=extracted_data.price,
        tenure=extracted_data.tenure,
        bedroom=extracted_data.bedroom,
        bathroom=extracted_data.bathroom,
        built_up_sqft=extracted_data.built_up_sqft,
        land_sqft=extracted_data.land_sqft,
        land_title=extracted_data.land_title,
        contact_name=extracted_data.contact_name,
        contact_number=extracted_data.contact_number,
        raw_ai_response=extracted_data.raw_ai_response
    )
    db.add(db_listing)
    db.commit()
    db.refresh(db_listing)
    return db_listing

def update_listing(db: Session, db_listing: models.PropertyListing, message: schemas.TelegramMessage, extracted_data: schemas.PropertyListingExtractedUpdate):
    db_listing.telegram_message_text = message.text
    db_listing.telegram_message_date = message.date
    db_listing.telegram_edit_date = message.edit_date
    db_listing.telegram_chat_title = message.telegram_chat_title # Added
    
    db_listing.listing_type = extracted_data.listing_type
    db_listing.availability_status = extracted_data.availability_status
    db_listing.lot_type_floor_range = extracted_data.lot_type_floor_range
    db_listing.property_type = extracted_data.property_type
    db_listing.location = extracted_data.location
    db_listing.price = extracted_data.price
    db_listing.tenure = extracted_data.tenure
    db_listing.bedroom = extracted_data.bedroom
    db_listing.bathroom = extracted_data.bathroom
    db_listing.built_up_sqft = extracted_data.built_up_sqft
    db_listing.land_sqft = extracted_data.land_sqft
    db_listing.land_title = extracted_data.land_title
    db_listing.contact_name = extracted_data.contact_name
    db_listing.contact_number = extracted_data.contact_number
    db_listing.raw_ai_response = extracted_data.raw_ai_response
    db_listing.updated_at = datetime.datetime.utcnow()
    
    db.commit()
    db.refresh(db_listing)
    return db_listing

def get_all_listings(db: Session, skip: int = 0, limit: int = 100):
    return db.query(models.PropertyListing).offset(skip).limit(limit).all()