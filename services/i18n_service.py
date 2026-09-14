"""Simple multilingual support for chatbot prompts and messages."""

from typing import Dict

SUPPORTED_LANGUAGES = {
    "en": "English",
    "es": "Spanish",
    "hi": "Hindi",
    "ta": "Tamil",
}

_TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "welcome": "Welcome to CarePlus! Would you like to book an appointment?",
        "choose_speciality": "Please choose a speciality:",
        "unrecognized_speciality": "I didn't recognize that. Pick from: {specialities}",
        "no_doctor": "Sorry, no doctor available. Try another speciality.",
        "date_not_understood": "I couldn't understand the date. Please choose Today or Tomorrow.",
        "slot_not_understood": "I didn't catch that. Which slot works?",
        "ask_name": "Please enter your full name:",
        "ask_phone": "Please enter your phone number:",
        "confirm_or_cancel": "Confirm or Cancel?",
        "off_topic": "I can only help with clinic bookings. Would you like to continue with your appointment?",
        "booking_confirmed": "Appointment Confirmed!",
        "booking_thanks": "Thank you for choosing CarePlus Clinic.",
        "cancelled": "Thank you for connecting. Send 'hi' to restart your booking.",
        "calendar_saved": "Calendar invite saved at: {path}",
        "notifications_sent": "Notifications sent via: {channels}",
        "book_again": "Book Again",
        "book_appointment": "Book Appointment",
    },
    "es": {
        "welcome": "Bienvenido a CarePlus. Deseas reservar una cita?",
        "choose_speciality": "Por favor elige una especialidad:",
        "unrecognized_speciality": "No lo reconoci. Elige entre: {specialities}",
        "no_doctor": "No hay medico disponible. Prueba otra especialidad.",
        "date_not_understood": "No pude entender la fecha. Elige Hoy o Manana.",
        "slot_not_understood": "No entendi ese horario. Cual prefieres?",
        "ask_name": "Por favor ingresa tu nombre completo:",
        "ask_phone": "Por favor ingresa tu numero de telefono:",
        "confirm_or_cancel": "Confirmar o Cancelar?",
        "off_topic": "Solo puedo ayudar con reservas de clinica. Deseas continuar?",
        "booking_confirmed": "Cita confirmada!",
        "booking_thanks": "Gracias por elegir CarePlus Clinic.",
        "cancelled": "Gracias por contactarnos. Envia 'hi' para reiniciar.",
        "calendar_saved": "Invitacion de calendario guardada en: {path}",
        "notifications_sent": "Notificaciones enviadas por: {channels}",
        "book_again": "Reservar de nuevo",
        "book_appointment": "Reservar cita",
    },
    "hi": {
        "welcome": "CarePlus me swagat hai. Kya aap appointment book karna chahte hain?",
        "choose_speciality": "Kripya ek speciality chunen:",
        "unrecognized_speciality": "Mujhe samajh nahi aaya. Inme se chunen: {specialities}",
        "no_doctor": "Maaf kijiye, doctor uplabdh nahi hai. Dusri speciality try kijiye.",
        "date_not_understood": "Date samajh nahi aayi. Kripya Today ya Tomorrow chunen.",
        "slot_not_understood": "Slot samajh nahi aaya. Kaunsa slot theek rahega?",
        "ask_name": "Kripya apna poora naam batayein:",
        "ask_phone": "Kripya apna phone number batayein:",
        "confirm_or_cancel": "Confirm karein ya Cancel?",
        "off_topic": "Main sirf clinic booking me madad kar sakta hoon. Kya aap continue karna chahte hain?",
        "booking_confirmed": "Appointment confirm ho gaya!",
        "booking_thanks": "CarePlus Clinic chunne ke liye dhanyavad.",
        "cancelled": "Dhanyavad. Booking restart karne ke liye 'hi' bhejein.",
        "calendar_saved": "Calendar invite yahan save hua: {path}",
        "notifications_sent": "Notifications bheje gaye: {channels}",
        "book_again": "Dobara book karein",
        "book_appointment": "Appointment book karein",
    },
    "ta": {
        "welcome": "CarePlus ku varaverpu. Neengal appointment book seiya virumbugireergala?",
        "choose_speciality": "Dayavu seithu oru speciality therndhedunga:",
        "unrecognized_speciality": "Enakku puriyavillai. Ivatril ondrai therndhedunga: {specialities}",
        "no_doctor": "Mannikkavum, doctor illa. Vera speciality try pannunga.",
        "date_not_understood": "Date puriyavillai. Today allathu Tomorrow therndhedunga.",
        "slot_not_understood": "Slot puriyavillai. Endha slot venum?",
        "ask_name": "Ungal muzhup peyarai sollunga:",
        "ask_phone": "Ungal phone number-ai sollunga:",
        "confirm_or_cancel": "Confirm seiyalama allathu Cancel seiyalama?",
        "off_topic": "Naan clinic booking-kku mattum help seiven. Continue seiyalama?",
        "booking_confirmed": "Appointment confirm aayiduchu!",
        "booking_thanks": "CarePlus Clinic-ai therndheduthatharku nandri.",
        "cancelled": "Nandri. Restart panna 'hi' anuppunga.",
        "calendar_saved": "Calendar invite inge save panniyirukkom: {path}",
        "notifications_sent": "Notifications anuppappattathu: {channels}",
        "book_again": "Meendum book seiyavum",
        "book_appointment": "Appointment book seiyavum",
    },
}


def detect_language_from_text(text: str, current_language: str = "en") -> str:
    """Detect preferred language from explicit keywords in user text."""
    normalized = (text or "").strip().lower()
    if not normalized:
        return current_language

    triggers = {
        "es": ["spanish", "espanol", "espanol", "habla espanol", "en espanol"],
        "hi": ["hindi", "in hindi", "hindi me", "hindi mein"],
        "ta": ["tamil", "in tamil", "tamil la", "tamilil"],
        "en": ["english", "in english"],
    }

    for code, words in triggers.items():
        for word in words:
            if word in normalized:
                return code
    return current_language


def tr(language: str, key: str, **kwargs) -> str:
    """Translate a message key with optional formatting placeholders."""
    lang = language if language in _TRANSLATIONS else "en"
    template = _TRANSLATIONS.get(lang, _TRANSLATIONS["en"]).get(
        key, _TRANSLATIONS["en"].get(key, key)
    )
    return template.format(**kwargs)
