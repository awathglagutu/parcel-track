# ParcelTrack - Secure Parcel Tracking System (KirimCepat Sdn. Bhd.)

## Quick start: the launcher

**Windows:** double-click **`Start ParcelTrack.bat`**. **macOS/Linux:** run `./start_parceltrack.sh`.

The launcher window (same look as the web app) does everything for you:

1. Uses your Python if it already has the packages, otherwise creates a private `.venv` and installs `requirements.txt` (first run only, needs internet).
2. Creates a `.env` file with a random `DJANGO_SECRET_KEY` the first time (P4: no secret in source code; `.env` is ignored by Git).
3. Applies migrations and anonymises recipient details 12 months after delivery (P3).
4. Starts the server on http://127.0.0.1:8000 (or the next free port) and opens your browser.

Buttons: **Start ParcelTrack**, **Open in browser**, **Stop**, **Create admin account** (password checked against the same 10-character rules; passed via environment variables, never on the command line), **Run security tests**, **Open project folder**. Closing the window stops the server. Text-only mode: `python launcher.py --cli`.

The only requirement is Python 3.10+ from python.org (tick "Add python.exe to PATH" during install; it includes the window toolkit).

## Manual setup

Install dependencies, set a secret key in your environment, apply migrations, and start the development server:

```bash
pip install -r requirements.txt
export DJANGO_SECRET_KEY="your-secret-key"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Instead of exporting the key each time you can put `DJANGO_SECRET_KEY=...` in a `.env` file in the project folder (the launcher creates one for you).

On Windows PowerShell:
```powershell
$env:DJANGO_SECRET_KEY = "your-secret-key"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Optional environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_DEBUG` | `false` | Set to `true` only while developing. When off, users see generic error pages and details go to `error.log`. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names. |
| `DJANGO_HTTPS` | `false` | Marks session and CSRF cookies `Secure`. |
| `TRACK_RATE_LIMIT` | `10` | Public tracking lookups allowed per IP per minute. |

A user created with `createsuperuser` is automatically given the **Admin** role.

Personal data retention (P3) – the launcher runs this at every start. On a server that stays on, run it daily (cron / Windows Task Scheduler):
```bash
python manage.py anonymise_old_parcels          # anonymises recipients 12 months after delivery
python manage.py anonymise_old_parcels --dry-run
```

## Interface

One shared design in `templates/base.html` and `templates/partials/app.css` (included inline, so it works with `DEBUG` off and no static-file setup). Colour-coded status pills, a route-style status history, and a phone-first rider view (riders use Android phones over 4G). Tables collapse into stacked rows on small screens.

| Page | URL | Who |
|---|---|---|
| Public tracking | `/track/` | Anyone |
| Parcel detail (with address and history) | `/parcels/<id>/` | Owning seller, assigned rider, any admin |
| My parcels (search + status filter, paginated) | `/seller/parcels/` | Seller |
| My deliveries | `/rider/dashboard/` | Rider |
| Parcel dashboard (counts by status, assign/reassign) | `/admin-dashboard/` | Admin |
| Accounts (enable/disable riders **and sellers**) | `/admin-home/` | Admin |

---

## Module 1: Login and User Management (Auth and Security)

Module 1 handles authentication, authorization, user role management, and core security controls.

### Core Features & Endpoints
- **Seller Self-Registration** (`/accounts/register/`): Sellers register with username, email, and password. Minimum 10-character password enforced (`P2`). Role is strictly forced to `seller` on the server side to prevent privilege escalation.
- **Login** (`/accounts/login/`): Authenticates Sellers, Riders, and Admins. Automatically redirects each role to their designated home (`/seller/`, `/rider/`, `/admin-home/`). Session key is regenerated on login to prevent session fixation.
- **Logout** (`/accounts/logout/`): CSRF-protected POST-only action that invalidates and flushes the session.
- **Change Password** (`/accounts/password/change/`): Authenticated users (Seller, Rider, Admin) can change their password. Enforces current password verification, 10-character minimum, and common password restrictions. Maintains the active session using `update_session_auth_hash` without exposing sensitive data.
- **Admin Rider Account Creation** (`/admin-home/riders/create/`): Only Admins can access this view (`@role_required("admin")`). Role is forced to `rider` server-side.
- **Admin Rider Account Management** (`/admin-home/` and `/admin-home/riders/<id>/toggle/`): In compliance with **Policy P1 (Access Control)**, Admins can view all rider accounts and toggle their active/disabled status ("Rider accounts are disabled on the day a rider leaves"). Disabled riders cannot log in or access protected views.

### Security Controls (Item 2a)
1. **Parameterised Queries in Login**: All authentication lookups and user queries use Django ORM parameterized queries to defend against SQL injection (`' OR 1=1--`).
2. **Password Hashing (Argon2)**: Configured in `settings.py` via `Argon2PasswordHasher` as primary hasher, with `PBKDF2PasswordHasher` fallback.
3. **Login Lockout & Brute-Force Rate Limiting**: Powered by `django-axes` with a 5-failure threshold (`AXES_FAILURE_LIMIT = 5`) and a 15-minute cool-off period (`AXES_COOLOFF_TIME = 15 min`).
4. **Session Fixation Defense & Destruction**: Session ID is rotated/regenerated upon successful login and flushed completely upon logout. Cookies are flagged with `HttpOnly`, `SameSite=Lax`, and `Secure` (when `DJANGO_HTTPS=true`).
5. **Server-Side Role Authorization**: Protected endpoints strictly enforce roles on the server using `@role_required` and `@login_required`. Inactive/disabled accounts and unauthorized roles receive HTTP 403 `PermissionDenied` or are redirected to login.
6. **Security Logging without Passwords**: Security events are recorded in `security.log` via the `security` logger (logins, failed logins, logouts, lockouts, rider creation, status changes, and password changes). Passwords and credentials are never written to log files (`P5`).

