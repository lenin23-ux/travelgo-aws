# TravelGo AWS

A unified travel booking web application built with **Python 3**, **Flask**, **HTML5/CSS3**, and **boto3**, designed for **Amazon EC2** deployment using an attached IAM Role (`TravelGoEC2Role`), **Amazon DynamoDB**, and **Amazon SNS**.

## Features
- **Unified Search (`GET /`, `GET /search`)** across four travel modes: **Buses**, **Trains**, **Flights**, and **Hotels**.
- **Mandatory Hotel Filters:** Filter hotels by `all`, `luxury`, or `budget`.
- **Interactive Bus Seat Map (`GET/POST /book/bus/<item_id>`)** for seats `A1`–`D4` powered by `static/js/seats.js` with live seat count and fare calculation.
- **Multi-Mode Checkout (`GET/POST /book/<travel_type>/<item_id>`)** for trains, flights, and hotels.
- **User Authentication (`GET/POST /register`, `GET/POST /login`, `GET /logout`)** backed by the DynamoDB `Users` table with salted Werkzeug password hashes and Flask sessions.
- **Confirmation Summary (`GET /booking-summary/<booking_id>`)** and **My Bookings (`GET /my-bookings`)**.
- **Booking Cancellation (`POST /cancel-booking/<booking_id>`)** updating `status` to `CANCELLED` in DynamoDB and dispatching a real-time SNS alert.
- **Real-Time SNS Email Alerts** on both `CONFIRMED` and `CANCELLED` bookings, wrapped in `try/except` with clear UI flash messages.

## Exact Project Structure (18 Files)
```text
travelgo-aws/
├── .antigravity/
│   └── rules.md
├── RULES.md
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── app.py
├── aws_setup_verify.py
├── static/
│   ├── css/
│   │   └── style.css
│   └── js/
│       └── seats.js
└── templates/
    ├── index.html
    ├── register.html
    ├── login.html
    ├── search_results.html
    ├── bus_seats.html
    ├── checkout.html
    ├── booking_summary.html
    └── my_bookings.html
```

## AWS Setup Requirements

### 1. IAM Role (`TravelGoEC2Role`)
Attach an IAM Role named `TravelGoEC2Role` to your EC2 instance with least-privilege permissions for:
- **DynamoDB:** `GetItem`, `PutItem`, `UpdateItem`, `Scan`, `Query`, `DescribeTable` on the `Users` and `Bookings` tables.
- **SNS:** `Publish`, `GetTopicAttributes` on your `TravelGoNotifications` topic.
- **Never** hardcode AWS credentials or store them in `.env`.

### 2. DynamoDB Tables (Exact Case-Sensitive Partition Keys)
1. **`Users`**
   - Partition Key: `Email` (String)
   - Attributes: `Email`, `full_name`, `password_hash`, `phone`, `created_at`
2. **`Bookings`**
   - Partition Key: `Booking ID` (String — exact capitalization and space)
   - Attributes: `Booking ID`, `Email`, `travel_type`, `provider_name`, `origin`, `destination`, `travel_date`, `selected_seats`, `hotel_category`, `guests_or_passengers`, `total_price` (`int`/`Decimal` only), `status`, `created_at`

### 3. Amazon SNS Topic
- Create a standard SNS topic (e.g., `TravelGoNotifications`).
- Add an **Email** subscription and confirm the confirmation link in your inbox.
- Copy the topic ARN into `.env` as `SNS_TOPIC_ARN`.

## Local / EC2 Run Instructions

```bash
python3 -m venv venv
# Linux / macOS / EC2:
source venv/bin/activate
# Windows PowerShell:
# .\venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
# Edit .env with your SECRET_KEY, AWS_REGION, and SNS_TOPIC_ARN

# Verify IAM role, DynamoDB schemas, SNS topic, and code security
python aws_setup_verify.py

# Start the Flask app (binds to 0.0.0.0:5000)
python app.py
```

### EC2 Security Group
Allow inbound **TCP port `5000`** from your test IP or load balancer, and **TCP port `22`** for SSH administration.

## Verification
To smoke-test all routes locally without AWS credentials:
```bash
python -c "import app; c = app.app.test_client(); print([(p, c.get(p).status_code) for p in ['/', '/register', '/login', '/search', '/search?travel_type=hotel&hotel_category=luxury', '/book/bus/BUS-101', '/book/flight/FLT-301']])"
```
