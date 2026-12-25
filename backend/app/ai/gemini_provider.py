import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiProvider:
    """Answers with Google Gemini, or with simple fixed replies when Gemini is not available.

    The fixed replies must never claim something they cannot know: they do not read uploaded
    files, do not see the weather, and do not know where the person is.
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or settings.GEMINI_API_KEY

    def generate_assistant_reply(
        self,
        system_prompt: str,
        user_message: str,
        mode: str = "normal",
        attachment: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if self.api_key and not settings.USE_MOCK_AI:
            model = settings.GEMINI_EXTENDED_MODEL if mode == "extended" else settings.GEMINI_LIVE_MODEL
            reply = self._ask_gemini(model, system_prompt, user_message, mode, attachment)
            if reply:
                return {
                    "reply": reply,
                    "active_model": f"Google Gemini ({model})",
                    "mode": mode,
                    "provider": "google_gemini",
                }

        return {
            "reply": self._offline_reply(system_prompt, user_message, attachment),
            "active_model": "Offline replies (no AI)",
            "mode": mode,
            "provider": "offline",
        }

    def _ask_gemini(
        self,
        model: str,
        system_prompt: str,
        user_message: str,
        mode: str,
        attachment: Optional[Dict[str, Any]],
    ) -> Optional[str]:
        parts: List[Dict[str, Any]] = []
        data_url = (attachment or {}).get("attachment_data_url") or ""
        if "base64," in data_url:
            parts.append({
                "inlineData": {
                    "mimeType": attachment.get("attachment_type") or "image/png",
                    "data": data_url.split("base64,", 1)[1],
                }
            })
        parts.append({"text": user_message or "Please look at the attached file."})

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": 4096 if mode == "extended" else 2048},
        }
        try:
            # The key goes into a header. In the address it would end up in log files.
            with httpx.Client(timeout=20.0) as client:
                response = client.post(
                    API_URL.format(model=model), json=payload, headers={"x-goog-api-key": self.api_key}
                )
            if response.status_code != 200:
                logger.warning("Gemini answered HTTP %s for %s", response.status_code, model)
                return None
            candidates = response.json().get("candidates") or [{}]
            answer = candidates[0].get("content", {}).get("parts", [])
            return "".join(part.get("text", "") for part in answer).strip() or None
        except (httpx.HTTPError, ValueError) as error:
            logger.warning("Gemini request failed for %s: %s", model, type(error).__name__)
            return None

    def _offline_reply(
        self,
        system_prompt: str,
        user_message: str,
        attachment: Optional[Dict[str, Any]] = None,
    ) -> str:
        lower_msg = (user_message or "").lower().strip()

        caregiver_match = re.search(r"Caregiver Team:\n-\s*([^\n(]+)", system_prompt)
        caregiver_name = caregiver_match.group(1).strip().split()[0] if caregiver_match else "your caregiver"

        now = datetime.now()
        current_time_str = now.strftime("%I:%M %p").lstrip("0")
        current_date_str = now.strftime("%A, %B %d")

        meds_section = re.search(r"Prescribed Active Medications:\n(.*?)\n\n", system_prompt, re.DOTALL)
        meds_text = meds_section.group(1).strip() if meds_section else ""
        active_meds = [line.strip("- ") for line in meds_text.splitlines() if line.strip().startswith("-")]
        clean_med_list = [m.split("(")[0].strip() for m in active_meds if "No active" not in m]
        clean_meds = ", ".join(clean_med_list) if clean_med_list else "your prescribed medicines"

        # 0. Files: nobody has read them, so say exactly that.
        if attachment and (attachment.get("attachment_name") or attachment.get("attachment_data_url")):
            reply = (
                f"I cannot read files right now, so I don't know what is in '{attachment.get('attachment_name') or 'your file'}'. "
                f"Please ask {caregiver_name} or your doctor to look at it with you."
            )

        # 1. Medical safety policy against diagnosis or dosage alterations
        elif any(w in lower_msg for w in ["diagnose", "diagnosis", "do i have dementia", "am i getting worse", "alzheimer"]):
            reply = (
                f"I am here to help with your daily routine and comfort, but I cannot provide medical diagnoses. "
                f"Please talk to {caregiver_name} or your doctor if you are worried."
            )
        elif any(w in lower_msg for w in ["dosage", "two pills", "double dose", "change dose", "stop taking", "change my dose"]):
            reply = (
                f"I cannot adjust medication dosages. Please check with your physician or {caregiver_name} before changing any doses."
            )

        # 2. Science, Physics & Astronomy Facts (e.g. speed of light)
        elif "speed of light" in lower_msg:
            reply = (
                "The speed of light in a vacuum is approximately 299,792 kilometers per second (or about 186,282 miles per second). "
                "Light travels so quickly that it takes only about 8 minutes and 20 seconds to travel all the way from the Sun to Earth!"
            )
        elif any(w in lower_msg for w in ["distance to the sun", "distance to sun", "how far is the sun"]):
            reply = "The Sun is approximately 93 million miles (about 150 million kilometers) away from Earth."
        elif any(w in lower_msg for w in ["distance to the moon", "distance to moon", "how far is the moon"]):
            reply = "The Moon is approximately 238,855 miles (about 384,400 kilometers) away from Earth."
        elif "gravity" in lower_msg:
            reply = "Gravity is the invisible natural force that draws objects toward the center of the Earth and holds the planets in orbit around the Sun."
        elif any(w in lower_msg for w in ["water boil", "boiling point of water"]):
            reply = "Water boils at 100 degrees Celsius, which is 212 degrees Fahrenheit at sea level."
        elif "why is the sky blue" in lower_msg:
            reply = "The sky appears blue because sunlight scatters through tiny gas molecules in the Earth's atmosphere, and blue light scatters more than other colors because it travels in shorter, smaller waves."

        # 3. Simple Math & Calculations
        elif any(re.search(pat, lower_msg) for pat in [r"\b\d+\s*[\+\-\*\/]\s*\d+\b", r"what is \d+", r"calculate \d+"]):
            math_match = re.search(r"(\d+)\s*([\+\-\*\/])\s*(\d+)", lower_msg)
            if math_match:
                n1, op, n2 = int(math_match.group(1)), math_match.group(2), int(math_match.group(3))
                val = n1 + n2 if op == "+" else n1 - n2 if op == "-" else n1 * n2 if op == "*" else (n1 // n2 if n2 != 0 else "undefined")
                reply = f"{n1} {op} {n2} equals {val}."
            else:
                reply = "I can help with simple calculations whenever you need!"

        # 4. Clock, Time and Date queries
        elif any(w in lower_msg for w in ["what time", "the time", "time is it", "clock"]):
            reply = f"It is currently {current_time_str}."
        elif any(w in lower_msg for w in ["what day", "what date", "today's date", "which day"]):
            reply = f"Today is {current_date_str}."

        # 5. Weather queries
        elif any(w in lower_msg for w in ["weather", "is it raining", "sunny", "forecast"]):
            reply = "I cannot see the weather from here. A look out of the window will tell you best."

        # 6. Medication queries
        elif any(w in lower_msg for w in ["did i take", "take my pill", "take my pills"]):
            reply = (
                "I am not sure, so please do not take another dose yet. "
                f"Look at your My Day screen, or ask {caregiver_name}."
            )
        elif any(w in lower_msg for w in ["medicine", "pills", "pill", "medication", "dose"]):
            reply = f"You have {clean_meds}. Would you like to check today's schedule?"

        # 7. Schedule / daily activities queries
        elif any(w in lower_msg for w in ["what next", "schedule", "today", "what do i do", "what should i do", "what do i have"]):
            reply = f"Your medicines are {clean_meds}. Your My Day screen shows everything that is planned for today."

        # 8. Confusion or distress queries (Naomi Feil validation therapy)
        elif any(w in lower_msg for w in ["confused", "lost", "where am i", "scared", "afraid"]):
            reply = (
                f"I am here with you. Take a slow breath. Please call {caregiver_name}, "
                "or press the red SOS button if you need help now."
            )

        # 9. Caregiver or family queries
        elif any(w in lower_msg for w in ["sarah", "caregiver", "where is", "daughter"]):
            reply = f"I don't know where {caregiver_name} is right now. You can call, and I am sure they will be glad to hear from you."

        # 10. Story or calming request
        elif any(w in lower_msg for w in ["story", "calm", "poem", "relax"]):
            reply = "Two little songbirds were resting on the lilac bush this morning, enjoying the warm golden sunshine. All is peaceful and calm."

        # 11. Polite greetings and well-being
        elif any(w in lower_msg for w in ["how are you", "how r u", "how do you do"]):
            reply = "I am doing well, thank you for asking! How are you feeling today?"
        elif any(w in lower_msg for w in ["thank you", "thanks", "thx"]):
            reply = "You are very welcome! I am always right here if you need anything."
        elif any(w in lower_msg for w in ["good morning", "morning"]):
            reply = "Good morning! It is wonderful to see you. I hope you slept peacefully."
        elif any(w in lower_msg for w in ["good evening", "good night"]):
            reply = "Good evening! Wishing you a peaceful and restful night."
        elif any(w in lower_msg for w in ["hello", "hi", "hey"]):
            reply = "Hello! I am right here listening. How can I help you today?"

        # 12. General curiosity & knowledge questions
        elif "einstein" in lower_msg:
            reply = "Albert Einstein was a renowned theoretical physicist who developed the theory of relativity, forever transforming our understanding of space, time, and the universe."
        elif "shakespeare" in lower_msg:
            reply = "William Shakespeare was a famous English poet and playwright whose timeless works include Hamlet, Romeo and Juliet, and Macbeth."
        elif any(w in lower_msg for w in ["who are you", "what are you"]):
            reply = "I am CogniCare, a computer program that helps you with your daily routines and memory exercises."
        else:
            reply = (
                "I can only give simple answers at the moment. "
                f"I can tell you the time, the date, or your medicines ({clean_meds})."
            )

        return reply
