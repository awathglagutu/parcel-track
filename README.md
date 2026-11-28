# ParcelTrack - Secure Parcel Tracking System (KirimCepat Sdn. Bhd.)

## Setup

Install dependencies, set a secret key in your environment, apply migrations, and start the development server:

```bash
pip install -r requirements.txt
export DJANGO_SECRET_KEY="your-secret-key"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

On Windows PowerShell:
```powershell
$env:DJANGO_SECRET_KEY = "your-secret-key"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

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
- **Policy P1 (Access Control)**: Least privilege role checks on the server. Rider accounts can be deactivated by Admins on the day they leave. Disabled accounts cannot log in.
- **Policy P2 (Password and Authentication)**: Passwords must be at least 10 characters (`MinimumLengthValidator(min_length=10)`), non-numeric, and not commonly used.
- **Policy P4 (Secure Development)**: No secrets or credentials hardcoded in source code (`DJANGO_SECRET_KEY` loaded from environment). No real consumer data in test suites.
- **Policy P5 (Logging and Incident Response)**: Security-relevant events logged without sensitive parameters. Brute force lockouts recorded.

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
The test suite includes 29 security test cases covering:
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
