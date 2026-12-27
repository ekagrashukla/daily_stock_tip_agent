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
Login is required to generate stock recommendations; the other stock research
tools remain available without an account.
Recommendation tickers are checked against Yahoo Finance company search before
being used in charts or emails; ambiguous or unavailable matches are reported.
Passwords are stored as salted PBKDF2-SHA256 hashes. The app never stores plain-text
passwords.
