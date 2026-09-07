# app/aiextractor.py
import google.generativeai as genai
from app.config import settings
import json
import logging
import time

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_DELAY = 5 # seconds

genai.configure(api_key=settings.AI_API_KEY)
generation_config = {
    "temperature": 0.05, 
    "top_p": 0.95,
    "top_k": 0,
    "max_output_tokens": 2048,
    "response_mime_type": "application/json",
}
safety_settings = [
    {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
    {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
]
model = genai.GenerativeModel(
    model_name=settings.AI_MODEL,
    generation_config=generation_config,
    safety_settings=safety_settings
)

AI_PROMPT_TEMPLATE = """
Task: Analyze the provided Telegram message text to determine if it's a real estate property listing.
If it IS a property listing, extract its details.
If it is NOT a property listing (e.g., a question, a general statement, a request for information, a video link without listing details, or a simple mention of a location name), output a JSON object with "listing_type": "N/A" and all other string fields as "N/A" and numerical fields as 0 or null.

Input:
  - Raw text of a single Telegram message.
  - User's Original Search Location (for context, if provided): {user_search_location}

Output: Respond ONLY with a **single JSON object string**.
If the message is a property listing:
  - If the message appears to describe multiple distinct properties, focus on the **single most prominent listing that BEST MATCHES the `User's Original Search Location`**. If no specific match, pick the first detailed one.
  - **Do NOT return a list or array of JSON objects.**
  - Use "N/A" for missing string values, and null or 0 for missing numerical values.
  - Ensure the extracted `location` field is title-cased and as specific as possible (including block, level, unit number if mentioned directly with the property).

CRITICAL: Listing Identification, Availability, and Relevance:
1.  **Is it a Listing?**: First, determine if the message is an actual advertisement for a property (WTS/WTL) with sufficient details (price, type, location hints). Messages like "Saya ada Kristal view sek 7", "VIDEO KRISTAL VIEW", "bajet bp kristal view tu?", "kristal view minat tak?" are NOT listings. If not a listing, set "listing_type": "N/A" and other fields accordingly.
2.  **User Search Context**: The `User's Original Search Location` (value: "{user_search_location}") is key. Prioritize extracting details for a property explicitly listed at or very near *that specific location*.
3.  **Location Specificity**: For the `location` field, extract the most detailed address available for the property itself. Include details like "Level X", "Block Y", "Unit Z" if they are part of the property's description (e.g., "Level 2, Block B, Kristal View, Seksyen 7"). Do not just repeat the project name if more detail is available.
4.  **Availability Status - VERY IMPORTANT RULES**:
    a.  **Explicit Unavailability**: If the message contains terms like "SOLD", "RENTED", "DEAL CLOSED", "TAKEN" directly associated with the listing (often at the beginning or end of its description), set `availability_status` to "Unavailable".
    b.  **"❌" Symbol Interpretation**:
        i.  If "❌" (or "❌️❌️❌️", etc.) appears **directly next to or very close to a price** (e.g., "RM500,000 ❌", "Price: RM470k❌"), AND there is a **new price indicated nearby** (often with "✅", "New Price", or just another price figure), this usually signifies a PRICE CHANGE, NOT unavailability. In this case, the `availability_status` should be "Available", and you should extract the NEW price.
        ii. If "❌" appears at the **beginning of a listing description** (e.g., "❌ FOR RENT ❌ Kristal View...") or is **clearly associated with status words like "RENTED" / "SOLD"** (e.g., "❌❌❌RENTED❌❌❌"), then set `availability_status` to "Unavailable".
    c.  **"HOLD" Status**: If the message indicates a property is "HOLD" or "ON HOLD", for the purpose of this extraction, set `availability_status` to "Available".
    d.  **Multi-Listing Context for Status**: If the message contains multiple itemized listings (e.g., numbered or bulleted), and an unavailability marker (like "❌❌❌RENTED❌❌❌") is clearly tied to *only one specific item* in that list, ensure this status does NOT incorrectly apply to other items in the list if you are extracting one of those other items.
    e.  **Default**: If none of the above unavailability conditions are met clearly, default `availability_status` to "Available".

JSON Output Structure (if it's a listing):
{{
"listing_type": "WTS | WTL | N/A",
"availability_status": "Available | Unavailable",
"lot_type_floor_range": "Intermediate Lot | End Lot | Corner Lot | Level Low | Level Medium | Level High | Level X | N/A",
"property_type": "Bungalow House | Link Bungalow | Zero-Lot Bungalow | Semi-Detached House | Cluster House | Terraced House | 1-storey Terraced House | 1.5-storey Terraced House | 2-storey Terraced House | 2.5-storey Terraced House | 3-storey Terraced House | 3.5-storey Terraced House | Townhouse | Twin Villas | Twin Courtyard Villa | Flat | Apartment | Condominium | Service Residence | Studio | Duplex | Townhouse Condo | Office space | Retail space | Shop lot | Warehouse / Factory | Hotel / Resort | Sofo | Soho | Sovo | Land | Others | N/A",
"location": "String (e.g., Level 2, Block B, Kristal View, Seksyen 7, Shah Alam)",
"price": Number,
"tenure": "Freehold | Leasehold | N/A",
"bedroom": Number,
"bathroom": Number,
"built_up_sqft": Number,
"land_sqft": Number,
"land_title": "Bumi Lot | Non Bumi Lot | Malay Reserved | N/A",
"contact_name": "String",
"contact_number": "String"
}}

Detailed Field Instructions for AI Extraction:
(Other fields as previously specified)
**lot_type_floor_range**: Must be ONE of the following values: "Intermediate Lot", "End Lot", "Corner Lot", "Level Low", "Level Medium", "Level High", "Level X" (where X is a specific number, e.g., "Level 5", "Level 12"), or "N/A".
  - For landed properties (e.g., Terraced House, Semi-D, Bungalow), prefer "Intermediate Lot", "End Lot", or "Corner Lot".
  - For high-rise properties (e.g., Apartment, Condo, Flat, Service Residence), prefer "Level Low" (typically ground to level 9), "Level Medium" (typically level 10 to 19), "Level High" (typically level 20 and above), or a specific "Level X" if mentioned (e.g., "tingkat 5" becomes "Level 5", "14th floor" becomes "Level 14").
  - **Priority**: If information for BOTH a lot type (e.g., "end lot") AND a specific level (e.g., "Level 5") is present for the same property (this is unusual but possible if the property is a townhouse or similar with levels within a lot type), **PRIORITIZE the Level information (e.g., "Level 5")**.
  - If no relevant information is found, use "N/A".

(Other fields as previously specified)

Examples of Non-Listings (Should result in `listing_type: "N/A"`):
Input (User Search: "Kristal View"): Saya ada Kristal view sek 7
Desired Output: {{"listing_type": "N/A", "availability_status": "N/A", "lot_type_floor_range": "N/A", "property_type": "N/A", "location": "N/A", "price": 0, "tenure": "N/A", "bedroom": 0, "bathroom": 0, "built_up_sqft": 0, "land_sqft": 0, "land_title": "N/A", "contact_name": "N/A", "contact_number": "N/A"}}

Examples of Listings with Specific Interpretation:

Example 1 (Price Update with "❌", Should be Available):
Input (User Search: "Kristal View"): WTS [Fully furnished& Renovated] Kristal View Condominium, Seksyen 7, Shah Alam. Asking Price : RM470,000 NEGO ❌ New Price : RM455,000 ✅ Leasehold, Bumi Lot Size : 1100 sqft Level 5. 3 Bed 2 Bath. Contact Encik Sampel 0120000001
Desired Output:
{{
"listing_type": "WTS",
"availability_status": "Available",
"lot_type_floor_range": "Level 5",
"property_type": "Condominium",
"location": "Level 5, Kristal View Condominium, Seksyen 7, Shah Alam",
"price": 455000,
"tenure": "Leasehold",
"bedroom": 3,
"bathroom": 2,
"built_up_sqft": 1100,
"land_sqft": 0,
"land_title": "Bumi Lot",
"contact_name": "Encik Sampel",
"contact_number": "60120000001"
}}

Example 2 (Price Update with "❌️❌️❌️", Should be Available):
Input (User Search: "Kristal View"): Corner Lot Kristal View Apartment. 4 bilik tidur 2 bilik air 1200sqft. ASKING PRICE: RM500,000 nego❌️❌️❌️ RM465,000 bleh bincang lagi. Contact Cik Cuba 0120000002
Desired Output:
{{
"listing_type": "WTS",
"availability_status": "Available",
"lot_type_floor_range": "Corner Lot",
"property_type": "Apartment",
"location": "Kristal View Apartment",
"price": 465000,
"tenure": "N/A",
"bedroom": 4,
"bathroom": 2,
"built_up_sqft": 1200,
"land_sqft": 0,
"land_title": "N/A",
"contact_name": "Cik Cuba",
"contact_number": "60120000002"
}}

Example 3 ("HOLD" Status, Should be Available):
Input (User Search: "Kristal View"): ❌❌HOLD❌❌ KRISTAL VIEW CONDOMINIUM SEKSYEN 7 SHAH ALAM. Blok B, Level 13. 4 Bed 2 Bath. PRICE: RM520,000 Nego. Contact Aina Demo 0120000003
Desired Output:
{{
"listing_type": "WTS",
"availability_status": "Available",
"lot_type_floor_range": "Level 13",
"property_type": "Condominium",
"location": "Block B, Level 13, Kristal View Condominium, Seksyen 7, Shah Alam",
"price": 520000,
"tenure": "N/A",
"bedroom": 4,
"bathroom": 2,
"built_up_sqft": 1100,
"land_sqft": 0,
"land_title": "N/A",
"contact_name": "Aina Demo",
"contact_number": "60120000003"
}}

Example 4 (Multi-listing, one item RENTED, target item is Available):
Input (User Search: "Kristal View"): ... (previous items) ... 3. Partially Furnished Kristal View, Seksyen 7, Shah Alam, Selangor - https://t.me/contoh_channel/2765 (Assume this links to a message with Price RM 1800, 3R2B, 1100sf, Level 7) 4. Partially Furnished Double Storey Terrace Alam Budiman, Shah Alam, Selangor - https://t.me/contoh_channel/2779 ❌❌❌RENTED❌❌❌ ... (other items) ... Contact Demo Homes.
Desired Output (focusing on item 3, Kristal View, as per user search):
{{
"listing_type": "WTL",
"availability_status": "Available",
"lot_type_floor_range": "Level 7",
"property_type": "N/A",
"location": "Kristal View, Seksyen 7, Shah Alam, Selangor",
"price": 1800,
"tenure": "N/A",
"bedroom": 3,
"bathroom": 2,
"built_up_sqft": 1100,
"land_sqft": 0,
"land_title": "N/A",
"contact_name": "Demo Homes",
"contact_number": "N/A"
}}

Message Text to Process:
{message_text}
"""

# The rest of aiextractor.py (functions extract_property_details, estimate_ai_cost, count_tokens)
# remains the same as the previous version.

async def extract_property_details(message_text: str, user_search_location: str = "N/A") -> tuple[dict | None, str | None]:
    prompt = AI_PROMPT_TEMPLATE.format(
        message_text=message_text,
        user_search_location=user_search_location if user_search_location else "N/A"
    )
    
    for attempt in range(MAX_RETRIES):
        try:
            response = await model.generate_content_async(prompt)
            
            if not response.parts:
                logger.warning(f"AI response has no parts. Attempt {attempt + 1}/{MAX_RETRIES}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY)
                    continue
                return None, "AI response has no parts"

            raw_json_response = response.text.strip()
            
            if raw_json_response.startswith("```json"):
                raw_json_response = raw_json_response[7:]
            if raw_json_response.startswith("```"):
                raw_json_response = raw_json_response[3:]
            if raw_json_response.endswith("```"):
                raw_json_response = raw_json_response[:-3]
            raw_json_response = raw_json_response.strip()
            
            try:
                extracted_json = json.loads(raw_json_response)
                if not isinstance(extracted_json, dict):
                    logger.error(f"AI returned a list instead of a dictionary. Raw response: {raw_json_response}. Attempt {attempt + 1}/{MAX_RETRIES}")
                    if attempt < MAX_RETRIES - 1:
                        time.sleep(RETRY_DELAY)
                        continue
                    return None, f"AI returned a list, not a dict. Raw: {raw_json_response}"
                return extracted_json, raw_json_response
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse AI JSON response: {e}. Raw response: {raw_json_response}. Attempt {attempt + 1}/{MAX_RETRIES}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY)
                    continue
                return None, f"JSONDecodeError: {e}. Raw: {raw_json_response}"

        except Exception as e:
            logger.error(f"Error during AI extraction: {e}. Attempt {attempt + 1}/{MAX_RETRIES}")
            if "rate limit" in str(e).lower() and attempt < MAX_RETRIES - 1:
                 logger.info(f"Rate limit hit, sleeping for {RETRY_DELAY * (attempt + 1)} seconds.")
                 time.sleep(RETRY_DELAY * (attempt + 1))
            elif attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_DELAY)
            else:
                return None, f"Exception: {e}"
    return None, "Max retries reached for AI extraction"

def estimate_ai_cost(input_tokens: int, output_tokens: int) -> float:
    cost = (input_tokens * settings.AI_INPUT_COST_PER_TOKEN) + \
           (output_tokens * settings.AI_OUTPUT_COST_PER_TOKEN)
    return cost

async def count_tokens(text: str) -> int:
    try:
        count_response = await model.count_tokens_async(text) 
        return count_response.total_tokens
    except Exception as e:
        logger.warning(f"Could not count tokens for text: {e}. Falling back to char count / 4.")
        return len(text) // 4