# app/telegramclient.py
from telethon import TelegramClient
from telethon.tl.types import Message, PeerChannel, PeerChat
from app.config import settings
from app.schemas import TelegramMessage as PydanticTelegramMessage
import logging
import time
import re
from typing import List, Dict, Tuple, Set

logger = logging.getLogger(__name__)

client = TelegramClient('telesearch_session', settings.TELEGRAM_API_ID, settings.TELEGRAM_API_HASH)

async def connect_telegram():
    if not client.is_connected():
        await client.connect()
    if not await client.is_user_authorized():
        await client.start(phone=settings.TELEGRAM_PHONE_NUMBER)
        logger.info("Telegram client started and authorized.")

def _parse_aliases(alias_string: str) -> Dict[str, List[str]]:
    aliases = {}
    if not alias_string:
        return aliases
    try:
        pairs = alias_string.split(';')
        for pair in pairs:
            if ':' not in pair:
                logger.warning(f"Malformed alias pair (missing ':'): {pair}")
                continue
            key_part, value_part = pair.split(':', 1)
            key = key_part.strip().lower()
            if not key:
                logger.warning(f"Malformed alias pair (empty key): {pair}")
                continue
            
            values = [v.strip() for v in value_part.split(',') if v.strip()]
            if not values:
                logger.warning(f"Malformed alias pair (empty values for key '{key}'): {pair}")
                continue
                
            if key in aliases:
                aliases[key].extend(values)
                aliases[key] = list(set(aliases[key])) 
            else:
                aliases[key] = values
    except Exception as e:
        logger.error(f"Error parsing alias string '{alias_string}': {e}")
        return {} 
    return aliases

async def process_telegram_search(
    query_location: str,
    alias_config: Dict[str, List[str]]
) -> Tuple[List[PydanticTelegramMessage], int, int, int, float]:
    
    start_time = time.time()
    await connect_telegram()

    search_queries: List[str] = [query_location.strip()]
    query_location_lower = query_location.lower()

    for keyword, alias_list in alias_config.items():
        if keyword in query_location_lower:
            for alias_val in alias_list:
                new_query = re.sub(re.escape(keyword), alias_val, query_location, flags=re.IGNORECASE)
                if new_query not in search_queries and new_query != query_location:
                    search_queries.append(new_query.strip())
    
    logger.info(f"Generated search queries: {search_queries}")

    all_messages_map: Dict[int, Message] = {}
    
    for current_query in search_queries:
        logger.info(f"Searching Telegram for: \"{current_query}\"")
        try:
            async for message in client.iter_messages(None, search=f'"{current_query.strip()}"', limit=None):
                if isinstance(message, Message) and message.text and message.sender_id and message.peer_id:
                    all_messages_map[message.id] = message
        except Exception as e:
            logger.error(f"Error searching for query '{current_query}': {e}")

    total_messages_fetched = len(all_messages_map)
    logger.info(f"Total unique messages fetched from all searches: {total_messages_fetched}")

    latest_messages_by_user: Dict[int, Message] = {}
    for msg_id, msg_obj in all_messages_map.items():
        sender_id = msg_obj.sender_id
        if sender_id not in latest_messages_by_user or \
           msg_obj.date > latest_messages_by_user[sender_id].date:
            latest_messages_by_user[sender_id] = msg_obj
    
    deduplicated_messages = list(latest_messages_by_user.values())
    messages_after_deduplication = len(deduplicated_messages)
    logger.info(f"Messages after deduplication (latest per user): {messages_after_deduplication}")

    filtered_messages_final: List[PydanticTelegramMessage] = []
    for msg_obj in deduplicated_messages:
        text_lower = msg_obj.text.lower()
        
        is_wtb = "wtb" in text_lower or "want to buy" in text_lower
        is_wtr = "wtr" in text_lower or "want to rent" in text_lower
        
        if is_wtb or is_wtr:
            continue

        link_count = text_lower.count("t.me/") + text_lower.count("wa.me/") + \
                       text_lower.count("wasap.my/") + text_lower.count("wa.link/")
        if link_count > 10:
            continue
            
        actual_chat_id = 0
        chat_title = None
        peer = msg_obj.peer_id
        if peer:
            if isinstance(peer, PeerChannel) and peer.channel_id:
                actual_chat_id = peer.channel_id
            elif isinstance(peer, PeerChat) and peer.chat_id:
                actual_chat_id = peer.chat_id
        
        if actual_chat_id == 0:
            logger.warning(f"Could not determine valid chat_id for message {msg_obj.id}. Peer type: {type(peer)}. Skipping.")
            continue
        
        try:
            entity = await client.get_entity(actual_chat_id) # Use actual_chat_id which is positive
            chat_title = entity.title if hasattr(entity, 'title') and entity.title else f"Chat {actual_chat_id}"
        except Exception as e:
            logger.error(f"Could not get entity title for chat_id {actual_chat_id}: {e}")
            chat_title = f"Chat {actual_chat_id}"


        pydantic_msg = PydanticTelegramMessage(
            id=msg_obj.id,
            chat_id=actual_chat_id,
            sender_id=msg_obj.sender_id if msg_obj.sender_id else 0,
            text=msg_obj.text,
            date=msg_obj.date,
            edit_date=msg_obj.edit_date,
            telegram_chat_title=chat_title # Added
        )
        filtered_messages_final.append(pydantic_msg)

    messages_after_filtering = len(filtered_messages_final)
    logger.info(f"Messages after filtering (non-WTB/WTR, link count): {messages_after_filtering}")
    
    search_duration = time.time() - start_time
    logger.info(f"Telegram search and initial processing took {search_duration:.2f} seconds.")

    return filtered_messages_final, total_messages_fetched, messages_after_deduplication, messages_after_filtering, search_duration