"""Static marketing copy for the public site, plus helpers that tie it to real doctor data."""

SERVICES = [
    {
        "slug": "cardiology",
        "title": "Cardiology",
        "icon": "heart",
        "summary": "Prevention, diagnosis and management of heart-related conditions.",
        "description": (
            "Cardiology services focus on the prevention, diagnosis, and management of heart-related "
            "conditions. Patients can consult specialists for heart health assessments and cardiovascular care."
        ),
        "keywords": ("cardio", "heart"),
    },
    {
        "slug": "dermatology",
        "title": "Dermatology",
        "icon": "skin",
        "summary": "Skin, hair and nail health consultations.",
        "description": (
            "Dermatology services focus on skin, hair, and nail health. Patients can consult specialists "
            "for acne, skin allergies, eczema, and other dermatological concerns."
        ),
        "keywords": ("derma", "skin"),
    },
    {
        "slug": "internal-medicine",
        "title": "Internal Medicine",
        "icon": "stethoscope",
        "summary": "Comprehensive adult healthcare and ongoing condition management.",
        "description": (
            "Internal Medicine provides comprehensive healthcare for adults, including consultation and "
            "management of common and complex medical conditions."
        ),
        "keywords": ("internal", "medicine", "physician"),
    },
    {
        "slug": "general-healthcare",
        "title": "General Healthcare",
        "icon": "cross",
        "summary": "Routine consultations and initial medical assessments.",
        "description": (
            "Access general medical consultations for routine health concerns, preventive care, and "
            "initial medical assessments."
        ),
        "keywords": ("general", "family", "primary"),
    },
    {
        "slug": "preventive-healthcare",
        "title": "Preventive Healthcare",
        "icon": "shield",
        "summary": "Regular consultations and guidance to stay well.",
        "description": (
            "Focus on maintaining good health through regular medical consultations, health assessments, "
            "and preventive healthcare guidance."
        ),
        "keywords": ("preventive", "wellness"),
    },
    {
        "slug": "patient-consultation",
        "title": "Patient Consultation",
        "icon": "chat",
        "summary": "Book a one-to-one visit with an available clinic doctor.",
        "description": (
            "Choose an available doctor, pick a date and time that suits you, and receive a booking "
            "reference ID to use at reception and when tracking your appointment."
        ),
        "keywords": (),
    },
]


def match_service_doctors(doctors):
    """Attach the real doctors whose specialization matches each service (no invented availability)."""
    out = []
    for svc in SERVICES:
        kws = svc["keywords"]
        matched = [d for d in doctors if any(k in d.specialization.lower() for k in kws)] if kws else list(doctors)
        item = dict(svc)
        item["doctors"] = matched
        out.append(item)
    return out


def unmatched_specializations(doctors):
    """Specializations that exist in the database but are not one of the featured services."""
    featured = {id(d) for s in match_service_doctors(doctors) if s["keywords"] for d in s["doctors"]}
    extra = {}
    for d in doctors:
        if id(d) not in featured:
            extra.setdefault(d.specialization, []).append(d)
    return extra


DEMO_TESTIMONIALS = [
    {"quote": "Placeholder: booking took only a couple of minutes and I had my reference ID straight away.", "name": "Demo patient A"},
    {"quote": "Placeholder: the queue status page told me exactly when to arrive at reception.", "name": "Demo patient B"},
    {"quote": "Placeholder: choosing a doctor and a time slot felt simple and clear.", "name": "Demo patient C"},
]