### Security Policies Compliance (Item 2b)
- **Policy P1 (Access Control)**: Least privilege role checks on the server. Rider accounts can be deactivated by Admins on the day they leave. Disabled accounts cannot log in, and disabling an account ends its open sessions. The admin is told how many undelivered parcels a disabled rider still has.
- **Policy P2 (Password and Authentication)**: Passwords must be at least 10 characters (`MinimumLengthValidator(min_length=10)`), at most 128, non-numeric, not commonly used and not (nearly) the same as the username or email. A changed password must differ from the current one.
- **Policy P4 (Secure Development)**: No secrets or credentials hardcoded in source code (`DJANGO_SECRET_KEY` loaded from environment). No real consumer data in test suites.
- **Policy P5 (Logging and Incident Response)**: Security-relevant events logged without sensitive parameters. Brute force lockouts recorded. Every line in `security.log` starts with the date and time, and control characters in user input are escaped so a log entry cannot be forged (`parceltrack/log_format.py`).

### Exception and Error Handling (Item 2c)
- Custom error views and templates for `403 Forbidden`, `404 Not Found`, and `500 Server Error`.
- Safe generic error messages displayed to users; technical details and stack traces are suppressed and routed to logs.
- Validation errors for overlong inputs, duplicate accounts, and invalid passwords handled cleanly.

### Running Tests (Item 3a)
Run the full test suite with:
```powershell
$env:DJANGO_SECRET_KEY = "test-secret-key"
python manage.py test
```
The Module 1 tests cover:
- SQL injection attempts in login fields
- Short and weak passwords (<10 characters)
- Duplicate username registration
- Cross-site scripting (XSS) input in usernames
- Role tampering during registration and rider creation
- Session ID regeneration on login and cookie invalidation on logout
- Brute-force repeated failed attempts and Axes lockout
- Password change functionality (valid, wrong old password, short new password, mismatched password, unauthenticated access)
- Overlong input handling (username DoS, password DoS)
- Policy P1 rider deactivation and access blocking
- Cross-role privilege escalation attempts
- Custom generic error handlers (403, 404, 500)
- Verification that log files never record passwords


---

## Modules 2 and 3 – security controls added in the integration pass

- **Server-side validation**: Malaysian phone format (normalised), name characters, address 5–300 chars, weight 0.01–50 kg, search ≤100 chars.
- **No IDOR**: `/parcels/<id>/` checks ownership on every request; someone else's parcel returns the same 404 as a missing one, and the attempt is logged (`IDOR_BLOCKED`).
- **Public tracking**: strict `TRK-XXXXXXXXXX` format check before any query, generic "not found" message, per-IP rate limit (HTTP 429), only status and time are loaded from the database.
- **Assignment rules**: only Registered / Assigned / Failed parcels can be (re)assigned, enforced on the server. A parcel that is Out for Delivery can be reassigned only if its rider's account has been disabled.
- **Delivery outcome**: Delivered needs a photo; for Failed a photo is optional. A parcel has one photo, so a new attempt replaces the photo of the failed one.
- **Django admin (`/admin/`)**: parcels, status history and proof photos are view-only there, because the case study does not let Admin register parcels or change a delivery status.
- **Proof photos**: size and pixel limits, real-content check, JPEG/PNG only, then **re-encoded** (turned the right way up, then stripped of EXIF/GPS metadata and appended payloads such as `<?php`), given a random name with the extension of the real format, stored in `private_uploads/` and served only to authorised users with `no-store` caching. A missing file returns 404, not a 500.
- **Hardening**: `DEBUG` off by default, Malaysia time zone, `X-Frame-Options: DENY`, `nosniff`, strict referrer policy, upload size caps, lockout page for Axes, stack traces logged to `error.log` only.

Extra security test cases live in `accounts/test_security_extra.py` and `delivery/test_security_extra.py` (129 tests in total). Tests use a temporary upload folder and do not write to `security.log`. Recorded results per module are in `ParcelTrack security test cases.docx`.
