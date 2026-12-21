"""TravelGo AWS — Unified Travel Booking Flask Application.

Connects to Amazon DynamoDB (Users, Bookings) and Amazon SNS strictly via
the attached EC2 IAM Role (TravelGoEC2Role) using boto3 without hardcoded
credentials. Binds to 0.0.0.0:5000.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
import logging
import math
import os
import secrets
from typing import Any
import uuid

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# Load optional local .env file (never commit .env or store AWS keys in it)
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("travelgo")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# AWS configuration — credentials are resolved automatically via EC2 IAM Role TravelGoEC2Role
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip()
USERS_TABLE_NAME = os.environ.get("USERS_TABLE", "Users").strip()
BOOKINGS_TABLE_NAME = os.environ.get("BOOKINGS_TABLE", "Bookings").strip()
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()

dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
sns_client = boto3.client("sns", region_name=AWS_REGION)

users_table = dynamodb.Table(USERS_TABLE_NAME)
bookings_table = dynamodb.Table(BOOKINGS_TABLE_NAME)

# Exact allowed bus seat layout (A1-D4)
BUS_SEAT_ROWS = ["A", "B", "C", "D"]
BUS_SEAT_COLS = [1, 2, 3, 4]
VALID_BUS_SEATS = {f"{row}{col}" for row in BUS_SEAT_ROWS for col in BUS_SEAT_COLS}
MAX_BUS_SEATS_PER_BOOKING = 6

VALID_TRAVEL_TYPES = ("bus", "train", "flight", "hotel")
VALID_HOTEL_CATEGORIES = ("all", "luxury", "budget")

# Curated TravelGo catalog (all prices are int — never Python float)
TRAVEL_CATALOG: list[dict[str, Any]] = [
    # ---------- BUSES ----------
    {
        "id": "BUS-101",
        "travel_type": "bus",
        "provider_name": "Orange Tours & Travels",
        "subtitle": "Volvo 9600 Multi-Axle AC Sleeper",
        "origin": "Hyderabad",
        "destination": "Bengaluru",
        "departure": "21:30",
        "arrival": "06:15",
        "duration": "8h 45m",
        "price": 1299,
        "rating": "4.7",
        "category": "N/A",
        "amenities": ["AC", "Wi-Fi", "Charging Port", "Blanket", "Live Tracking"],
        "booked_seats": ["A2", "B3", "C1"],
    },
    {
        "id": "BUS-102",
        "travel_type": "bus",
        "provider_name": "VRL Express",
        "subtitle": "Scania AC Semi-Sleeper (2+2)",
        "origin": "Mumbai",
        "destination": "Pune",
        "departure": "07:00",
        "arrival": "10:30",
        "duration": "3h 30m",
        "price": 549,
        "rating": "4.5",
        "category": "N/A",
        "amenities": ["AC", "Pushback Seats", "Water Bottle", "GPS"],
        "booked_seats": ["A4", "D2"],
    },
    {
        "id": "BUS-103",
        "travel_type": "bus",
        "provider_name": "KPN Travels",
        "subtitle": "Mercedes-Benz AC Seater/Sleeper",
        "origin": "Chennai",
        "destination": "Coimbatore",
        "departure": "22:00",
        "arrival": "05:30",
        "duration": "7h 30m",
        "price": 950,
        "rating": "4.6",
        "category": "N/A",
        "amenities": ["AC", "Reading Light", "Charging Port", "SOS Button"],
        "booked_seats": ["B1", "B2", "D4"],
    },
    {
        "id": "BUS-104",
        "travel_type": "bus",
        "provider_name": "IntrCity SmartBus",
        "subtitle": "BharatBenz AC Lounge Coach",
        "origin": "Delhi",
        "destination": "Jaipur",
        "departure": "08:15",
        "arrival": "13:45",
        "duration": "5h 30m",
        "price": 799,
        "rating": "4.8",
        "category": "N/A",
        "amenities": ["AC", "Onboard Washroom", "Wi-Fi", "Snacks"],
        "booked_seats": ["C2", "C3"],
    },
    # ---------- TRAINS ----------
    {
        "id": "TRN-201",
        "travel_type": "train",
        "provider_name": "Vande Bharat Express (20607)",
        "subtitle": "AC Chair Car / Executive Class",
        "origin": "Chennai",
        "destination": "Bengaluru",
        "departure": "05:50",
        "arrival": "10:25",
        "duration": "4h 35m",
        "price": 1150,
        "rating": "4.9",
        "category": "N/A",
        "amenities": ["High-Speed", "Meals Included", "Wi-Fi", "Bio-Toilets"],
        "options": ["AC Chair Car (CC)", "Executive Chair Car (EC)"],
    },
    {
        "id": "TRN-202",
        "travel_type": "train",
        "provider_name": "Rajdhani Express (12951)",
        "subtitle": "Overnight Premium Superfast",
        "origin": "Mumbai",
        "destination": "Delhi",
        "departure": "17:00",
        "arrival": "08:32",
        "duration": "15h 32m",
        "price": 2450,
        "rating": "4.7",
        "category": "N/A",
        "amenities": ["Bedding", "Dinner & Breakfast", "AC Coach", "Priority Track"],
        "options": ["3-Tier AC (3A)", "2-Tier AC (2A)", "1st Class AC (1A)"],
    },
    {
        "id": "TRN-203",
        "travel_type": "train",
        "provider_name": "Shatabdi Express (12009)",
        "subtitle": "Daytime Superfast Intercity",
        "origin": "Hyderabad",
        "destination": "Vijayawada",
        "departure": "06:30",
        "arrival": "11:10",
        "duration": "4h 40m",
        "price": 890,
        "rating": "4.6",
        "category": "N/A",
        "amenities": ["AC Seating", "Refreshments", "Power Outlets", "Luggage Rack"],
        "options": ["AC Chair Car (CC)", "Executive Class (EC)"],
    },
    {
        "id": "TRN-204",
        "travel_type": "train",
        "provider_name": "Duronto Express (12214)",
        "subtitle": "Non-Stop Long-Distance Express",
        "origin": "Delhi",
        "destination": "Kolkata",
        "departure": "12:55",
        "arrival": "06:45",
        "duration": "17h 50m",
        "price": 2180,
        "rating": "4.5",
        "category": "N/A",
        "amenities": ["Non-Stop", "Meals Included", "Linen Service", "Security"],
        "options": ["3-Tier AC (3A)", "2-Tier AC (2A)", "Sleeper (SL)"],
    },
    # ---------- FLIGHTS ----------
    {
        "id": "FLT-301",
        "travel_type": "flight",
        "provider_name": "IndiGo 6E-204",
        "subtitle": "Airbus A320neo · Non-stop",
        "origin": "Hyderabad",
        "destination": "Delhi",
        "departure": "08:40",
        "arrival": "11:05",
        "duration": "2h 25m",
        "price": 4650,
        "rating": "4.5",
        "category": "N/A",
        "amenities": ["7 kg Cabin Bag", "15 kg Check-in", "Non-stop", "Web Check-in"],
        "options": ["Window Seat", "Aisle Seat", "Auto-Assign"],
    },
    {
        "id": "FLT-302",
        "travel_type": "flight",
        "provider_name": "Air India AI-541",
        "subtitle": "Airbus A321 · Full Service",
        "origin": "Mumbai",
        "destination": "Bengaluru",
        "departure": "14:20",
        "arrival": "16:05",
        "duration": "1h 45m",
        "price": 5290,
        "rating": "4.6",
        "category": "N/A",
        "amenities": ["Complimentary Meal", "20 kg Check-in", "In-Flight Entertainment"],
        "options": ["Window Seat", "Aisle Seat", "Extra Legroom"],
    },
    {
        "id": "FLT-303",
        "travel_type": "flight",
        "provider_name": "Akasa Air QP-1308",
        "subtitle": "Boeing 737 MAX · Non-stop",
        "origin": "Bengaluru",
        "destination": "Goa",
        "departure": "11:10",
        "arrival": "12:25",
        "duration": "1h 15m",
        "price": 3499,
        "rating": "4.7",
        "category": "N/A",
        "amenities": ["USB Charging", "15 kg Check-in", "Café Akasa", "Low Emissions"],
        "options": ["Window Seat", "Aisle Seat", "Auto-Assign"],
    },
    {
        "id": "FLT-304",
        "travel_type": "flight",
        "provider_name": "Air India Express IX-102",
        "subtitle": "Boeing 737-800 · Direct",
        "origin": "Chennai",
        "destination": "Kolkata",
        "departure": "18:30",
        "arrival": "20:55",
        "duration": "2h 25m",
        "price": 4990,
        "rating": "4.4",
        "category": "N/A",
        "amenities": ["7 kg Cabin Bag", "15 kg Check-in", "Priority Boarding Option"],
        "options": ["Window Seat", "Aisle Seat", "Auto-Assign"],
    },
    # ---------- HOTELS (LUXURY & BUDGET) ----------
    {
        "id": "HTL-401",
        "travel_type": "hotel",
        "provider_name": "The Oberoi Grand",
        "subtitle": "Heritage 5-Star Palace Hotel · Suite",
        "origin": "N/A",
        "destination": "Kolkata",
        "departure": "14:00 Check-in",
        "arrival": "12:00 Check-out",
        "duration": "Per Night",
        "price": 12500,
        "rating": "4.9",
        "category": "luxury",
        "address": "15 Jawaharlal Nehru Rd, Chowringhee",
        "amenities": ["Infinity Pool", "Luxury Spa", "Fine Dining", "Butler Service", "Airport Transfer"],
        "options": ["Deluxe Room", "Premier Garden View", "Luxury Suite"],
    },
    {
        "id": "HTL-402",
        "travel_type": "hotel",
        "provider_name": "Taj Lake Palace",
        "subtitle": "Iconic 5-Star Lakefront Retreat",
        "origin": "N/A",
        "destination": "Udaipur",
        "departure": "14:00 Check-in",
        "arrival": "12:00 Check-out",
        "duration": "Per Night",
        "price": 18900,
        "rating": "5.0",
        "category": "luxury",
        "address": "Pichola Lake, Udaipur",
        "amenities": ["Boat Arrival", "Private Courtyard", "Royal Spa", "Breakfast Buffet", "Concierge"],
        "options": ["Luxury Room", "Palace Lake View", "Royal Suite"],
    },
    {
        "id": "HTL-403",
        "travel_type": "hotel",
        "provider_name": "ITC Royal Bengal",
        "subtitle": "5-Star Grand Business & Leisure Hotel",
        "origin": "N/A",
        "destination": "Hyderabad",
        "departure": "15:00 Check-in",
        "arrival": "12:00 Check-out",
        "duration": "Per Night",
        "price": 9800,
        "rating": "4.8",
        "category": "luxury",
        "address": "Banjara Hills, Road No. 1",
        "amenities": ["Kaya Kalp Spa", "Rooftop Pool", "Valet Parking", "Fitness Studio", "Lounge Access"],
        "options": ["Executive Club", "Towers Room", "Grand Suite"],
    },
    {
        "id": "HTL-404",
        "travel_type": "hotel",
        "provider_name": "Treebo Trend Central Inn",
        "subtitle": "Clean & Comfortable City Stay",
        "origin": "N/A",
        "destination": "Bengaluru",
        "departure": "12:00 Check-in",
        "arrival": "11:00 Check-out",
        "duration": "Per Night",
        "price": 2199,
        "rating": "4.3",
        "category": "budget",
        "address": "Indiranagar 100ft Road",
        "amenities": ["Free Wi-Fi", "Complimentary Breakfast", "AC Rooms", "24x7 Desk"],
        "options": ["Standard Queen", "Twin Budget Room", "Deluxe Double"],
    },
    {
        "id": "HTL-405",
        "travel_type": "hotel",
        "provider_name": "FabHotel Prime Gateway",
        "subtitle": "Smart Value Transit Hotel",
        "origin": "N/A",
        "destination": "Mumbai",
        "departure": "12:00 Check-in",
        "arrival": "11:00 Check-out",
        "duration": "Per Night",
        "price": 2699,
        "rating": "4.2",
        "category": "budget",
        "address": "Andheri East, Near Metro Station",
        "amenities": ["Free Wi-Fi", "Metro Access", "AC Rooms", "Early Check-in"],
        "options": ["Classic Double", "Superior Twin", "Family Room"],
    },
    {
        "id": "HTL-406",
        "travel_type": "hotel",
        "provider_name": "Zostel Comfort Suites",
        "subtitle": "Modern Boutique Budget Rooms",
        "origin": "N/A",
        "destination": "Goa",
        "departure": "13:00 Check-in",
        "arrival": "10:00 Check-out",
        "duration": "Per Night",
        "price": 1799,
        "rating": "4.5",
        "category": "budget",
        "address": "Anjuna Beach Road, North Goa",
        "amenities": ["Free Wi-Fi", "Café & Lounge", "Locker", "Scooter Rental Desk"],
        "options": ["Private Standard Room", "Balcony Queen Room"],
    },
]

POPULAR_ROUTES: list[dict[str, Any]] = [
    {"type": "bus", "origin": "Hyderabad", "destination": "Bengaluru", "price": 1299, "label": "Overnight Volvo"},
    {"type": "train", "origin": "Chennai", "destination": "Bengaluru", "price": 1150, "label": "Vande Bharat"},
    {"type": "flight", "origin": "Bengaluru", "destination": "Goa", "price": 3499, "label": "Direct 1h 15m"},
    {"type": "hotel", "origin": "", "destination": "Udaipur", "price": 18900, "category": "luxury", "label": "Luxury Palace"},
]


def to_dynamodb_price(value: Any) -> int | Decimal:
    """Convert a numeric price strictly to int or Decimal for DynamoDB (never float)."""
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid price.")
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else value
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid price value: {value!r}") from exc
    if dec < 0:
        raise ValueError("Price cannot be negative.")
    return int(dec) if dec == dec.to_integral_value() else dec


@app.template_filter("inr")
def format_inr(value: Any) -> str:
    """Format an int/Decimal amount with Indian-style commas and ₹ prefix."""
    try:
        amount = int(Decimal(str(value)))
        return f"₹{amount:,}"
    except (InvalidOperation, ValueError, TypeError):
        return f"₹{value}"


@app.template_filter("short_dt")
def format_short_dt(iso_str: str) -> str:
    """Format an ISO 8601 timestamp into a readable UTC date-time string."""
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%d %b %Y, %H:%M UTC")
    except ValueError:
        return iso_str


@app.context_processor
def inject_globals():
    return {
        "current_user": {
            "email": session.get("user_email"),
            "full_name": session.get("user_name"),
            "phone": session.get("user_phone"),
        }
        if session.get("user_email")
        else None,
        "default_date": (date.today() + timedelta(days=1)).isoformat(),
        "current_year": datetime.now().year,
    }


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_email"):
            flash("Please sign in to continue with your booking.", "warning")
            return redirect(url_for("login", next=request.full_path if request.query_string else request.path))
        return view(*args, **kwargs)

    return wrapped


def generate_booking_id(travel_type: str) -> str:
    prefix = (travel_type or "TRV")[:3].upper()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    token = uuid.uuid4().hex[:6].upper()
    return f"TG-{prefix}-{stamp}-{token}"


def get_catalog_item(item_id: str, travel_type: str | None = None) -> dict[str, Any] | None:
    for item in TRAVEL_CATALOG:
        if str(item["id"]).upper() == item_id.upper():
            if travel_type and item["travel_type"] != travel_type:
                return None
            return item
    return None


def search_catalog(
    travel_type: str = "all",
    origin: str = "",
    destination: str = "",
    hotel_category: str = "all",
) -> list[dict[str, Any]]:
    t_type = (travel_type or "all").strip().lower()
    orig = (origin or "").strip().lower()
    dest = (destination or "").strip().lower()
    h_cat = (hotel_category or "all").strip().lower()

    if h_cat not in VALID_HOTEL_CATEGORIES:
        h_cat = "all"

    results: list[dict[str, Any]] = []
    for item in TRAVEL_CATALOG:
        if t_type not in ("all", "") and item["travel_type"] != t_type:
            continue

        if item["travel_type"] == "hotel":
            # Mandatory hotel category filter: all | luxury | budget
            if h_cat != "all" and item["category"] != h_cat:
                continue
            # For hotels, match destination or origin field against city/name
            query_city = dest or orig
            if query_city:
                haystack = f"{item['destination']} {item['provider_name']} {item['address']}".lower()
                if query_city not in haystack:
                    continue
        else:
            if orig and orig not in str(item["origin"]).lower():
                continue
            if dest and dest not in str(item["destination"]).lower():
                continue

        results.append(item)

    return results


def get_booked_seats_for_bus(item: dict[str, Any], travel_date: str) -> set[str]:
    """Return baseline pre-reserved seats merged with CONFIRMED DynamoDB bookings."""
    booked = set(item.get("booked_seats", []))
    try:
        filter_expr = (
            Attr("travel_type").eq("bus")
            & Attr("provider_name").eq(item["provider_name"])
            & Attr("origin").eq(item["origin"])
            & Attr("destination").eq(item["destination"])
            & Attr("travel_date").eq(travel_date)
            & Attr("status").eq("CONFIRMED")
        )
        response = bookings_table.scan(FilterExpression=filter_expr)
        for row in response.get("Items", []):
            raw_seats = str(row.get("selected_seats", ""))
            for code in raw_seats.split(","):
                clean = code.strip().upper()
                if clean in VALID_BUS_SEATS:
                    booked.add(clean)
    except (ClientError, BotoCoreError, Exception) as exc:
        logger.warning("Could not query live booked seats from DynamoDB: %s", exc)
    return booked


def send_sns_notification(booking: dict[str, Any], action: str) -> tuple[bool, str]:
    """Publish booking CONFIRMED/CANCELLED email alert via Amazon SNS.

    Wrapped safely in try/except so SNS issues never interrupt bookings.
    """
    if not SNS_TOPIC_ARN:
        logger.info("SNS_TOPIC_ARN not configured; skipping SNS alert for %s.", booking.get("Booking ID"))
        return False, "SNS notification skipped (SNS_TOPIC_ARN is not configured)."

    status = booking.get("status", action)
    booking_id = booking.get("Booking ID", "N/A")
    travel_type = str(booking.get("travel_type", "")).upper()
    subject = f"TravelGo Booking {status}: {booking_id}"[:100]

    route_line = (
        f"City: {booking.get('destination', 'N/A')} ({str(booking.get('hotel_category', 'N/A')).title()})"
        if travel_type == "HOTEL"
        else f"Route: {booking.get('origin', 'N/A')} -> {booking.get('destination', 'N/A')}"
    )

    message = (
        f"Hello,\n\n"
        f"Your TravelGo reservation status is now: {status}\n\n"
        f"Booking ID: {booking_id}\n"
        f"Passenger / Guest Email: {booking.get('Email', 'N/A')}\n"
        f"Travel Mode: {travel_type}\n"
        f"Provider: {booking.get('provider_name', 'N/A')}\n"
        f"{route_line}\n"
        f"Travel / Check-in Date: {booking.get('travel_date', 'N/A')}\n"
        f"Seats / Selection: {booking.get('selected_seats', 'N/A')}\n"
        f"Guests / Passengers: {booking.get('guests_or_passengers', 1)}\n"
        f"Total Price: {format_inr(booking.get('total_price', 0))}\n"
        f"Updated At: {datetime.now(timezone.utc).isoformat()}\n\n"
        f"Thank you for choosing TravelGo AWS!"
    )

    try:
        resp = sns_client.publish(
            TopicArn=SNS_TOPIC_ARN,
            Subject=subject,
            Message=message,
        )
        msg_id = resp.get("MessageId", "")
        logger.info("SNS %s alert sent for %s (MessageId=%s)", status, booking_id, msg_id)
        return True, f"Email alert sent via Amazon SNS (Ref: {msg_id[:12]})."
    except (ClientError, BotoCoreError, Exception) as exc:
        logger.error("Failed to publish SNS %s alert for %s: %s", status, booking_id, exc)
        return False, "Booking saved, but the SNS email alert could not be delivered right now."


def build_safe_next_url(candidate: str | None) -> str:
    """Allow only relative internal redirects."""
    if candidate and candidate.startswith("/") and not candidate.startswith("//"):
        return candidate
    return url_for("index")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    featured_hotels = [i for i in TRAVEL_CATALOG if i["travel_type"] == "hotel"][:4]
    return render_template(
        "index.html",
        popular_routes=POPULAR_ROUTES,
        featured_hotels=featured_hotels,
        catalog_counts={
            "bus": sum(1 for i in TRAVEL_CATALOG if i["travel_type"] == "bus"),
            "train": sum(1 for i in TRAVEL_CATALOG if i["travel_type"] == "train"),
            "flight": sum(1 for i in TRAVEL_CATALOG if i["travel_type"] == "flight"),
            "hotel": sum(1 for i in TRAVEL_CATALOG if i["travel_type"] == "hotel"),
        },
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_email"):
        return redirect(url_for("index"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not full_name or not email or not phone or not password:
            flash("All fields are required to create an account.", "danger")
            return render_template("register.html", form=request.form), 400
        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html", form=request.form), 400
        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
            return render_template("register.html", form=request.form), 400
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html", form=request.form), 400

        try:
            existing = users_table.get_item(Key={"Email": email}).get("Item")
            if existing:
                flash("An account with that email already exists. Please sign in.", "warning")
                return redirect(url_for("login"))

            users_table.put_item(
                Item={
                    "Email": email,
                    "full_name": full_name,
                    "password_hash": generate_password_hash(password),
                    "phone": phone,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            flash("Account created successfully! Please sign in to start booking.", "success")
            return redirect(url_for("login"))
        except (ClientError, BotoCoreError, Exception) as exc:
            logger.error("Registration failed against DynamoDB Users table: %s", exc)
            flash("Unable to create account right now. Please verify DynamoDB/IAM setup and try again.", "danger")
            return render_template("register.html", form=request.form), 503

    return render_template("register.html", form={})


@app.route("/login", methods=["GET", "POST"])
def login():
    next_url = request.args.get("next") or request.form.get("next")
    if session.get("user_email"):
        return redirect(build_safe_next_url(next_url))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both email and password.", "danger")
            return render_template("login.html", next_url=next_url), 400

        try:
            user = users_table.get_item(Key={"Email": email}).get("Item")
            if not user or not check_password_hash(user.get("password_hash", ""), password):
                flash("Invalid email or password.", "danger")
                return render_template("login.html", next_url=next_url), 401

            session.clear()
            session["user_email"] = user["Email"]
            session["user_name"] = user.get("full_name", user["Email"])
            session["user_phone"] = user.get("phone", "")
            flash(f"Welcome back, {session['user_name']}!", "success")
            return redirect(build_safe_next_url(next_url))
        except (ClientError, BotoCoreError, Exception) as exc:
            logger.error("Login failed against DynamoDB Users table: %s", exc)
            flash("Unable to sign in right now. Please verify DynamoDB/IAM setup and try again.", "danger")
            return render_template("login.html", next_url=next_url), 503

    return render_template("login.html", next_url=next_url)


@app.route("/logout", methods=["GET"])
def logout():
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("index"))


@app.route("/search", methods=["GET"])
def search():
    travel_type = (request.args.get("travel_type") or request.args.get("type") or "all").strip().lower()
    if travel_type not in (*VALID_TRAVEL_TYPES, "all", ""):
        travel_type = "all"
    origin = (request.args.get("origin") or request.args.get("from") or "").strip()
    destination = (request.args.get("destination") or request.args.get("to") or "").strip()
    travel_date = (
        request.args.get("travel_date")
        or request.args.get("date")
        or (date.today() + timedelta(days=1)).isoformat()
    ).strip()
    hotel_category = (
        request.args.get("hotel_category")
        or request.args.get("category")
        or "all"
    ).strip().lower()
    if hotel_category not in VALID_HOTEL_CATEGORIES:
        hotel_category = "all"

    results = search_catalog(
        travel_type=travel_type,
        origin=origin,
        destination=destination,
        hotel_category=hotel_category,
    )

    # Counts for hotel filter pills within the current city/all view
    all_matching_hotels = search_catalog(
        travel_type="hotel",
        origin=origin,
        destination=destination,
        hotel_category="all",
    )
    hotel_counts = {
        "all": len(all_matching_hotels),
        "luxury": sum(1 for h in all_matching_hotels if h["category"] == "luxury"),
        "budget": sum(1 for h in all_matching_hotels if h["category"] == "budget"),
    }

    return render_template(
        "search_results.html",
        results=results,
        travel_type=travel_type,
        origin=origin,
        destination=destination,
        travel_date=travel_date,
        hotel_category=hotel_category,
        hotel_counts=hotel_counts,
    )


@app.route("/book/bus/<item_id>", methods=["GET", "POST"])
def book_bus(item_id: str):
    item = get_catalog_item(item_id, travel_type="bus")
    if not item:
        abort(404)

    travel_date = (
        request.form.get("travel_date")
        or request.args.get("travel_date")
        or request.args.get("date")
        or (date.today() + timedelta(days=1)).isoformat()
    ).strip()
    booked_seats = get_booked_seats_for_bus(item, travel_date)

    if request.method == "POST":
        if not session.get("user_email"):
            flash("Please sign in to confirm your bus seat booking.", "warning")
            return redirect(url_for("login", next=request.path))

        raw_seats = request.form.get("selected_seats", "")
        selected_seats = sorted(
            {s.strip().upper() for s in raw_seats.split(",") if s.strip()}
        )

        if not selected_seats:
            flash("Please select at least one seat (A1–D4) before confirming.", "danger")
            return render_template(
                "bus_seats.html",
                item=item,
                travel_date=travel_date,
                seat_rows=BUS_SEAT_ROWS,
                seat_cols=BUS_SEAT_COLS,
                booked_seats=sorted(booked_seats),
                max_seats=MAX_BUS_SEATS_PER_BOOKING,
            ), 400

        invalid = [s for s in selected_seats if s not in VALID_BUS_SEATS]
        if invalid:
            flash(f"Invalid seat selection: {', '.join(invalid)}. Choose from A1–D4.", "danger")
            return render_template(
                "bus_seats.html",
                item=item,
                travel_date=travel_date,
                seat_rows=BUS_SEAT_ROWS,
                seat_cols=BUS_SEAT_COLS,
                booked_seats=sorted(booked_seats),
                max_seats=MAX_BUS_SEATS_PER_BOOKING,
            ), 400

        if len(selected_seats) > MAX_BUS_SEATS_PER_BOOKING:
            flash(f"You can book a maximum of {MAX_BUS_SEATS_PER_BOOKING} seats per transaction.", "danger")
            return render_template(
                "bus_seats.html",
                item=item,
                travel_date=travel_date,
                seat_rows=BUS_SEAT_ROWS,
                seat_cols=BUS_SEAT_COLS,
                booked_seats=sorted(booked_seats),
                max_seats=MAX_BUS_SEATS_PER_BOOKING,
            ), 400

        conflicts = [s for s in selected_seats if s in booked_seats]
        if conflicts:
            flash(f"Seats {', '.join(conflicts)} are already booked. Please choose other seats.", "danger")
            return render_template(
                "bus_seats.html",
                item=item,
                travel_date=travel_date,
                seat_rows=BUS_SEAT_ROWS,
                seat_cols=BUS_SEAT_COLS,
                booked_seats=sorted(booked_seats),
                max_seats=MAX_BUS_SEATS_PER_BOOKING,
            ), 409

        unit_price = to_dynamodb_price(item["price"])
        total_price = to_dynamodb_price(unit_price * len(selected_seats))
        booking_id = generate_booking_id("bus")

        booking_record = {
            "Booking ID": booking_id,
            "Email": session["user_email"],
            "travel_type": "bus",
            "provider_name": item["provider_name"],
            "origin": item["origin"],
            "destination": item["destination"],
            "travel_date": travel_date,
            "selected_seats": ", ".join(selected_seats),
            "hotel_category": "N/A",
            "guests_or_passengers": len(selected_seats),
            "total_price": total_price,
            "status": "CONFIRMED",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            bookings_table.put_item(Item=booking_record)
        except (ClientError, BotoCoreError, Exception) as exc:
            logger.error("Failed to save bus booking to DynamoDB: %s", exc)
            flash("Could not save your booking to DynamoDB. Please check IAM permissions and try again.", "danger")
            return render_template(
                "bus_seats.html",
                item=item,
                travel_date=travel_date,
                seat_rows=BUS_SEAT_ROWS,
                seat_cols=BUS_SEAT_COLS,
                booked_seats=sorted(booked_seats),
                max_seats=MAX_BUS_SEATS_PER_BOOKING,
            ), 503

        sns_ok, sns_msg = send_sns_notification(booking_record, "CONFIRMED")
        flash(f"Booking {booking_id} CONFIRMED for seats {', '.join(selected_seats)}!", "success")
        flash(sns_msg, "info" if sns_ok else "warning")
        return redirect(url_for("booking_summary", booking_id=booking_id))

    return render_template(
        "bus_seats.html",
        item=item,
        travel_date=travel_date,
        seat_rows=BUS_SEAT_ROWS,
        seat_cols=BUS_SEAT_COLS,
        booked_seats=sorted(booked_seats),
        max_seats=MAX_BUS_SEATS_PER_BOOKING,
    )


@app.route("/book/<travel_type>/<item_id>", methods=["GET", "POST"])
def book_item(travel_type: str, item_id: str):
    t_type = travel_type.strip().lower()
    if t_type == "bus":
        return redirect(url_for("book_bus", item_id=item_id, travel_date=request.args.get("travel_date")))
    if t_type not in ("train", "flight", "hotel"):
        abort(404)

    item = get_catalog_item(item_id, travel_type=t_type)
    if not item:
        abort(404)

    travel_date = (
        request.form.get("travel_date")
        or request.args.get("travel_date")
        or request.args.get("date")
        or (date.today() + timedelta(days=1)).isoformat()
    ).strip()

    if request.method == "POST":
        if not session.get("user_email"):
            flash("Please sign in to confirm your booking.", "warning")
            return redirect(url_for("login", next=request.path))

        try:
            count = int(request.form.get("guests_or_passengers", 1))
        except (TypeError, ValueError):
            count = 0

        if count < 1 or count > 9:
            flash("Number of passengers/guests must be between 1 and 9.", "danger")
            return render_template("checkout.html", item=item, travel_date=travel_date), 400

        preference = request.form.get("preference", "").strip()
        if not preference and item.get("options"):
            preference = item["options"][0]

        unit_price = to_dynamodb_price(item["price"])

        if t_type == "hotel":
            try:
                nights = int(request.form.get("nights", 1))
            except (TypeError, ValueError):
                nights = 0
            if nights < 1 or nights > 30:
                flash("Stay duration must be between 1 and 30 nights.", "danger")
                return render_template("checkout.html", item=item, travel_date=travel_date), 400
            rooms = max(1, math.ceil(count / 2))
            total_price = to_dynamodb_price(unit_price * nights * rooms)
            selected_seats = f"{preference or 'Standard Room'} ({rooms} room{'s' if rooms > 1 else ''}, {nights} night{'s' if nights > 1 else ''})"
            hotel_category = item["category"]
            origin = "N/A"
            destination = item["destination"]
        else:
            total_price = to_dynamodb_price(unit_price * count)
            selected_seats = f"{preference or 'Auto-Assign'} (x{count})"
            hotel_category = "N/A"
            origin = item["origin"]
            destination = item["destination"]

        booking_id = generate_booking_id(t_type)
        booking_record = {
            "Booking ID": booking_id,
            "Email": session["user_email"],
            "travel_type": t_type,
            "provider_name": item["provider_name"],
            "origin": origin,
            "destination": destination,
            "travel_date": travel_date,
            "selected_seats": selected_seats,
            "hotel_category": hotel_category,
            "guests_or_passengers": count,
            "total_price": total_price,
            "status": "CONFIRMED",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            bookings_table.put_item(Item=booking_record)
        except (ClientError, BotoCoreError, Exception) as exc:
            logger.error("Failed to save %s booking to DynamoDB: %s", t_type, exc)
            flash("Could not save your booking to DynamoDB. Please check IAM permissions and try again.", "danger")
            return render_template("checkout.html", item=item, travel_date=travel_date), 503

        sns_ok, sns_msg = send_sns_notification(booking_record, "CONFIRMED")
        flash(f"Booking {booking_id} CONFIRMED!", "success")
        flash(sns_msg, "info" if sns_ok else "warning")
        return redirect(url_for("booking_summary", booking_id=booking_id))

    return render_template("checkout.html", item=item, travel_date=travel_date)


@app.route("/booking-summary/<booking_id>", methods=["GET"])
@login_required
def booking_summary(booking_id: str):
    try:
        booking = bookings_table.get_item(Key={"Booking ID": booking_id}).get("Item")
    except (ClientError, BotoCoreError, Exception) as exc:
        logger.error("Failed to read booking %s from DynamoDB: %s", booking_id, exc)
        flash("Unable to load booking details from DynamoDB right now.", "danger")
        return redirect(url_for("my_bookings"))

    if not booking:
        flash(f"Booking {booking_id} was not found.", "warning")
        return redirect(url_for("my_bookings"))

    if booking.get("Email") != session["user_email"]:
        flash("You do not have permission to view this booking.", "danger")
        return redirect(url_for("my_bookings"))

    return render_template("booking_summary.html", booking=booking)


@app.route("/my-bookings", methods=["GET"])
@login_required
def my_bookings():
    user_email = session["user_email"]
    bookings: list[dict[str, Any]] = []
    db_error = False

    try:
        scan_kwargs: dict[str, Any] = {"FilterExpression": Attr("Email").eq(user_email)}
        while True:
            response = bookings_table.scan(**scan_kwargs)
            bookings.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
        bookings.sort(key=lambda b: b.get("created_at", ""), reverse=True)
    except (ClientError, BotoCoreError, Exception) as exc:
        logger.error("Failed to scan Bookings table for %s: %s", user_email, exc)
        db_error = True
        flash("Could not retrieve bookings from DynamoDB. Please verify IAM role TravelGoEC2Role.", "danger")

    stats = {
        "total": len(bookings),
        "confirmed": sum(1 for b in bookings if b.get("status") == "CONFIRMED"),
        "cancelled": sum(1 for b in bookings if b.get("status") == "CANCELLED"),
    }
    return render_template("my_bookings.html", bookings=bookings, stats=stats, db_error=db_error)


@app.route("/cancel-booking/<booking_id>", methods=["POST"])
@login_required
def cancel_booking(booking_id: str):
    try:
        booking = bookings_table.get_item(Key={"Booking ID": booking_id}).get("Item")
    except (ClientError, BotoCoreError, Exception) as exc:
        logger.error("Failed to fetch booking %s for cancellation: %s", booking_id, exc)
        flash("Could not reach DynamoDB to cancel this booking.", "danger")
        return redirect(url_for("my_bookings"))

    if not booking:
        flash(f"Booking {booking_id} was not found.", "warning")
        return redirect(url_for("my_bookings"))

    if booking.get("Email") != session["user_email"]:
        flash("You are not authorized to cancel this booking.", "danger")
        return redirect(url_for("my_bookings"))

    if booking.get("status") == "CANCELLED":
        flash(f"Booking {booking_id} is already cancelled.", "info")
        return redirect(url_for("booking_summary", booking_id=booking_id))

    try:
        bookings_table.update_item(
            Key={"Booking ID": booking_id},
            UpdateExpression="SET #st = :cancelled",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":cancelled": "CANCELLED"},
        )
        booking["status"] = "CANCELLED"
    except (ClientError, BotoCoreError, Exception) as exc:
        logger.error("Failed to update booking %s to CANCELLED: %s", booking_id, exc)
        flash("Failed to update booking status in DynamoDB. Please try again.", "danger")
        return redirect(url_for("my_bookings"))

    sns_ok, sns_msg = send_sns_notification(booking, "CANCELLED")
    flash(f"Booking {booking_id} has been CANCELLED.", "success")
    flash(sns_msg, "info" if sns_ok else "warning")
    return redirect(url_for("booking_summary", booking_id=booking_id))


@app.errorhandler(404)
def page_not_found(_error):
    flash("The page or travel option you requested could not be found.", "warning")
    return redirect(url_for("index"))


if __name__ == "__main__":
    host = "0.0.0.0"
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug)
