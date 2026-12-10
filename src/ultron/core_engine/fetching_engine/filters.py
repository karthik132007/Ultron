import re

locations = [
    # Country
    "india",

    # Karnataka
    "bangalore", "bengaluru", "karnataka",
    "mysore", "mysuru", "mangalore", "mangaluru",
    "hubli", "hubballi", "belagavi", "belgaum",

    # Telangana
    "hyderabad", "secunderabad", "telangana",
    "warangal", "gachibowli", "hitec city",

    # Andhra Pradesh
    "andhra pradesh", "visakhapatnam", "vizag",
    "vijayawada", "tirupati", "guntur", "kakinada",
    "rajahmundry", "rajamahendravaram", "amaravati",
    "nellore", "kurnool", "anantapur", "sricity",
    "sri city",

    # Maharashtra
    "maharashtra", "mumbai", "navi mumbai",
    "pune", "poona", "thane", "nagpur",
    "nashik", "aurangabad", "chhatrapati sambhajinagar",

    # Delhi NCR
    "delhi", "new delhi", "ncr",
    "gurugram", "gurgaon", "noida",
    "greater noida", "faridabad", "ghaziabad",

    # Tamil Nadu
    "tamil nadu", "chennai", "madras",
    "coimbatore", "madurai", "salem",
    "trichy", "tiruchirappalli", "hosur", "vellore",

    # Kerala
    "kerala", "kochi", "cochin", "ernakulam",
    "trivandrum", "thiruvananthapuram",
    "kozhikode", "calicut", "thrissur",

    # Gujarat
    "gujarat", "ahmedabad", "gandhinagar",
    "surat", "vadodara", "baroda", "rajkot",
    "gift city",

    # West Bengal
    "west bengal", "kolkata", "calcutta",
    "durgapur", "siliguri",

    # Rajasthan
    "rajasthan", "jaipur", "udaipur",
    "jodhpur", "kota",

    # Madhya Pradesh
    "madhya pradesh", "indore", "bhopal",
    "gwalior", "jabalpur",

    # Uttar Pradesh
    "uttar pradesh", "lucknow", "kanpur",
    "agra", "varanasi", "prayagraj", "allahabad",

    # Punjab, Haryana & Chandigarh
    "punjab", "haryana", "chandigarh",
    "mohali", "panchkula", "ludhiana",
    "amritsar", "ambala", "sonipat",

    # Odisha
    "odisha", "orissa", "bhubaneswar",
    "cuttack", "rourkela",

    # Other states and union territories
    "goa", "panaji", "margao",
    "bihar", "patna",
    "jharkhand", "ranchi", "jamshedpur",
    "chhattisgarh", "raipur", "bhilai",
    "assam", "guwahati",
    "uttarakhand", "dehradun",
    "himachal pradesh", "shimla",
    "jammu", "srinagar",
    "puducherry", "pondicherry",
    "sikkim", "gangtok",
    "meghalaya", "shillong",
    "manipur", "imphal",
    "tripura", "agartala",
    "mizoram", "aizawl",
    "nagaland", "kohima",
    "arunachal pradesh", "itanagar",
    "ladakh", "leh",

    # Potential remote opportunities
    "remote",
    "worldwide",
    "global",
    "anywhere",
    "apac",
    "asia pacific",
    "asia-pacific",
    "south asia",
]

ROLE_KEYWORDS = [
    "software engineer",
    "software development",
    "software developer",
    "sde",
    "backend",
    "back-end",
    "frontend",
    "front-end",
    "full stack",
    "fullstack",
    "full-stack",
    "ai engineer",
    "ai research",
    "machine learning",
    "data scientist",
    "data science",
    "data engineer",
    "data analyst",
    "applied scientist",
    "research engineer",
    "research intern",
    "devops",
    "mlops",
    "platform engineer",
    "infrastructure engineer",
    "cloud engineer",
    "python developer",
    "graduate engineer",
    "engineering intern",
]

EXCLUDED_TITLES = [
    "senior",
    "sr",
    "staff",
    "principal",
    "lead",
    "manager",
    "director",
    "head",
    "architect",
    "vp",
    "engineer ii",
    "engineer iii",
    "sde ii",
    "sde iii",
    "sde 2",
    "sde 3",
]


def filter_jobs(jobs: list[dict]) -> list[dict]:
    filtered = []

    for job in jobs:
        title = (job.get("title") or "").lower()
        location = (job.get("location") or "").lower()

        if not any(loc in location for loc in locations):
            continue

        # Exclude senior-level positions
        if any(
            re.search(rf"\b{re.escape(word)}\b", title)
            for word in EXCLUDED_TITLES
        ):
            continue

        # Include relevant technical roles
        if not any(
            re.search(rf"\b{re.escape(role)}\b", title)
            for role in ROLE_KEYWORDS
        ):
            continue

        filtered.append(job)

    return filtered
