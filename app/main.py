# app/main.py
from fastapi import FastAPI, Request, Depends, HTTPException, Form
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
import logging
import datetime
import time
import json
import asyncio # Added asyncio

from app import crud, models, schemas, telegramclient, aiextractor
from app.database import SessionLocal, engine, get_db
from app.config import settings

models.Base.metadata.create_all(bind=engine)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

app = FastAPI()

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

parsed_aliases_global = {}

@app.on_event("startup")
async def startup_event():
    logger.info("Application startup...")
    await telegramclient.connect_telegram()
    logger.info("Telegram client connected.")
    global parsed_aliases_global
    parsed_aliases_global = telegramclient._parse_aliases(settings.TELEGRAM_SEARCH_ALIASES)
    if parsed_aliases_global:
        logger.info(f"Successfully parsed TELEGRAM_SEARCH_ALIASES: {parsed_aliases_global}")
    else:
        logger.warning("TELEGRAM_SEARCH_ALIASES was empty or malformed. No aliases will be used.")


@app.get("/")
async def read_root(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request, 
        "available_listings": [], 
        "unavailable_listings": [], 
        "stats": None,
        "query": ""
    })

@app.post("/search")
async def search_properties(
    request: Request,
    location_query: str = Form(...),
    db: Session = Depends(get_db)
):
    overall_start_time = time.time()
    logger.info(f"Received search query: {location_query}")

    # Stats counters
    ai_processed_new = 0
    ai_processed_updated = 0
    db_skipped_unchanged = 0
    db_skipped_failed_ai = 0
    messages_filtered_post_ai_relevance = 0
    messages_filtered_as_not_listing = 0
    total_ai_input_tokens = 0
    total_ai_output_tokens = 0
    
    all_processed_relevant_listings: list[schemas.PropertyListingInDB] = []

    try:
        # 1. Fetch from Telegram
        filtered_messages, total_fetched, after_dedup, after_filter, tg_search_duration = \
            await telegramclient.process_telegram_search(location_query, parsed_aliases_global)
        
        logger.info(f"Processing {len(filtered_messages)} filtered messages for AI extraction and DB operations.")

        ai_processing_start_time = time.time()
        normalized_user_query_location = location_query.lower().strip()

        # Lists to hold batch processing data
        messages_needing_ai = [] 
        db_listings_map = {} # Map message_id to DB object for quick access

        # 2. First Pass: Check DB status (Serial, fast)
        for pydantic_msg in filtered_messages:
            db_listing = crud.get_listing_by_message_id(db, pydantic_msg.id)
            
            # Update Chat Title if missing
            if db_listing and not db_listing.telegram_chat_title and pydantic_msg.telegram_chat_title:
                db_listing.telegram_chat_title = pydantic_msg.telegram_chat_title
                # We'll commit later or let the update process handle it

            if db_listing:
                db_listings_map[pydantic_msg.id] = db_listing
                
                if db_listing.telegram_edit_date != pydantic_msg.edit_date:
                    logger.info(f"Message ID {pydantic_msg.id} was edited. Queuing for AI.")
                    messages_needing_ai.append((pydantic_msg, "update"))
                else:
                    # Found in DB, not edited. Use stored data immediately.
                    logger.info(f"Message ID {pydantic_msg.id} found in DB (unchanged).")
                    
                    # Check if it was marked N/A in DB
                    if db_listing.listing_type and db_listing.listing_type.upper() == "N/A":
                        messages_filtered_as_not_listing += 1
                        continue

                    extracted_listing = schemas.PropertyListingInDB.model_validate(db_listing)
                    
                    # Relevance Check
                    ai_extracted_location_normalized = extracted_listing.location.lower().strip()
                    is_relevant_location = (normalized_user_query_location in ai_extracted_location_normalized) or \
                                           (not normalized_user_query_location and ai_extracted_location_normalized != "n/a")

                    if is_relevant_location:
                        all_processed_relevant_listings.append(extracted_listing)
                        db_skipped_unchanged += 1
                    else:
                        messages_filtered_post_ai_relevance += 1
            else:
                logger.info(f"Message ID {pydantic_msg.id} not found in DB. Queuing for AI.")
                messages_needing_ai.append((pydantic_msg, "new"))

        # 3. Parallel AI Processing
        # Concurrency Limit: Allow 60 concurrent requests (adjust based on your actual RPM limits vs Burst limits)
        sem = asyncio.Semaphore(60) 

        async def process_single_ai_task(msg_tuple):
            msg, mode = msg_tuple
            async with sem:
                # Token count approximation
                in_tokens = await aiextractor.count_tokens(msg.text)
                
                # Extract
                data, raw_resp = await aiextractor.extract_property_details(
                    msg.text, 
                    user_search_location=location_query
                )
                
                out_tokens = 0
                if data and raw_resp:
                    out_tokens = await aiextractor.count_tokens(raw_resp)
                
                return {
                    "msg": msg,
                    "mode": mode,
                    "data": data,
                    "raw_resp": raw_resp,
                    "in_tokens": in_tokens,
                    "out_tokens": out_tokens
                }

        if messages_needing_ai:
            logger.info(f"Starting parallel AI extraction for {len(messages_needing_ai)} messages...")
            tasks = [process_single_ai_task(item) for item in messages_needing_ai]
            ai_results = await asyncio.gather(*tasks)
        else:
            ai_results = []

        # 4. Second Pass: Process AI Results and Update DB (Serial, to allow SQLite write locking safely)
        for res in ai_results:
            pydantic_msg = res["msg"]
            mode = res["mode"]
            data_dict = res["data"]
            raw_resp = res["raw_resp"]
            
            total_ai_input_tokens += res["in_tokens"]
            total_ai_output_tokens += res["out_tokens"]

            if not data_dict or not raw_resp:
                logger.warning(f"AI extraction failed for message ID {pydantic_msg.id}.")
                db_skipped_failed_ai += 1
                continue

            # Check if AI marked it as N/A
            current_listing_type = data_dict.get("listing_type", "N/A")
            if current_listing_type.upper() == "N/A":
                logger.info(f"Message ID {pydantic_msg.id} identified by AI as NOT a listing.")
                messages_filtered_as_not_listing += 1
                
                # If it was an update to an existing listing that is now N/A, we might want to update/delete it
                # For simplicity here, we assume if it's N/A we just don't show it. 
                # Ideally, you might update the DB to say listing_type="N/A" to prevent re-scanning.
                if mode == "update":
                    db_list = db_listings_map.get(pydantic_msg.id)
                    if db_list:
                        db.delete(db_list)
                        db.commit()
                continue

            # Pydantic Validation
            try:
                extracted_data_for_crud = schemas.PropertyListingExtractedCreate(**data_dict, raw_ai_response=raw_resp)
            except Exception as e:
                logger.error(f"Pydantic validation failed for message {pydantic_msg.id}: {e}")
                db_skipped_failed_ai += 1
                continue

            # DB Operations
            extracted_listing_to_consider = None
            if mode == "update":
                db_listing = db_listings_map.get(pydantic_msg.id)
                if db_listing:
                    updated_listing = crud.update_listing(db, db_listing, pydantic_msg, schemas.PropertyListingExtractedUpdate(**extracted_data_for_crud.model_dump()))
                    ai_processed_updated += 1
                    extracted_listing_to_consider = schemas.PropertyListingInDB.model_validate(updated_listing)
            else: # new
                new_listing = crud.create_listing(db, pydantic_msg, extracted_data_for_crud)
                ai_processed_new += 1
                extracted_listing_to_consider = schemas.PropertyListingInDB.model_validate(new_listing)

            # Post-AI Relevance Check
            if extracted_listing_to_consider:
                ai_extracted_location_normalized = extracted_listing_to_consider.location.lower().strip()
                is_relevant_location = (normalized_user_query_location in ai_extracted_location_normalized) or \
                                       (not normalized_user_query_location and ai_extracted_location_normalized != "n/a")

                if is_relevant_location:
                    all_processed_relevant_listings.append(extracted_listing_to_consider)
                else:
                    logger.info(f"Message ID {pydantic_msg.id} filtered out by post-AI relevance.")
                    messages_filtered_post_ai_relevance += 1

        
        ai_processing_duration = time.time() - ai_processing_start_time
        estimated_ai_cost_val = aiextractor.estimate_ai_cost(total_ai_input_tokens, total_ai_output_tokens)
        overall_duration = time.time() - overall_start_time

        available_listings = [res for res in all_processed_relevant_listings if res.availability_status and res.availability_status.lower() == "available"]
        unavailable_listings = [res for res in all_processed_relevant_listings if not res.availability_status or res.availability_status.lower() != "available"]
        
        available_listings.sort(key=lambda x: (x.price is None, x.price)) 
        unavailable_listings.sort(key=lambda x: x.telegram_message_date, reverse=True)

        stats = {
            "query": location_query,
            "total_messages_fetched": total_fetched,
            "messages_after_deduplication": after_dedup,
            "messages_after_filtering": after_filter,
            "messages_filtered_as_not_listing": messages_filtered_as_not_listing,
            "ai_processed_new": ai_processed_new,
            "ai_processed_updated": ai_processed_updated,
            "db_skipped_unchanged": db_skipped_unchanged,
            "db_skipped_failed_ai": db_skipped_failed_ai,
            "messages_filtered_post_ai_relevance": messages_filtered_post_ai_relevance,
            "total_relevant_results": len(all_processed_relevant_listings),
            "estimated_telegram_api_search_duration_seconds": round(tg_search_duration, 2),
            "estimated_ai_processing_time_seconds": round(ai_processing_duration, 2),
            "total_ai_input_tokens": total_ai_input_tokens,
            "total_ai_output_tokens": total_ai_output_tokens,
            "estimated_ai_cost": f"${estimated_ai_cost_val:.2f}",
            "total_processing_time_seconds": round(overall_duration, 2)
        }
        logger.info(f"Search and processing complete. Stats: {stats}")
        
        return templates.TemplateResponse("index.html", {
            "request": request,
            "available_listings": available_listings,
            "unavailable_listings": unavailable_listings,
            "stats": stats,
            "query": location_query
        })

    except Exception as e:
        logger.error(f"An error occurred during search: {e}", exc_info=True)
        return templates.TemplateResponse("index.html", {
            "request": request, 
            "available_listings": [], 
            "unavailable_listings": [],
            "stats": {"error": str(e)},
            "query": location_query
        })

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)