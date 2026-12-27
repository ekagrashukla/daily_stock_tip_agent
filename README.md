# Qosh

Qosh is a Streamlit stock recommendation, screening, comparison, and market overview app.

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Add the MongoDB password to `.env`:

```env
MONGODB_PASSWORD=your_database_password
MONGODB_DB=qosh
```

The app uses MongoDB for the online-user presence counter and account storage.
If you use Streamlit Community Cloud, add `MONGODB_PASSWORD` and `MONGODB_DB`
in the app's Secrets settings.

If DNS resolution for MongoDB times out, the app refreshes its DNS resolver and
retries once. If it still fails, check your network's DNS connection.

## Authentication

Users can create an account or login from the **Login / Sign Up** pill.
From the account menu, **Profile** lets users change their display name,
location, investment interests, and preset avatar. The account email is read-only.
Select any number of investment interest pills; existing free-text interests
remain available as a selected option. Profile changes are saved with the account.
Login is required to generate stock recommendations; the other stock research
tools remain available without an account.
Each account gets three recommendation keys per 24-hour window, starting with
its first successful recommendation. Failed generations do not use a key.
The Generate recommendation button shows the remaining keys. Keys are shared
across markets, models, and sessions. Accounts are not
email-verified, so this is a per-account limit rather than a per-person limit.
Recommendation tickers are checked against Yahoo Finance company search before
being used in charts or emails; ambiguous or unavailable matches are reported.
Passwords are stored as salted PBKDF2-SHA256 hashes. The app never stores plain-text
passwords. Browser sessions use revocable random tokens that expire after 30 days;
existing users must log in again after this change.
