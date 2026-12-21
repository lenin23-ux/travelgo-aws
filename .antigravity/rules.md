# TravelGo AWS — Mandatory Course Regulations & Architecture Rules

These rules are mandatory for every file, edit, and deployment of the **TravelGo AWS** project.

## 1. Tech Stack & Runtime
- **Backend:** Python 3 + Flask (`app.py`) only.
- **Frontend:** HTML5 + CSS3 Jinja2 templates in `templates/`, stylesheet in `static/css/style.css`, and minimal vanilla JavaScript (`static/js/seats.js`).
- **AWS SDK:** `boto3` SDK only (no direct AWS REST signing, no alternate SDKs).
- **Network Binding:** Flask must bind to `0.0.0.0` on port `5000` for Amazon EC2 deployment:
  ```python
  app.run(host="0.0.0.0", port=5000, debug=...)
  ```

## 2. Strict IAM & Security Regulations
- **NEVER hardcode credentials:** Do not hardcode, prompt for, or read `aws_access_key_id`, `aws_secret_access_key`, or session tokens anywhere in source code or committed config files.
- **IAM Role Initialization Only:** Always initialize `boto3` without explicit credential arguments so it automatically uses the attached EC2 IAM Role **`TravelGoEC2Role`**:
  ```python
  dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
  sns_client = boto3.client("sns", region_name=AWS_REGION)
  ```
- **Secret Hygiene:** `.gitignore` MUST exclude:
  - `.env`
  - `venv/`
  - `__pycache__/`
  - `*.pyc`
  - `*.pem`
- **Password Security:** Store only salted hashes produced by `werkzeug.security.generate_password_hash` — never store plaintext passwords.

## 3. Exact DynamoDB Schema (Case-Sensitive Partition Keys)

> Partition key names, capitalization, and spacing are **exact** and **case-sensitive**.

### Table: `Users`
- **Partition Key:** `Email` (String)
- **Attributes:**
  - `Email` (String) — Primary key, lowercase-normalized email address
  - `full_name` (String)
  - `password_hash` (String)
  - `phone` (String)
  - `created_at` (String, ISO 8601 UTC)

### Table: `Bookings`
- **Partition Key:** `Booking ID` (String — **exact capitalization and space**)
- **Attributes:**
  - `Booking ID` (String) — Primary key
  - `Email` (String) — Owner's email matching `Users.Email`
  - `travel_type` (String) — One of: `bus` | `train` | `flight` | `hotel`
  - `provider_name` (String)
  - `origin` (String) — `"N/A"` for hotels
  - `destination` (String) — City for hotels
  - `travel_date` (String, `YYYY-MM-DD`)
  - `selected_seats` (String) — Comma-separated seat codes (e.g., `"A1, A2"`) or preference
  - `hotel_category` (String) — One of: `luxury` | `budget` | `N/A`
  - `guests_or_passengers` (Number / `int`)
  - `total_price` (Number / `int` or `Decimal`) — **MUST be saved as `int` or `Decimal`, NEVER Python `float`**
  - `status` (String) — One of: `CONFIRMED` | `CANCELLED`
  - `created_at` (String, ISO 8601 UTC)

## 4. Amazon SNS Notifications
- Publish real-time email alerts to `SNS_TOPIC_ARN` whenever a booking is:
  - **`CONFIRMED`** (on booking creation)
  - **`CANCELLED`** (on booking cancellation)
- Wrap every `sns_client.publish(...)` call in `try/except` so an SNS failure never crashes a user's booking or cancellation request.
- Always surface clear UI flash messages indicating both the booking state and whether the SNS alert was dispatched.

## 5. Required Routes & Templates
| Method(s) | Route | Template | Purpose |
| --- | --- | --- | --- |
| `GET` | `/` | `index.html` | Unified search for Buses, Trains, Flights, and Hotels |
| `GET`, `POST` | `/register` | `register.html` | User registration backed by `Users` table |
| `GET`, `POST` | `/login` | `login.html` | User login backed by `Users` table and Flask sessions |
| `GET` | `/logout` | *(redirect)* | Clear session and return to home |
| `GET` | `/search` | `search_results.html` | Search results for all 4 modes + mandatory Hotel Filters (`all`, `luxury`, `budget`) |
| `GET`, `POST` | `/book/bus/<item_id>` | `bus_seats.html` | Interactive Bus Seat Selection (`A1`–`D4`) with `static/js/seats.js` |
| `GET`, `POST` | `/book/<travel_type>/<item_id>` | `checkout.html` | Booking checkout for trains, flights, and hotels |
| `GET` | `/booking-summary/<booking_id>` | `booking_summary.html` | Full confirmation summary page |
| `GET` | `/my-bookings` | `my_bookings.html` | User's booking history from `Bookings` table |
| `POST` | `/cancel-booking/<booking_id>` | *(redirect)* | Sets `status` to `CANCELLED` in `Bookings` and publishes SNS alert |

## 6. Verification Checklist
Before deploying to EC2:
1. Run `python aws_setup_verify.py` to confirm IAM Role access, exact DynamoDB table keys, SNS topic reachability, and zero hardcoded credentials.
2. Verify all routes render cleanly using Flask's `app.test_client()`.
