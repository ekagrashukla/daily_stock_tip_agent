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

## Authentication

Users can create an account or login from the **Login / Sign Up** pill.
Passwords are stored as salted PBKDF2-SHA256 hashes. The app never stores plain-text
passwords.
